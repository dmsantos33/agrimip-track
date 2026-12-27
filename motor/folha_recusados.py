# -*- coding: utf-8 -*-
"""
folha_recusados.py  -  folha de contato do que o classificador RECUSOU.

Uso (a janela chama pelo botao "Folha de recusados"):
    python folha_recusados.py <pasta da rodada> [nome1 nome2 ...]

Para que serve: quando a taxa de deteccao fica baixa e os candidatos brutos
ficam altos, ha duas explicacoes opostas, e elas pedem correcoes contrarias:

  (a) o classificador esta RECUSANDO INSETO. A deteccao bruta esta boa e o
      modelo, treinado em outra montagem, corta o que interessa. Correcao:
      retreinar o classificador com amostras destas filmagens.
  (b) o inseto nao esta sendo ACHADO. O que sobra de candidato e sujeira, e o
      classificador esta certo em recusar. Correcao: mexer no limiar e na
      area, antes de qualquer classificador.

Nenhum numero separa as duas: a taxa de deteccao cai igual nos dois casos. O
que separa e OLHAR os recortes. Este programa monta, para cada filmagem, uma
folha com os candidatos RECUSADOS e, ao lado, os ACEITOS, recortados do
proprio video em tres instantes do trecho lido.

Como ler a folha: se os recusados sao insetos (corpo escuro, forma de gota,
com antena), e o caso (a). Se sao risco do papel, borda do disco, reflexo ou
gota de agua, e o caso (b).

Le so o que ja esta gravado (o CSV de trajetorias) e abre o video TRES vezes,
para cortar os recortes. Nao reprocessa nada.
"""
import os
import sys
import math

import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import agrimip_motor as M
import projeto as MD

LADO_MM = 9.0        # lado do recorte, em mm (o mesmo do classificador)
MAX_POR_TIPO = 40    # quantos recortes de cada tipo entram na folha
N_QUADROS = 3        # instantes do trecho lidos do video


def recorte(img, x, y, lado_px):
    h, w = img.shape[:2]
    r = int(round(lado_px / 2))
    x0, y0 = int(round(x)) - r, int(round(y)) - r
    x1, y1 = x0 + 2 * r, y0 + 2 * r
    px0, py0 = max(0, -x0), max(0, -y0)
    x0c, y0c = max(0, x0), max(0, y0)
    x1c, y1c = min(w, x1), min(h, y1)
    if x1c <= x0c or y1c <= y0c:
        return None
    sub = img[y0c:y1c, x0c:x1c]
    saida = np.full((2 * r, 2 * r) + sub.shape[2:], 235, dtype=img.dtype)
    saida[py0:py0 + sub.shape[0], px0:px0 + sub.shape[1]] = sub
    return saida


def folha(pasta_film, nome, cfg, video, destino):
    import cv2
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    c = os.path.join(pasta_film, nome + "_trajetorias.csv")
    if not os.path.exists(c):
        alt = [f for f in os.listdir(pasta_film) if f.endswith("_trajetorias.csv")]
        if not alt:
            print("  %s: sem CSV de trajetorias" % nome)
            return None
        c = os.path.join(pasta_film, alt[0])
    df = pd.read_csv(c, usecols=["quadro", "tempo_s", "arena", "id", "x_px", "y_px",
                                 "area_px", "status"])
    mmpx = float(cfg["mm_por_pixel"])
    lado_px = LADO_MM / mmpx

    quadros = np.sort(df["quadro"].unique())
    if not len(quadros):
        print("  %s: CSV vazio" % nome)
        return None
    escolhidos = sorted({int(quadros[0]), int(quadros[len(quadros) // 2]), int(quadros[-1])})[:N_QUADROS]

    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        print("  %s: nao abriu o video %s" % (nome, video))
        return None
    imgs = {}
    for q in escolhidos:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(q))
        ok, im = cap.read()
        if ok:
            imgs[q] = M._preparar(im, cfg)
    cap.release()
    if not imgs:
        print("  %s: nao consegui ler quadro nenhum" % nome)
        return None

    sub = df[df["quadro"].isin(imgs)]
    grupos = {
        "RECUSADOS pelo classificador": sub[sub["status"] == "recusado"],
        "ACEITOS como inseto": sub[sub["id"] > 0],
        "objetos PERMANENTES (fixo)": sub[sub["status"] == "fixo"],
    }
    painel, vazios = [], []
    for titulo, d in grupos.items():
        d = d.sort_values("area_px", ascending=False).head(MAX_POR_TIPO)
        itens = []
        for _, r in d.iterrows():
            im = imgs.get(int(r["quadro"]))
            if im is None:
                continue
            rec = recorte(im, r["x_px"], r["y_px"], lado_px)
            if rec is not None:
                itens.append((rec, "%s  %.1f mm2" % (r["arena"], r["area_px"] * mmpx ** 2)))
        if itens:
            painel.append((titulo, itens))
        else:
            vazios.append(titulo)
    if not painel:
        print("  %s: nada para mostrar" % nome)
        return None

    cols = 10
    linhas_por = [max(1, math.ceil(len(it) / cols)) for _, it in painel]
    total_lin = sum(linhas_por) + len(painel)          # +1 linha de titulo cada
    fig, axes = plt.subplots(total_lin, cols,
                             figsize=(1.35 * cols, 1.5 * total_lin), squeeze=False)
    for ax in axes.ravel():
        ax.axis("off")
    lin = 0
    for (titulo, itens), nl in zip(painel, linhas_por):
        axes[lin][0].text(0, 0.35, "%s  (%d)" % (titulo, len(itens)),
                          fontsize=13, fontweight="bold", transform=axes[lin][0].transAxes)
        lin += 1
        for k, (rec, rot) in enumerate(itens):
            ax = axes[lin + k // cols][k % cols]
            ax.imshow(cv2.cvtColor(rec, cv2.COLOR_BGR2RGB) if rec.ndim == 3 else rec,
                      cmap=None if rec.ndim == 3 else "gray")
            ax.set_title(rot, fontsize=7)
            ax.axis("off")
        lin += nl
    nota = ("  |  sem nenhum: %s" % ", ".join(vazios)) if vazios else ""
    fig.suptitle("%s  |  recortes de %.0f mm, %d instante(s) do trecho lido%s\n"
                 "Se os RECUSADOS forem insetos, o classificador e que precisa ser "
                 "retreinado. Se forem risco, borda do disco ou reflexo, o problema "
                 "esta no limiar e na area." % (nome, LADO_MM, len(imgs), nota),
                 fontsize=12)
    fig.tight_layout(rect=[0, 0, 1, 0.965])
    fig.savefig(destino, dpi=110)
    plt.close(fig)
    print("  %-40s %s" % (nome, destino))
    return destino


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    pasta = sys.argv[1].rstrip("\\/")
    pedidas = set(sys.argv[2:])
    MD.usar_rodada(pasta)
    mapa = MD.ler_mapa(MD.MAPA_PADRAO)
    rod = MD.ler_rodada(pasta)
    previstas = set(rod.get("filmagens") or [])
    alvos = [r for r in mapa
             if (not pedidas or r["nome"] in pedidas)
             and (not previstas or r["nome"] in previstas)]
    if not alvos:
        print("nenhuma filmagem desta rodada bate com o que foi pedido")
        return 1
    print("folha de recusados: %d filmagem(ns)" % len(alvos))
    feitas = 0
    for r in alvos:
        nome = r["nome"]
        pf = MD.pasta_da_filmagem(pasta, r)
        if pf is None:
            continue
        cfg_cam = os.path.join(MD.CFG_DIR, nome + "_config.yaml")
        if not os.path.exists(cfg_cam):
            print("  %s: sem config" % nome)
            continue
        cfg = M.carregar_config(cfg_cam)
        MD.conferir_projeto(cfg, nome, MD.PROJETO["nome"])
        video = r.get("caminho")
        if not video or not os.path.exists(video):
            print("  %s: video nao encontrado" % nome)
            continue
        try:
            if folha(pf, nome, cfg, video, os.path.join(pf, nome + "_folha_recusados.png")):
                feitas += 1
        except Exception as exc:
            print("  %s: falhou (%r)" % (nome, exc))
    print("\n%d folha(s) gerada(s). Abra as imagens e confira o que ficou nos "
          "RECUSADOS: inseto de verdade ali e deteccao perdida." % feitas)
    return 0


if __name__ == "__main__":
    sys.exit(main())
