# -*- coding: utf-8 -*-
"""
arenas_pela_razao.py  -  ajusta a borda das placas achadas pelo comando arena
usando a razao conhecida entre o diametro da placa e o do disco foliar.

    python arenas_pela_razao.py VIDEO CONFIG_DA_FILMAGEM --antes ARQ
                                --placa-mm 150 --disco-mm 40
                                [--faixa 0.08] [--margem 1.0] [--manter-temporarios]

VIDEO               a filmagem
CONFIG_DA_FILMAGEM  o config que o comando arena acabou de gravar
--antes             o config que valia antes do comando arena (a base do
                    projeto ou o config anterior da filmagem). O resultado e
                    este arquivo com as arenas novas; o resto do que o motor
                    gravou (todos os valores padrao) nao entra.
--placa-mm, --disco-mm  diametros reais declarados no projeto
--faixa             quanto o raio achado pode fugir do esperado (0,08 = 8%)
--margem            fator sobre o raio achado (1,0 = borda interna da placa)

Por que existe. O comando arena do motor 6.3.0 acha o disco foliar pela cor,
o que e confiavel, e a placa por busca radial de borda numa faixa larga, de
0,7 a 1,15 vez a metade da distancia entre arenas vizinhas, encolhendo o
resultado para 0,94 do raio. Na sessao de testes de 20/12/2026, em quatro
filmagens de placa de 150 mm, as placas achadas assim mediram de 123 a 157 mm
pela escala do disco, e a leitura perdeu cerca de 9 pontos de deteccao frente
as arenas da tese. Aqui o raio esperado vem do proprio disco
(raio do disco x diametro da placa / diametro do disco) e a busca de borda
(a mesma funcao do motor) fica presa a essa faixa estreita, em tres passadas:
larga a partir do centro do disco, presa ao raio esperado a partir do centro
achado, e fina. Se a borda nao for achada dentro da faixa, a placa fica
concentrica ao disco com o raio esperado, e o registro avisa. O motor nao e
alterado.

Confira sempre a imagem <nome>_arenas_ajuste.png (verde: arena ajustada;
laranja fino: a do motor; magenta: disco) e corrija na tela Arenas se
precisar. O quadro usado fica em <nome>_quadro_arenas.jpg.
"""
import argparse
import math
import os
import sys

import cv2
import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)

VERSAO = "1.0"


def _yaml():
    import yaml
    return yaml


def borda(cinza, cx, cy, rmin, rmax):
    import agrimip_motor as M
    x, y, r = M.ajustar_circulo_por_bordas(cinza, float(cx), float(cy),
                                           float(rmin), float(rmax), voltas=1)
    return float(x), float(y), float(r)


def ajustar_placa(cinza, disco, razao, faixa=0.08):
    """Devolve (x, y, raio, metodo, nota) da borda interna da placa."""
    dx, dy, dr = float(disco["x"]), float(disco["y"]), float(disco["raio"])
    r_esp = dr * razao
    try:
        x1, y1, r1 = borda(cinza, dx, dy, r_esp * 0.85, r_esp * 1.15)
        x2, y2, r2 = borda(cinza, x1, y1, r_esp * (1 - faixa), r_esp * (1 + faixa))
        x3, y3, r3 = borda(cinza, x2, y2, r2 * 0.97, r2 * 1.03)
    except Exception as exc:                                  # noqa
        return dx, dy, r_esp, "razao", "busca de borda falhou (%s)" % exc
    if not all(np.isfinite([x3, y3, r3])):
        return dx, dy, r_esp, "razao", "busca de borda sem resultado"
    desvio = r3 / r_esp - 1.0
    desloc = math.hypot(x3 - dx, y3 - dy)
    if abs(desvio) > faixa:
        return dx, dy, r_esp, "razao", "borda achada a %.1f%% do raio esperado" % (100 * desvio)
    if desloc + dr > r3:
        return dx, dy, r_esp, "razao", "borda achada nao contem o disco"
    return x3, y3, r3, "borda", "raio %.1f%% do esperado, centro a %.0f px do disco" % (
        100 * desvio, desloc)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("video")
    ap.add_argument("config")
    ap.add_argument("--antes", required=True)
    ap.add_argument("--placa-mm", type=float)
    ap.add_argument("--disco-mm", type=float)
    ap.add_argument("--faixa", type=float, default=0.08)
    ap.add_argument("--margem", type=float, default=1.0)
    ap.add_argument("--manter-temporarios", action="store_true")
    a = ap.parse_args(argv)
    Y = _yaml()
    import agrimip_motor as M

    with open(a.config, encoding="utf-8") as fh:
        do_motor = Y.safe_load(fh) or {}
    with open(a.antes, encoding="utf-8") as fh:
        antes = Y.safe_load(fh) or {}
    arenas = list(do_motor.get("arenas") or [])
    nome = os.path.splitext(os.path.basename(a.config))[0]
    if nome.endswith("_config"):
        nome = nome[:-len("_config")]
    pasta = os.path.dirname(os.path.abspath(a.config))
    registro = []
    if not arenas:
        print("[arenas] o comando arena nao achou nenhuma arena; nada a ajustar.")
    elif not (a.placa_mm and a.disco_mm):
        print("[arenas] AVISO: sem o diametro da placa e o do disco no projeto, as arenas "
              "ficam como o motor achou (raio encolhido para 0,94). Preencha os dois "
              "diametros e detecte de novo.")
    else:
        quadro, idx = M.quadro_util(a.video, antes)
        if quadro is None:
            print("[arenas] AVISO: nao li nenhum quadro util; as arenas ficam como o motor achou.")
        else:
            quadro = M._preparar(quadro, antes)
            cinza = cv2.cvtColor(quadro, cv2.COLOR_BGR2GRAY)
            cv2.imwrite(os.path.join(pasta, nome + "_quadro_arenas.jpg"), quadro,
                        [cv2.IMWRITE_JPEG_QUALITY, 95])
            razao = float(a.placa_mm) / float(a.disco_mm)
            vis = quadro.copy()
            novas = []
            for ar in arenas:
                zonas = ar.get("zonas") or []
                if ar.get("tipo") != "circulo" or not zonas:
                    novas.append(ar)
                    registro.append({"arena": ar.get("nome"), "metodo": "sem disco",
                                     "nota": "arena sem disco marcado; ficou como estava"})
                    continue
                d = zonas[0]
                x, y, r, metodo, nota = ajustar_placa(cinza, d, razao, a.faixa)
                nova = dict(ar)
                nova.update({"x": int(round(x)), "y": int(round(y)),
                             "raio": int(round(r * a.margem))})
                novas.append(nova)
                reg = {"arena": ar.get("nome"), "metodo": metodo,
                       "raio_motor_px": ar.get("raio"), "raio_px": nova["raio"],
                       "raio_esperado_px": round(float(d["raio"]) * razao, 1),
                       "placa_pela_escala_do_disco_mm": round(
                           2.0 * r * float(a.disco_mm) / (2.0 * float(d["raio"])), 1),
                       "nota": nota}
                registro.append(reg)
                print("[arenas] %s: %s; %s; placa medida %.1f mm pela escala do disco "
                      "(declarada %g mm)" % (ar.get("nome"), metodo, nota,
                                              reg["placa_pela_escala_do_disco_mm"], a.placa_mm))
                cv2.circle(vis, (int(ar["x"]), int(ar["y"])), int(ar["raio"]), (0, 140, 255), 1)
                cv2.circle(vis, (nova["x"], nova["y"]), nova["raio"], (0, 200, 0), 2)
                cv2.circle(vis, (int(d["x"]), int(d["y"])), int(d["raio"]), (255, 0, 255), 2)
                cv2.putText(vis, "%s %s" % (ar.get("nome"), metodo),
                            (nova["x"] - nova["raio"], max(15, nova["y"] - nova["raio"] - 8)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 0), 2)
            arenas = novas
            cv2.imwrite(os.path.join(pasta, nome + "_arenas_ajuste.png"), vis)
            print("[arenas] confira %s" % os.path.join(pasta, nome + "_arenas_ajuste.png"))
    final = {k: v for k, v in antes.items() if k not in ("arenas", "_alertas_validacao")}
    final["arenas"] = arenas
    aud = dict(final.get("auditoria") or {})
    aud["arenas_ajuste"] = {"programa": "arenas_pela_razao.py %s" % VERSAO,
                            "razao_placa_disco": (round(a.placa_mm / a.disco_mm, 4)
                                                  if a.placa_mm and a.disco_mm else None),
                            "faixa": a.faixa, "margem": a.margem, "por_arena": registro}
    final["auditoria"] = aud
    with open(a.config, "w", encoding="utf-8") as fh:
        Y.safe_dump(final, fh, allow_unicode=True, sort_keys=False)
    print("[arenas] %d arena(s) gravada(s) em %s" % (len(arenas), a.config))
    if not a.manter_temporarios:
        for f in (a.antes, getattr(a, "antes", "").replace("_antes.yaml", "_motor.yaml")):
            if f and os.path.basename(f).startswith("_arena_") and os.path.exists(f):
                os.remove(f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
