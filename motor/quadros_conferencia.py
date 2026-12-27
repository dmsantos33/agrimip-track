# -*- coding: utf-8 -*-
"""Quadros de conferencia: o que o software viu, em cima da imagem real.

Uso (na pasta do AGRIMIP Track, com a rodada terminada):
    python quadros_conferencia.py "D:\\...\\rodada_..." [filmagem ...]

Para cada filmagem da rodada (ou so as pedidas) pega 3 quadros do trecho lido
(inicio, meio e fim) e escreve `<nome>_quadros.jpg` na pasta da filmagem: uma
linha por placa, uma coluna por instante, com a placa recortada e, por cima,
o que o motor decidiu naquele quadro:

    verde   = aceito como inseto (entra nas metricas)
    laranja = aceito, imovel (coincide com a cena do trecho, nao com a inicial)
    vermelho = candidato recusado pelo classificador
    azul    = objeto permanente (fixo), fora da conta

Os circulos sao finos e maiores que o inseto, de proposito, para nao esconder
o que esta embaixo. E a conferencia a olho que estava pendente desde a
calibracao: contar quantos insetos aparecem de fato em cada placa e comparar
com os aceitos. Se o olho ve 6 e o motor aceita 6, os 4 que faltam estao na
tampa ou na parede e a deteccao esta no teto do visivel; se o olho ve 9 e o
motor aceita 6, ha inseto sendo recusado, e a placa tem de ser olhada.
"""
import os
import sys
import json

import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import agrimip_motor as M
import projeto as MD

COR = {"ok": (60, 200, 60), "novo": (60, 200, 60), "imovel": (0, 165, 255),
       "recusado": (40, 40, 230), "fixo": (230, 140, 30)}


def desenha(img, linhas, mmpx, x0, y0):
    import cv2
    r = max(4, int(round(3.0 / mmpx)))          # raio de 3 mm em volta do centro
    cont = {"aceito": 0, "imovel": 0, "recusado": 0, "fixo": 0}
    for _, l in linhas.iterrows():
        st = str(l["status"])
        x, y = int(round(l["x_px"] - x0)), int(round(l["y_px"] - y0))
        if st in ("ok", "novo"):
            if int(l.get("fixo", 0) or 0) == 2:
                cv2.circle(img, (x, y), r, COR["imovel"], 1)
                cont["imovel"] += 1
            else:
                cv2.circle(img, (x, y), r, COR["ok"], 1)
                cont["aceito"] += 1
        elif st == "recusado":
            cv2.circle(img, (x, y), max(2, r // 2), COR["recusado"], 1)
            cont["recusado"] += 1
        elif st == "fixo":
            cv2.circle(img, (x, y), r, COR["fixo"], 1)
            cont["fixo"] += 1
    return cont


def quadros_da_filmagem(r, pasta_saida, destino=None):
    import cv2
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    nome = r["nome"]
    pasta = MD.pasta_da_filmagem(pasta_saida, r)
    if pasta is None:
        print("  %s: sem leitura" % nome)
        return None
    video = r.get("caminho")
    if not video or not os.path.exists(video):
        print("  %s: video nao encontrado (%s)" % (nome, video))
        return None
    cfg = M.carregar_config(os.path.join(MD.CFG_DIR, nome + "_config.yaml"))
    MD.conferir_projeto(cfg, nome, MD.PROJETO["nome"])
    cfg = M.aplicar_escala(dict(cfg))
    mmpx = float(cfg["mm_por_pixel"])
    c = os.path.join(pasta, nome + "_trajetorias.csv")
    cols = ["quadro", "tempo_s", "arena", "x_px", "y_px", "status"]
    if "fixo" in pd.read_csv(c, nrows=0).columns:
        cols.append("fixo")
    df = pd.read_csv(c, usecols=cols)
    quadros = np.sort(df["quadro"].unique())
    escolhidos = [int(quadros[0]), int(quadros[len(quadros) // 2]), int(quadros[-1])]
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        print("  %s: nao abriu o video" % nome)
        return None
    imgs = {}
    for q in escolhidos:
        cap.set(cv2.CAP_PROP_POS_FRAMES, q)
        ok, im = cap.read()
        if ok:
            imgs[q] = M._preparar(im, cfg)
    cap.release()
    if not imgs:
        print("  %s: nao li nenhum quadro" % nome)
        return None
    arenas = list(cfg.get("arenas") or [])
    fig, axes = plt.subplots(len(arenas), len(escolhidos),
                             figsize=(5.2 * len(escolhidos), 5.0 * len(arenas)), squeeze=False)
    for i, a in enumerate(arenas):
        cx, cy, rr = float(a["x"]), float(a["y"]), float(a.get("raio") or 100)
        x0, y0 = int(max(0, cx - rr - 4)), int(max(0, cy - rr - 4))
        x1, y1 = int(cx + rr + 4), int(cy + rr + 4)
        for j, q in enumerate(escolhidos):
            ax = axes[i][j]
            ax.set_xticks([])
            ax.set_yticks([])
            if q not in imgs:
                ax.axis("off")
                continue
            rec = imgs[q][y0:y1, x0:x1].copy()
            sub = df[(df["quadro"] == q) & (df["arena"] == a["nome"])]
            cont = desenha(rec, sub, mmpx, x0, y0)
            ax.imshow(cv2.cvtColor(rec, cv2.COLOR_BGR2RGB))
            t_min = float(sub["tempo_s"].iloc[0]) / 60.0 if len(sub) else q / 30.0 / 60.0
            ax.set_title("%s | minuto %.0f | aceitos %d, imoveis %d, recusados %d, fixos %d"
                         % (a["nome"], t_min, cont["aceito"], cont["imovel"],
                            cont["recusado"], cont["fixo"]), fontsize=9)
    fig.suptitle("%s: o que o motor viu em 3 quadros do trecho\n"
                 "verde = aceito, laranja = imovel, vermelho = recusado, azul = fixo. "
                 "Conte os insetos a olho e compare com os aceitos." % nome, fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    saida = destino or os.path.join(pasta, nome + "_quadros.jpg")
    fig.savefig(saida, dpi=110, facecolor="white")
    plt.close(fig)
    print("  %-36s -> %s" % (nome, saida))
    return saida


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    pasta = sys.argv[1]
    pedidas = set(sys.argv[2:])
    MD.usar_rodada(pasta)
    mapa = [r for r in MD.ler_mapa(MD.MAPA_PADRAO) if r["usar"]]
    rod = os.path.join(pasta, "_rodada.json")
    if os.path.exists(rod):
        try:
            with open(rod, encoding="utf-8") as fh:
                prev = set(json.load(fh).get("filmagens", []))
            if prev:
                mapa = [r for r in mapa if r["nome"] in prev]
        except Exception:
            pass
    if pedidas:
        mapa = [r for r in mapa if r["nome"] in pedidas]
    n = 0
    for r in mapa:
        if quadros_da_filmagem(r, pasta):
            n += 1
    print("%d ficha(s) de quadros" % n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
