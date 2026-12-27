# -*- coding: utf-8 -*-
"""
medidas_por_janela.py  -  medidas por placa em janelas de tempo (por hora, por
padrao) e, se pedido, a serie temporal completa, a partir do que a leitura ja
gravou. Nao le o video de novo.

    python medidas_por_janela.py PASTA_DA_FILMAGEM CONFIG [--serie]

PASTA_DA_FILMAGEM  pasta de uma filmagem dentro da rodada (a que tem o
                   <nome>_trajetorias.csv)
CONFIG             o config usado na leitura (configs/<nome>_config.yaml)
--serie            grava tambem a serie temporal inteira em CSV compactado

Grava, na pasta da filmagem:
  <nome>_por_placa_janelas.xlsx  aba POR_PLACA, uma linha por placa e janela,
                                 no mesmo leiaute da aba POR_PLACA do motor
  <nome>_por_placa_janelas.csv   a mesma tabela em texto
  <nome>_serie_temporal.csv.gz   (com --serie) todas as linhas da serie

Por que existe: o motor 6.3.0 tem as funcoes de janela (janelas_do_config e
metricas_placa com inicio e fim), mas o comando "tudo" grava so a linha
"total" de cada placa. Aqui as mesmas funcoes do motor sao chamadas janela
por janela; a linha "total" continua sendo a do motor. As janelas seguem as
chaves do config: janela_min (60 = por hora), janelar_acima_de_min e
janelas_personalizadas.

A aba serie_temporal do <nome>_metricas.xlsx do motor para em 1.000.000 de
linhas, sem aviso, porque o Excel nao passa de 1.048.576 linhas por aba. Numa
filmagem de 8 h com 10 insetos por placa a serie passa disso. Com --serie a
serie inteira sai em CSV (o Excel nao abre arquivo desse tamanho por inteiro;
use R, Python ou o Power Query).
"""
import argparse
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)

LIMITE_EXCEL_DO_MOTOR = 1000000


def fps_das_trajetorias(df):
    """fps do video pelas proprias trajetorias (quadro dividido por tempo)."""
    ok = df["tempo_s"] > 0
    if not ok.any():
        return None
    return float((df.loc[ok, "quadro"] / df.loc[ok, "tempo_s"]).median())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("pasta")
    ap.add_argument("config")
    ap.add_argument("--serie", action="store_true")
    a = ap.parse_args(argv)
    import pandas as pd
    import agrimip_motor as M

    pasta = os.path.abspath(a.pasta.rstrip("\\/"))
    nome = os.path.basename(pasta)
    csv = os.path.join(pasta, nome + "_trajetorias.csv")
    if not os.path.exists(csv):
        print("[janelas] %s: sem %s (a leitura falhou ou foi interrompida). Nada a fazer."
              % (nome, os.path.basename(csv)))
        return 0
    cfg = M.carregar_config(a.config)
    cfg = M.aplicar_escala(cfg)
    df = pd.read_csv(csv)
    if df.empty:
        print("[janelas] %s: trajetorias vazias. Nada a fazer." % nome)
        return 0
    fps = fps_das_trajetorias(df) or 30.0
    t0, t1 = float(df["tempo_s"].min()), float(df["tempo_s"].max())
    video = os.path.basename((cfg.get("auditoria") or {}).get("filmagem") or nome)
    janelas = M.janelas_do_config(cfg, t0, t1)
    if not janelas:
        print("[janelas] %s: leitura de %.0f min; o config so divide em janelas acima de "
              "%s min (janelar_acima_de_min). Fica so a linha total do motor."
              % (nome, (t1 - t0) / 60.0, cfg.get("janelar_acima_de_min")))
    else:
        linhas = []
        for rotulo, ini, fim in janelas:
            sub = df[(df["tempo_s"] >= ini) & (df["tempo_s"] < fim)]
            parcial = M.metricas_placa(None, cfg, fps, ini, fim, df=sub.copy())
            for r in parcial:
                r["janela"] = rotulo
                r["video"] = video
            linhas.extend(parcial)
            print("[janelas] %s: %s (%.0f a %.0f min), %d placa(s)"
                  % (nome, rotulo, ini / 60.0, fim / 60.0, len(parcial)))
        tab = M.tabela_placa(linhas)
        base = os.path.join(pasta, nome + "_por_placa_janelas")
        tab.to_csv(base + ".csv", index=False, encoding="utf-8-sig")
        with pd.ExcelWriter(base + ".xlsx", engine="openpyxl") as wr:
            tab.to_excel(wr, sheet_name="POR_PLACA", index=False, startrow=3)
            ws = wr.sheets["POR_PLACA"]
            ws["A1"] = "Resultado por placa e por janela de tempo"
            ws["A2"] = ("Mesmas funcoes do motor (metricas_placa), recalculadas em cada janela "
                        "do config (janela_min = %s min). A linha total fica no "
                        "<nome>_por_placa.xlsx do motor." % cfg.get("janela_min"))
        print("[janelas] gravado %s.xlsx e .csv (%d linhas)" % (base, len(tab)))
    if a.serie:
        _resumo, series = M.calcular_metricas(csv, cfg, fps)
        destino = os.path.join(pasta, nome + "_serie_temporal.csv.gz")
        pd.DataFrame(series).to_csv(destino, index=False, compression="gzip")
        print("[serie] %d linhas gravadas em %s" % (len(series), destino))
        if len(series) > LIMITE_EXCEL_DO_MOTOR:
            print("[serie] AVISO: a aba serie_temporal do %s_metricas.xlsx guarda so as "
                  "primeiras %d linhas; a serie inteira tem %d e esta no CSV acima."
                  % (nome, LIMITE_EXCEL_DO_MOTOR, len(series)))
    else:
        estimada = int((df["id"] >= 0).sum()) if "id" in df.columns else 0
        if estimada > LIMITE_EXCEL_DO_MOTOR:
            print("[serie] AVISO: a serie temporal desta leitura tem cerca de %d linhas; a aba "
                  "serie_temporal do %s_metricas.xlsx para em %d. Para a serie inteira, use "
                  "'Serie completa' na tela Conferir (grava CSV)."
                  % (estimada, nome, LIMITE_EXCEL_DO_MOTOR))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
