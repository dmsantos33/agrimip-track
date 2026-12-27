# -*- coding: utf-8 -*-
"""Teto da deteccao: quantos insetos PODEM estar sendo perdidos por placa.

Nao mexe em nada da rodada: le so os <nome>_trajetorias.csv ja gravados.

Dois criterios, um generoso e um estreito, que cercam a resposta:

LARGO  rec_transitorio_por_quadro
  candidato recusado que (a) tem area dentro da faixa dos ACEITOS DAQUELA placa
  (p5 a p95, o que absorve a diferenca de exposicao entre filmagens) e (b) nao
  cai numa celula de 2 mm ocupada em 5% ou mais dos quadros. Reflexo, borda do
  papel e arco da parede sao fixos e caem fora por (b). E o maximo concebivel,
  porque reflexo que muda de lugar com a deriva da luz tambem entra.

ESTREITO rec_buraco_trilha_por_quadro
  candidato recusado com area de inseto que esta a menos de 5 mm de uma
  deteccao ACEITA do quadro anterior e que nao tem nenhuma aceita perto no
  proprio quadro. Ou seja: havia um inseto ali, a trilha abriu um buraco, e o
  recusado esta exatamente no buraco. E a perda que se pode PROVAR.

  Limite conhecido deste criterio: ele so ve o inseto que foi aceito em algum
  momento. Inseto que nunca e aceito (parado em cima de um reflexo a filmagem
  inteira, ou fraco demais na filmagem estourada) nao aparece aqui.
"""
import os
import sys
import glob
import time

import json

import numpy as np
import pandas as pd
import yaml

CFG = ""                 # preenchido pela _rodada.json da pasta recebida
CELULA_MM = 2.0
LIM_FIXO = 0.05          # celula ocupada em 5% ou mais dos quadros = estrutura fixa
RAIO_MM = 5.0            # quanto um psilideo anda em 1 s (2 a 3 mm/s em movimento)
COLS = ["quadro", "arena", "id", "x_px", "y_px", "area_px", "status"]


def achar_configs(pasta):
    """A pasta dos configs sai da _rodada.json da propria rodada, como nos
    outros programas, para dois projetos nao se misturarem."""
    global CFG
    cam = os.path.join(pasta, "_rodada.json")
    if os.path.exists(cam):
        with open(cam, encoding="utf-8") as fh:
            CFG = json.load(fh).get("configs") or ""
    if not CFG or not os.path.isdir(CFG):
        # 22/10/2026: a pasta do AGRIMIP Track mudou de lugar e a _rodada.json
        # guarda o caminho antigo. Cai na pasta de configs do projeto da rodada,
        # do mesmo jeito que projeto.da_rodada faz para os outros programas.
        try:
            import projeto
            _, CFG, _ = projeto.da_rodada(pasta)
        except Exception:
            CFG = ""
    if not CFG or not os.path.isdir(CFG):
        raise SystemExit("nao achei a pasta dos configs pela _rodada.json de %s" % pasta)
    return CFG


def mm_por_pixel(nome):
    # pelo motor, e nao lendo o arquivo direto: assim a escala calculada pelo
    # diametro (escala_automatica) vale aqui tambem
    import agrimip_motor as M
    cam = os.path.join(CFG, nome + "_config.yaml")
    mmpx = M.carregar_config(cam).get("mm_por_pixel")
    if not mmpx:
        raise SystemExit("!! %s: o config nao tem mm_por_pixel (%s). Sem escala nao ha "
                         "como medir em mm. Preencha a escala ou ligue escala_automatica "
                         "com o diametro declarado." % (nome, cam))
    return float(mmpx)


def uma_placa(d, mmpx, n_quadros):
    ok = d[(d["status"].isin(("ok", "novo"))) & (d["id"] > 0)]
    rec = d[d["status"] == "recusado"]
    s = {"aceitos_por_quadro": len(ok) / n_quadros,
         "recusados_por_quadro": len(rec) / n_quadros,
         "rec_area_inseto_por_quadro": 0.0,
         "rec_transitorio_por_quadro": 0.0,
         "rec_buraco_trilha_por_quadro": 0.0,
         "area_p5_mm2": np.nan, "area_p95_mm2": np.nan}
    if not len(ok) or not len(rec):
        return s
    a_ok = ok["area_px"].to_numpy() * mmpx * mmpx
    lo, hi = np.percentile(a_ok, 5), np.percentile(a_ok, 95)
    s["area_p5_mm2"], s["area_p95_mm2"] = lo, hi
    a_rec = rec["area_px"].to_numpy() * mmpx * mmpx
    r = rec[(a_rec >= lo) & (a_rec <= hi)]
    s["rec_area_inseto_por_quadro"] = len(r) / n_quadros
    if not len(r):
        return s

    # ---- LARGO: recorrencia posicional
    cx = np.floor(r["x_px"].to_numpy() * mmpx / CELULA_MM).astype(np.int64)
    cy = np.floor(r["y_px"].to_numpy() * mmpx / CELULA_MM).astype(np.int64)
    chave = cx * 1000003 + cy
    par = np.unique(np.stack([chave, r["quadro"].to_numpy()], axis=1), axis=0)
    cel, n_q = np.unique(par[:, 0], return_counts=True)
    fixa = set(cel[(n_q / float(n_quadros)) >= LIM_FIXO].tolist())
    s["rec_transitorio_por_quadro"] = sum(1 for k in chave if k not in fixa) / n_quadros

    # ---- ESTREITO: buraco de trilha
    quadros = np.sort(d["quadro"].unique())
    idx = {q: i for i, q in enumerate(quadros)}
    A = {}
    for q, g in ok.groupby("quadro"):
        A[idx[q]] = np.stack([g["x_px"].to_numpy() * mmpx,
                              g["y_px"].to_numpy() * mmpx], axis=1)
    n = 0
    for q, g in r.groupby("quadro"):
        i = idx[q]
        ant, atu = A.get(i - 1), A.get(i)
        if ant is None or not len(ant):
            continue
        p = np.stack([g["x_px"].to_numpy() * mmpx,
                      g["y_px"].to_numpy() * mmpx], axis=1)
        perto = np.sqrt(((p[:, None, :] - ant[None, :, :]) ** 2).sum(2)).min(1) <= RAIO_MM
        if atu is not None and len(atu):
            perto &= np.sqrt(((p[:, None, :] - atu[None, :, :]) ** 2).sum(2)).min(1) > RAIO_MM
        n += int(perto.sum())
    s["rec_buraco_trilha_por_quadro"] = n / float(n_quadros)
    return s


def uma_filmagem(cam, nome):
    mmpx = mm_por_pixel(nome)
    d = pd.read_csv(cam, usecols=COLS)
    n_quadros = d["quadro"].nunique()
    linhas = []
    for placa, g in d.groupby("arena"):
        r = uma_placa(g, mmpx, n_quadros)
        r["filmagem"], r["placa"], r["quadros"] = nome, placa, n_quadros
        linhas.append(r)
    return linhas


def main():
    pasta = sys.argv[1]
    saida = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        pasta, "TETO_deteccao_por_placa.csv")
    print("configs: %s" % achar_configs(pasta))
    tudo = []
    for cam in sorted(glob.glob(os.path.join(pasta, "*", "*_trajetorias.csv"))):
        nome = os.path.basename(cam)[:-len("_trajetorias.csv")]
        t0 = time.time()
        try:
            tudo += uma_filmagem(cam, nome)
            print("ok  %-36s %.0f s" % (nome, time.time() - t0), flush=True)
        except Exception as e:
            print("!! %s: %r" % (nome, e), flush=True)
    if not tudo:
        raise SystemExit("!! nenhuma filmagem lida em %s: nada a escrever" % pasta)
    t = pd.DataFrame(tudo)
    t["teto_largo_por_quadro"] = t["aceitos_por_quadro"] + t["rec_transitorio_por_quadro"]
    t["teto_estreito_por_quadro"] = (t["aceitos_por_quadro"]
                                     + t["rec_buraco_trilha_por_quadro"])
    t.to_csv(saida, index=False)
    print(t.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
