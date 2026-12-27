# -*- coding: utf-8 -*-
"""
teste_ponta_a_ponta.py

Teste do pacote sem nenhum dado real: gera um video sintetico de duas arenas
com disco, le com o motor e passa a leitura pelos programas de qualidade.

Uso:
    python teste_ponta_a_ponta.py [pasta_de_trabalho]

Sai com codigo 0 se tudo passou. Se algo falhar, diz qual passo e para.
Sem pasta de trabalho, usa uma pasta temporaria e apaga no fim.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR = os.path.normpath(os.path.join(AQUI, "..", "motor"))
sys.path.insert(0, AQUI)
sys.path.insert(0, MOTOR)

NOME = "video_teste"
N_INSETOS = 3


def rodar(passo, args, cwd=None):
    r = subprocess.run([sys.executable] + args, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        print("FALHOU: %s (codigo %d)" % (passo, r.returncode))
        print((r.stdout or "")[-1500:])
        print((r.stderr or "")[-1500:])
        raise SystemExit(1)
    print("ok   %s" % passo)
    return r.stdout


def exige(passo, condicao, detalhe=""):
    if not condicao:
        print("FALHOU: %s %s" % (passo, detalhe))
        raise SystemExit(1)
    print("ok   %s" % passo)


def main():
    import yaml
    import pandas as pd
    import video_sintetico

    manter = len(sys.argv) > 1
    base = os.path.abspath(sys.argv[1]) if manter else tempfile.mkdtemp(prefix="agrimip_teste_")
    os.makedirs(base, exist_ok=True)
    video = os.path.join(base, NOME + ".mp4")
    cfgs = os.path.join(base, "configs")
    rodada = os.path.join(base, "leituras", "rodada_teste")
    pasta_film = os.path.join(rodada, NOME)
    motor = os.path.join(MOTOR, "agrimip_motor.py")
    try:
        video_sintetico.gerar(video, n=600)
        exige("video sintetico gerado", os.path.getsize(video) > 10000)

        rodar("motor: detectar arenas", [motor, "arena", video, "-o", cfgs])
        cam_cfg = os.path.join(cfgs, NOME + "_config.yaml")
        with open(cam_cfg, encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh)
        exige("duas arenas, cada uma com um disco",
              len(cfg["arenas"]) == 2 and all(len(a.get("zonas") or []) == 1 for a in cfg["arenas"]),
              str(cfg.get("arenas")))
        # O motor nao calcula a escala sozinho a partir do diametro declarado:
        # quem gera o config preenche mm_por_pixel. Aqui, diametro / (2 x raio medio).
        raio = sum(float(a["raio"]) for a in cfg["arenas"]) / len(cfg["arenas"])
        cfg.update({"diametro_placa_mm": 60.0, "calibrar_escala_por": "placa",
                    "mm_por_pixel": 60.0 / (2.0 * raio),
                    "n_esperado": N_INSETOS, "intervalo_s": 0.5})
        cfg.setdefault("auditoria", {})
        cfg["auditoria"] = dict(cfg["auditoria"] or {}, projeto="teste")
        with open(cam_cfg, "w", encoding="utf-8") as fh:
            yaml.safe_dump(cfg, fh, allow_unicode=True, sort_keys=False)

        rodar("motor: ler o video (tudo)", [motor, "tudo", video, "-c", cam_cfg, "-o", pasta_film])
        traj = os.path.join(pasta_film, NOME + "_trajetorias.csv")
        exige("trajetorias gravadas", os.path.exists(traj))
        df = pd.read_csv(traj)
        por_arena = df[df["status"].isin(["ok", "novo"])].groupby("arena")["quadro"].count()
        exige("deteccoes nas duas arenas", len(por_arena) == 2 and por_arena.min() > 0,
              str(por_arena.to_dict()))

        import openpyxl

        def parecer(pasta):
            wb = openpyxl.load_workbook(os.path.join(pasta, NOME + "_por_placa.xlsx"),
                                        read_only=True, data_only=True)
            linhas = [r for r in wb["ACEITACAO"].iter_rows(values_only=True)][1:]
            wb.close()
            return {r[0]: r for r in linhas if r and r[0]}
        pa = parecer(pasta_film)
        exige("parecer sem as chaves novas usa os cortes do painel original",
              [pa[k][2] for k in pa] == ["<= 1,5", "<= 1,3", "<= 1%", "<= 20x", ">= 85%",
                                          ">= 75%", ">= 80%"], str([pa[k][2] for k in pa]))
        with open(os.path.join(MOTOR, "config_de_partida.yaml"), encoding="utf-8") as fh:
            cortes = {k: v for k, v in yaml.safe_load(fh).items() if k.startswith("parecer_")}
        cfg_c = dict(cfg, **cortes)
        cfg_c["arenas"] = [dict(a, n_esperado=N_INSETOS) for a in cfg["arenas"]]
        cam_c = os.path.join(base, "cortes_config.yaml")
        with open(cam_c, "w", encoding="utf-8") as fh:
            yaml.safe_dump(cfg_c, fh, allow_unicode=True, sort_keys=False)
        pasta_c = os.path.join(base, "leitura_cortes")
        rodar("motor: ler com os cortes do config de partida",
              [motor, "tudo", video, "-c", cam_c, "-o", pasta_c])
        pc = parecer(pasta_c)
        det = next(r for k, r in pc.items() if k.startswith("taxa de deteccao"))
        exige("cortes do config de partida chegam ao parecer, com a origem declarada",
              pc["taxa de deteccao (%)"][2] == ">= 40%" and pc["trilhas por inseto declarado"][2] == "<= 90"
              and "provisorio" in str(pc["taxa de deteccao (%)"][4]), str(list(pc.values())))
        exige("com o numero de insetos em cada arena, a taxa de deteccao sai calculada",
              det[1] is not None, str(det))
        exige("mudar os cortes nao muda a leitura",
              open(traj, "rb").read() == open(os.path.join(pasta_c, NOME + "_trajetorias.csv"), "rb").read())

        # escala automatica: com mm_por_pixel vazio e a chave ligada, a leitura
        # tem de sair identica a da escala preenchida a mao
        import hashlib
        auto = dict(cfg, mm_por_pixel=None, escala_automatica=True)
        cam_auto = os.path.join(base, "auto_config.yaml")
        with open(cam_auto, "w", encoding="utf-8") as fh:
            yaml.safe_dump(auto, fh, allow_unicode=True, sort_keys=False)
        pasta_auto = os.path.join(base, "leitura_auto")
        rodar("motor: ler com escala automatica", [motor, "tudo", video, "-c", cam_auto, "-o", pasta_auto])
        md5 = lambda c: hashlib.md5(open(c, "rb").read()).hexdigest()
        exige("escala automatica reproduz a escala preenchida",
              md5(traj) == md5(os.path.join(pasta_auto, NOME + "_trajetorias.csv")))
        sem = dict(auto, diametro_placa_mm=None)
        cam_sem = os.path.join(base, "sem_diametro_config.yaml")
        with open(cam_sem, "w", encoding="utf-8") as fh:
            yaml.safe_dump(sem, fh, allow_unicode=True, sort_keys=False)
        r = subprocess.run([sys.executable, motor, "tudo", video, "-c", cam_sem, "-o",
                            os.path.join(base, "leitura_sem")], capture_output=True, text=True)
        exige("escala automatica sem diametro para e diz o que falta",
              r.returncode != 0 and "diametro_placa_mm" in (r.stdout + r.stderr))
        partida = os.path.join(MOTOR, "config_de_partida.yaml")
        rodar("motor: arena com o config de partida",
              [motor, "arena", video, "-c", partida, "-o", os.path.join(base, "configs_partida")])
        with open(os.path.join(base, "configs_partida", NOME + "_config.yaml"), encoding="utf-8") as fh:
            cp = yaml.safe_load(fh)
        exige("config de partida chega ao config da filmagem",
              cp.get("escala_automatica") is True and cp.get("usar_classificador") is True
              and float(cp.get("cena_inicio_min")) == 10.0 and len(cp["arenas"]) == 2)

        with open(os.path.join(base, "projeto.json"), "w", encoding="utf-8") as fh:
            json.dump({"nome": "teste", "titulo": "Teste sintetico", "configs": "configs",
                       "mapa": "filmagens.csv", "saida": "leituras", "n_esperado": N_INSETOS,
                       "n_arenas": 2, "diametro_placa_mm": 60.0}, fh, indent=2)
        with open(os.path.join(base, "filmagens.csv"), "w", encoding="utf-8") as fh:
            fh.write("usar;sessao;grupo;nome;caminho\nS;1;Testemunha;%s;%s\n" % (NOME, video))
        with open(os.path.join(rodada, "_rodada.json"), "w", encoding="utf-8") as fh:
            json.dump({"projeto": os.path.join(base, "projeto.json"), "configs": cfgs,
                       "mapa": os.path.join(base, "filmagens.csv"), "filmagens": [NOME]}, fh)

        import projeto
        p, cfg_dir, mapa = projeto.da_rodada(rodada)
        linhas = projeto.ler_mapa(mapa, p)
        exige("projeto: rodada, configs e tabela resolvidos",
              p["nome"] == "teste" and os.path.samefile(cfg_dir, cfgs)
              and linhas[0]["sessao"] == 1 and linhas[0]["grupo"] == "Testemunha"
              and projeto.pasta_da_filmagem(rodada, linhas[0], p) is not None)
        try:
            projeto.conferir_projeto(cfg, NOME, "outro")
            trocado = False
        except SystemExit:
            trocado = True
        exige("projeto: config de outro projeto e barrado", trocado)

        rodar("teto de deteccao", [os.path.join(MOTOR, "teto_deteccao.py"), rodada], cwd=MOTOR)
        teto = pd.read_csv(os.path.join(rodada, "TETO_deteccao_por_placa.csv"))
        exige("teto: uma linha por arena", len(teto) == 2, str(len(teto)))

        rodar("insetos parados", [os.path.join(MOTOR, "insetos_parados.py"), pasta_film], cwd=MOTOR)
        exige("insetos parados: tabela gravada",
              os.path.exists(os.path.join(pasta_film, NOME + "_parados.csv")))

        rodar("quadros de conferencia", [os.path.join(MOTOR, "quadros_conferencia.py"), rodada], cwd=MOTOR)
        exige("quadros de conferencia: imagem gravada",
              any(f.endswith("_quadros.jpg") for f in os.listdir(pasta_film)),
              str(os.listdir(pasta_film)))

        rodar("folha de recusados", [os.path.join(MOTOR, "folha_recusados.py"), rodada], cwd=MOTOR)

        print("\nTUDO PASSOU.")
        return 0
    finally:
        if not manter:
            shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
