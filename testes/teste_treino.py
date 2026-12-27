# -*- coding: utf-8 -*-
"""
teste_treino.py  -  o ciclo de treino inteiro, em videos sinteticos.

    python teste_treino.py [pasta para manter os arquivos]

Quatro filmagens sinteticas (duas sessoes, dois grupos), com manchas redondas
que nao sao inseto. A "marcacao" e feita por um gabarito: a posicao verdadeira
de cada inseto e conhecida. Confere: sorteio cego dos quadros, pagina de
marcacao, extracao e rotulo dos candidatos, treino com validacao por dobra,
export lido pelo motor, congelamento da versao e leitura de um video com o
modelo treinado.

O que este teste NAO diz: se o modelo e bom. Inseto sintetico e facil; o
numero de validacao daqui nao vale para video real.
"""
import io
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
FEITOS = []
N_QUADROS = 900


def exige(passo, condicao, detalhe=""):
    if not condicao:
        print("FALHOU: %s %s" % (passo, detalhe))
        raise SystemExit(1)
    FEITOS.append(passo)
    print("ok   %s" % passo)


def rodar(passo, args, espera_falha=False):
    r = subprocess.run([sys.executable] + args, capture_output=True, text=True)
    if (r.returncode != 0) != espera_falha:
        print("FALHOU: %s\n%s\n%s" % (passo, r.stdout[-1500:], r.stderr[-1500:]))
        raise SystemExit(1)
    return r.stdout + r.stderr


def main():
    import yaml
    import numpy as np
    import video_sintetico
    manter = len(sys.argv) > 1
    base = os.path.abspath(sys.argv[1]) if manter else tempfile.mkdtemp(prefix="agrimip_treino_")
    os.makedirs(base, exist_ok=True)
    motor = os.path.join(MOTOR, "agrimip_motor.py")
    treino = os.path.join(MOTOR, "treino.py")
    try:
        proj = os.path.join(base, "projeto")
        cfgs = os.path.join(proj, "configs")
        os.makedirs(cfgs, exist_ok=True)
        linhas = ["usar;sessao;grupo;nome;caminho"]
        for i, (sessao, grupo) in enumerate([(1, "Testemunha"), (1, "A"), (2, "Testemunha"), (2, "A")]):
            nome = "film%d" % (i + 1)
            video = os.path.join(base, nome + ".mp4")
            video_sintetico.gerar(video, n=N_QUADROS, seed=i + 1, ruido=3)
            linhas.append("S;%d;%s;%s;%s" % (sessao, grupo, nome, video))
            rodar("arena " + nome, [motor, "arena", video, "-c",
                                    os.path.join(MOTOR, "config_de_partida.yaml"), "-o", cfgs])
            cam = os.path.join(cfgs, nome + "_config.yaml")
            cfg = yaml.safe_load(open(cam, encoding="utf-8"))
            raio = sum(float(a["raio"]) for a in cfg["arenas"]) / len(cfg["arenas"])
            cfg.update({"diametro_placa_mm": 60.0, "calibrar_escala_por": "placa",
                        "mm_por_pixel": 60.0 / (2.0 * raio), "n_esperado": 3,
                        "usar_classificador": False, "classificador_npz": None,
                        "fixo_checa_classificador": None, "cena_inicio_min": 0.0})
            yaml.safe_dump(cfg, open(cam, "w", encoding="utf-8"), allow_unicode=True, sort_keys=False)
        json.dump({"nome": "teste_treino", "configs": "configs", "mapa": "filmagens.csv",
                   "saida": "leituras", "n_esperado": 3, "n_arenas": 2,
                   "diametro_placa_mm": 60.0, "escala_por": "placa"},
                  open(os.path.join(proj, "projeto.json"), "w", encoding="utf-8"), indent=1)
        io.open(os.path.join(proj, "filmagens.csv"), "w", encoding="utf-8").write("\n".join(linhas) + "\n")
        conj = os.path.join(proj, "treino", "conjunto_1")

        rodar("quadros", [treino, "quadros", proj, "--instantes", "4"])
        import treino as T
        chave = T.ler_csv(os.path.join(conj, "quadros.csv"))
        exige("sorteio: 4 filmagens x 2 arenas x 4 instantes, com recortes A e B",
              len(chave) == 32 and all(os.path.exists(os.path.join(conj, "recortes", "%s_%s.jpg" % (r["codigo"], l)))
                                       for r in chave for l in "AB"))
        nomes_na_ordem = [r["nome"] for r in chave]
        exige("codigos embaralhados: a ordem dos codigos nao segue a das filmagens",
              nomes_na_ordem != sorted(nomes_na_ordem))
        rodar("quadros de novo sem --refazer para", [treino, "quadros", proj], espera_falha=True)
        exige("sorteio existente nao e sobrescrito sem pedir", True)

        rodar("marcar", [treino, "marcar", proj])
        pagina = io.open(os.path.join(conj, "recortes", "marcar.html"), encoding="utf-8").read()
        indice = io.open(os.path.join(conj, "recortes", "indice.js"), encoding="utf-8").read()
        exige("pagina de marcacao cega: so codigos, sem nome de filmagem nem grupo",
              "J0001" in indice and "film1" not in indice and "Testemunha" not in indice
              and "film1" not in pagina)

        # gabarito: posicao verdadeira dos insetos, escrita no formato que a pagina baixa
        pos = video_sintetico.posicoes(N_QUADROS)
        linhas_m = ["codigo;lado;x;y;feito"]
        for r in chave[:-2]:                                   # dois pares ficam sem conferir
            x0, y0, w, h, amp = (float(r[k]) for k in ("x0", "y0", "w", "h", "ampliar"))
            for lado, q in (("A", int(r["qA"])), ("B", int(r["qB"]))):
                dentro = [(x, y) for x, y in pos[q] if x0 <= x < x0 + w and y0 <= y < y0 + h]
                exige("gabarito tem 3 insetos na arena", len(dentro) == 3) if r is chave[0] and lado == "A" else None
                for x, y in dentro:
                    linhas_m.append("%s;%s;%.1f;%.1f;1" % (r["codigo"], lado, (x - x0) * amp, (y - y0) * amp))
        io.open(os.path.join(conj, "marcacao.csv"), "w", encoding="utf-8-sig").write("\r\n".join(linhas_m) + "\r\n")

        saida = rodar("extrair", [treino, "extrair", proj])
        arqs = sorted(os.listdir(os.path.join(conj, "candidatos")))
        exige("candidatos extraidos das 4 filmagens", len(arqs) == 4 and "30 pares conferidos de 32" in saida, saida[-600:])
        Z = np.load(os.path.join(conj, "candidatos", arqs[0]))
        meta = json.loads(str(Z["meta"][0]))
        rot = Z["rotulo"]
        exige("candidatos com 22 medidas, recorte 28x28 e os tres rotulos possiveis",
              Z["medidas"].shape[1] == 22 and Z["recortes"].shape[1:] == (28, 28)
              and set(np.unique(rot)) <= {-1, 0, 1} and (rot == 1).sum() > 0 and (rot == 0).sum() > 0,
              str(np.unique(rot, return_counts=True)))
        exige("meta leva grupo, sessao e parametros do rotulo, sem caminho de video",
              meta["grupo"] in ("Testemunha", "A") and meta["tol_mm"] == 2.0 and "video" not in meta)

        saida = rodar("treinar", [treino, "treinar", proj])
        res = json.load(io.open(os.path.join(conj, "treino_RESUMO.json"), encoding="utf-8"))
        exige("treino: duas dobras por sessao, com as duas filmagens da sessao juntas",
              res["dobras"] == {"0": ["1"], "1": ["2"]} and res["n_filmagens"] == 4, str(res["dobras"]))
        exige("export das dobras e do modelo final confere com o scikit-learn",
              saida.count("export confere") == 2 and os.path.exists(os.path.join(conj, "modelo.npz")))
        v40 = next(v for v in res["validacao_por_corte"] if v["corte"] == 0.4)
        exige("validacao fora da dobra traz recall, precisao, zonas e grupos",
              0.0 <= v40["recall"] <= 1.0 and 0.0 <= v40["precisao"] <= 1.0
              and set(v40["recall_por_grupo"]) == {"Testemunha", "A"} and "recall_disco" in v40)
        print("     (sintetico, corte 0,40: recall %.2f, precisao %.2f, teto %.2f)" % (
            v40["recall"], v40["precisao"], res["teto_de_recall"]))

        rodar("congelar com nome invalido para", [treino, "congelar", proj, "Nome Errado", "--rascunho"],
              espera_falha=True)
        saida = rodar("congelar", [treino, "congelar", proj, "sintetico-placa-clf-1", "--rascunho",
                                   "--com-marcacao", "--autor", "teste", "--comprimento-mm", "2"])
        ver = os.path.join(proj, "versoes", "sintetico-placa-clf-1")
        ficha = json.load(io.open(os.path.join(ver, "ficha.json"), encoding="utf-8"))
        exige("versao congelada: modelo, config de partida, ficha, validacao e marcacao",
              all(os.path.exists(os.path.join(ver, a)) for a in
                  ("modelo.npz", "config_de_partida.yaml", "validacao/validacao_por_corte.csv",
                   "marcacao/marcacao.csv", "marcacao/quadros.csv")))
        exige("ficha: SHA-256 do modelo confere, licenca vazia, criterios registrados",
              ficha["modelo_sha256"] == T.sha256(os.path.join(ver, "modelo.npz")) and ficha["licenca"] == ""
              and len(ficha["criterios"]) == 4 and ficha["dados"]["filmagens"] == 4
              and ficha["validada"] == all(ficha["criterios"].values()))
        rodar("congelar a mesma versao de novo para", [treino, "congelar", proj, "sintetico-placa-clf-1",
                                                       "--rascunho"], espera_falha=True)
        exige("versao congelada nao e sobrescrita", True)

        # o motor le um video com o modelo treinado
        cam = os.path.join(cfgs, "film1_config.yaml")
        cfg = yaml.safe_load(open(cam, encoding="utf-8"))
        cfg.update({"usar_classificador": True, "classificador_npz": os.path.join(ver, "modelo.npz"),
                    "classificador_corte": ficha["uso"]["classificador_corte"]})
        cam2 = os.path.join(base, "film1_com_modelo.yaml")
        yaml.safe_dump(cfg, open(cam2, "w", encoding="utf-8"), allow_unicode=True, sort_keys=False)
        pasta = os.path.join(base, "leitura_com_modelo")
        rodar("motor com o modelo treinado", [motor, "tudo", os.path.join(base, "film1.mp4"), "-c", cam2,
                                              "-o", pasta, "--sem-mapas"])
        import pandas as pd
        df = pd.read_csv(os.path.join(pasta, "film1_trajetorias.csv"))
        exige("motor le o video com o modelo treinado e aceita deteccoes nas duas arenas",
              df[df["status"].isin(["ok", "novo"])].groupby("arena")["quadro"].count().shape[0] == 2)
        exige("o modelo treinado recusa candidatos (o classificador esta agindo)",
              (df["status"] == "recusado").sum() > 0, str(df["status"].value_counts().to_dict()))

        # aprimorar: treinar de novo partindo do modelo congelado
        rodar("treinar partindo de uma versao", [treino, "treinar", proj, "--partir-de",
                                                 os.path.join(ver, "modelo.npz")])
        res2 = json.load(io.open(os.path.join(conj, "treino_RESUMO.json"), encoding="utf-8"))
        exige("aprimorar: o treino registra de que modelo partiu", res2["partiu_de"] == "modelo.npz")
    finally:
        if not manter:
            shutil.rmtree(base, ignore_errors=True)
    print("\n%d verificacoes, todas passaram." % len(FEITOS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
