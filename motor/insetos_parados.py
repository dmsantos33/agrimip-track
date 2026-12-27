# -*- coding: utf-8 -*-
"""Inseto morto ou derrubado: detecta, marca para conferencia e compensa.

Pos-processamento sobre o CSV de trajetorias de uma filmagem (nada precisa ser
relido). Usado pelo resumo da rodada; tambem roda sozinho:

    python insetos_parados.py <pasta_da_filmagem> [config.yaml]

Como acha o inseto parado (versao de 09/09/2026, calibrada na leitura de 4 h):

1. Agrupa as DETECCOES de inseto (status ok/novo, todas, nao so as marcadas
   imoveis) que caem no mesmo ponto da placa, dentro de RAIO_MM. Um objeto so
   entra se o desvio da posicao for menor que DESVIO_MAX_MM: inseto parado tem
   desvio de 0,1 a 0,3 mm; celula por onde passam varios insetos tem 1 a 2 mm.
   A coluna `fixo` = 2 (imovel, do mecanismo da cena inicial) vira so uma
   evidencia a mais (`frac_imovel_pct`), porque na leitura de 4 h ela dispara
   pouco: um inseto que ocupa o ponto menos da metade da janela nao entra na
   mediana temporal e continua sendo detectado como deteccao comum.
2. Para cada objeto acha a MAIOR PARADA QUE TERMINA NA ULTIMA DETECCAO: o
   instante em que ele parou (`parou_min`) e dai em diante ficou ali, com
   presenca de PRESENCA_MIN dos quadros (o classificador pisca; buraco curto
   nao e movimento).
3. Regra (decisao do Daniel, 08 e 09/09/2026): parou e NAO ANDOU MAIS ate o
   fim do trecho, por DUR_MORTO_MIN ou mais, FORA do disco = morto ou
   derrubado (morto = S). Em cima do disco, ou ate BORDA_MM da borda, e
   alimentacao: continua vivo. Parada que termina antes do fim do trecho e
   descanso: o inseto voltou a andar.
   Os limites de tempo sao limitados pelo tamanho do trecho (numa leitura de
   15 min viram 3 e 12 min), para o mesmo programa servir aos dois casos.
4. Objeto "fixo" que o classificador aceitou como inseto (estava la desde o
   inicio da filmagem: morto antes, ou sujeira parecida) entra na ficha como
   candidato e SO desconta se for confirmado a mao (morto = S no CSV).
5. Escreve na pasta da filmagem:
     <nome>_parados.csv   um objeto por linha, com a coluna "morto" (S/N) que
                          pode ser editada; o programa rele e obedece. Ao
                          reescrever, o S/N e a observacao editados ficam.
     <nome>_parados.png   ficha de conferencia: cada placa com os objetos
                          numerados e, por objeto, o recorte no inicio do
                          trecho, no instante em que parou e no fim (precisa
                          do video).
6. Devolve as metricas por placa recalculadas SEM as deteccoes dos objetos
   mortos e dividindo pelos insetos vivos (declarados menos mortos), com
   sufixo _vivos. As versoes por inseto declarado continuam na tabela.

Ressalva: sem estimulo, o video nao separa morto de derrubado, e derrubado por
um produto de acao rapida e efeito do tratamento. Por isso o numero de
parados fora do disco sai como variavel propria (knockdown/mortalidade), e as
metricas de comportamento saem das duas formas.
"""
import os
import sys
import csv
import math

import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
if AQUI not in sys.path:
    sys.path.insert(0, AQUI)
import agrimip_motor as M

RAIO_MM = 2.0          # deteccoes dentro disto do mesmo ponto sao o mesmo objeto
DESVIO_MAX_MM = 0.8    # desvio mediano da posicao: acima disto nao e um corpo parado
PRESENCA_MIN = 0.80    # fracao dos quadros da parada em que o objeto e visto
DUR_FICHA_MIN = 30.0   # parada minima (min) para o objeto aparecer na ficha
DUR_MORTO_MIN = 120.0  # parada minima (min) ate o fim para contar como morto
FIM_TOL = 0.02         # "ate o fim": ultima deteccao nos ultimos 2% do trecho
BORDA_MM = 3.0         # ate isto FORA da borda do disco conta como no disco
RECORTE_MM = 12.0      # lado do recorte de cada objeto na ficha

CAMPOS = ["filmagem", "placa", "objeto", "tipo", "parou_min", "ate_min",
          "duracao_parado_min", "presenca_pct", "desvio_pos_mm", "frac_imovel_pct",
          "x_px", "y_px", "x_mm_do_disco", "y_mm_do_disco", "d_borda_disco_mm",
          "d_parede_mm", "morto", "observacao"]

# metricas que saem tambem na versao _vivos
METRICAS_VIVOS = [
    "insetos_detectados_por_quadro", "insetos_nao_vistos_por_quadro",
    "pct_insetos_em_disco", "pct_tempo_junto_a_parede",
    "dist_media_a_borda_do_disco_mm", "velocidade_media_mm_s",
    "velocidade_media_em_movimento_mm_s", "distancia_por_inseto_mm_por_min",
    "taxa_mobilidade_pct", "taxa_exploracao_pct",
]

TIPOS_PARADO_ATE_O_FIM = ("morto_ou_derrubado", "parado_no_disco",
                          "parado_ate_o_fim_curto")


# ---------------------------------------------------------------------------
# 1. objetos parados
# ---------------------------------------------------------------------------

def _limites(dur_trecho_min):
    """Parada minima para entrar na ficha e para contar como morto.

    A da ficha acompanha o trecho (20% dele, ate 30 min), para uma leitura
    curta ainda mostrar alguma coisa. A de morto e ABSOLUTA: 2 h paradas. Num
    trecho de 15 min ninguem chega la, e e assim que tem de ser: psilideo
    saudavel fica parado 12 dos 15 min sem nenhum problema (medido na
    testemunha), entao leitura curta nao diz nada sobre morte.
    """
    ficha = min(DUR_FICHA_MIN, 0.20 * dur_trecho_min)
    return ficha, DUR_MORTO_MIN


def objetos_da_filmagem(df, cfg, fps, nome=""):
    """Objetos parados (por posicao) e fixos aceitos, por placa."""
    cfg = M.aplicar_escala(dict(cfg))
    mmpx = float(cfg.get("mm_por_pixel") or 1.0)
    quadros = np.sort(df["quadro"].unique())
    nq = max(1, len(quadros))
    pos = pd.Series(np.arange(nq), index=quadros)
    if "tempo_s" in df.columns:
        t0 = float(df["tempo_s"].min()) / 60.0
        t1 = float(df["tempo_s"].max()) / 60.0
    else:
        passo = M.resolver_passo(cfg, fps)
        t0 = float(quadros[0]) / float(fps or 30.0) / 60.0
        t1 = t0 + nq * passo / float(fps or 30.0) / 60.0
    dur = max(t1 - t0, 1e-6)
    dtm = dur / nq                                    # minutos de filme por quadro lido (medio)
    # minuto de FILME de cada quadro lido. Na leitura inteira e uma reta; na
    # leitura por amostras tem degraus entre uma amostra e a seguinte, e e por
    # ele que "parou no minuto X" e "parado por Y min" contam o tempo real do
    # ensaio, e nao o numero de quadros lidos
    if "tempo_s" in df.columns:
        tmin = (df.groupby("quadro")["tempo_s"].first().reindex(quadros).to_numpy(float)
                / 60.0)
    else:
        tmin = t0 + np.arange(nq) * dtm
    dt_quadro = float(np.median(np.diff(tmin))) if nq > 1 else dtm   # 1 quadro lido, em min
    dur_ficha, dur_morto = _limites(dur)
    minimo = max(5, int(math.ceil(dur_ficha / dtm * PRESENCA_MIN)))
    raio_px = RAIO_MM / mmpx
    lado = 1.0 / mmpx                                 # celula de 1 mm

    fx_all = (pd.to_numeric(df["fixo"], errors="coerce").fillna(0)
              if "fixo" in df.columns else pd.Series(0, index=df.index))
    det = df[df["status"].isin(("ok", "novo"))]
    saida = []
    for a in cfg.get("arenas") or []:
        pl = a.get("nome", "arena")
        z = (a.get("zonas") or [None])[0]
        try:
            cxa, cya = M.centro_da_forma(a)
        except Exception:
            cxa, cya = np.nan, np.nan
        czx = czy = np.nan
        if z:
            try:
                czx, czy = M.centro_da_forma(z)
            except Exception:
                pass

        achados = []
        sub = det[det["arena"] == pl]
        if len(sub) >= minimo:
            x = sub["x_px"].to_numpy(float)
            y = sub["y_px"].to_numpy(float)
            i = pos.reindex(sub["quadro"].to_numpy()).to_numpy()
            imv = (fx_all.reindex(sub.index).to_numpy() == 2)
            cx = np.floor(x / lado).astype(np.int64)
            cy = np.floor(y / lado).astype(np.int64)
            chave = cx * 1000003 + cy
            uniq, inv, cont = np.unique(chave, return_inverse=True, return_counts=True)
            usado = np.zeros(len(x), bool)
            for k in np.argsort(-cont):
                # a celula de 1 mm ve so parte do objeto; 0,4 da conta minima
                # ja garante que vale a pena olhar a bola de RAIO_MM em volta
                if cont[k] < minimo * 0.4:
                    break
                sel = (inv == k) & ~usado
                if sel.sum() < minimo * 0.4:
                    continue
                mx, my = float(np.median(x[sel])), float(np.median(y[sel]))
                for _ in range(2):                    # centra a bola no objeto
                    sel = (~usado) & ((x - mx) ** 2 + (y - my) ** 2 <= raio_px ** 2)
                    if sel.sum() < minimo:
                        break
                    mx, my = float(np.median(x[sel])), float(np.median(y[sel]))
                if sel.sum() < minimo:
                    continue
                idx = np.unique(i[sel])
                n = len(idx)
                if n < minimo:
                    continue
                usado |= sel
                # maior parada que TERMINA na ultima deteccao do objeto
                span = idx[-1] - idx + 1
                pres = (n - np.arange(n)) / span
                dur_filme = tmin[idx[-1]] - tmin[idx] + dt_quadro   # min de FILME
                bons = np.where((pres >= PRESENCA_MIN) & (dur_filme >= dur_ficha))[0]
                if not len(bons):
                    continue
                k0 = int(bons[0])
                i0, i1 = int(idx[k0]), int(idx[-1])
                dd = np.hypot(x[sel] - mx, y[sel] - my) * mmpx
                desvio = float(np.median(dd))
                if desvio > DESVIO_MAX_MM:
                    continue
                achados.append({
                    "x": mx, "y": my, "i0": i0, "i1": i1,
                    "presenca": float(pres[k0]), "desvio": desvio,
                    "imovel": float(imv[sel].mean()),
                    "quadro_parou": int(quadros[i0]),
                    "ate_o_fim": (nq - 1 - i1) <= FIM_TOL * nq,
                    "fixo": False,
                })

        # objetos permanentes aceitos pelo classificador (desde antes do trecho)
        fxr = df[(df["arena"] == pl) & (df["status"] == "fixo")]
        if len(fxr):
            xf = fxr["x_px"].to_numpy(float)
            yf = fxr["y_px"].to_numpy(float)
            i = pos.reindex(fxr["quadro"].to_numpy()).to_numpy()
            cx = np.floor(xf / lado).astype(np.int64)
            cy = np.floor(yf / lado).astype(np.int64)
            uniq, inv, cont = np.unique(cx * 1000003 + cy, return_inverse=True,
                                        return_counts=True)
            usado = np.zeros(len(xf), bool)
            for k in np.argsort(-cont):
                if cont[k] < minimo * 0.4:
                    break
                sel = (~usado) & (inv == k)
                if sel.sum() < minimo * 0.4:
                    continue
                mx, my = float(np.median(xf[sel])), float(np.median(yf[sel]))
                sel = (~usado) & ((xf - mx) ** 2 + (yf - my) ** 2 <= raio_px ** 2)
                if sel.sum() < minimo:
                    continue
                usado |= sel
                idx = np.unique(i[sel])
                achados.append({
                    "x": mx, "y": my, "i0": int(idx[0]), "i1": int(idx[-1]),
                    "presenca": len(idx) / float(idx[-1] - idx[0] + 1),
                    "desvio": float(np.median(np.hypot(xf[sel] - mx, yf[sel] - my)) * mmpx),
                    "imovel": 0.0, "quadro_parou": int(quadros[int(idx[0])]),
                    "ate_o_fim": False, "fixo": True,
                })

        achados.sort(key=lambda o: (not o["ate_o_fim"], o["i0"] - o["i1"]))
        for k, o in enumerate(achados, start=1):
            dura = float(tmin[o["i1"]] - tmin[o["i0"]] + dt_quadro)   # min de filme
            d_borda = np.nan
            xz = yz = np.nan
            no_disco = False
            if z:
                no_disco = bool(M.dentro_da_zona(o["x"], o["y"], z))
                if np.isfinite(czx):
                    xz, yz = (o["x"] - czx) * mmpx, (o["y"] - czy) * mmpx
                    if z.get("tipo") == "circulo" and z.get("raio"):
                        d_borda = (math.hypot(o["x"] - czx, o["y"] - czy)
                                   - float(z["raio"])) * mmpx
            d_parede = np.nan
            if np.isfinite(cxa) and a.get("tipo") == "circulo" and a.get("raio"):
                d_parede = (float(a["raio"]) - math.hypot(o["x"] - cxa, o["y"] - cya)) * mmpx
            junto = no_disco or (np.isfinite(d_borda) and d_borda <= BORDA_MM)
            if o["fixo"]:
                tipo = "fixo_aceito"
            elif not o["ate_o_fim"]:
                tipo = "parou_e_voltou_a_andar"
            elif dura < dur_morto:
                tipo = "parado_ate_o_fim_curto"
            elif junto:
                tipo = "parado_no_disco"
            else:
                tipo = "morto_ou_derrubado"
            saida.append({
                "filmagem": nome, "placa": pl, "objeto": "%s-%d" % (pl, k),
                "tipo": tipo,
                "parou_min": round(float(tmin[o["i0"]]), 1),
                "ate_min": round(float(tmin[o["i1"]] + dt_quadro), 1),
                "duracao_parado_min": round(dura, 1),
                "presenca_pct": round(100.0 * o["presenca"], 1),
                "desvio_pos_mm": round(o["desvio"], 2),
                "frac_imovel_pct": round(100.0 * o["imovel"], 1),
                "x_px": round(o["x"], 1), "y_px": round(o["y"], 1),
                "x_mm_do_disco": round(xz, 1) if np.isfinite(xz) else "",
                "y_mm_do_disco": round(yz, 1) if np.isfinite(yz) else "",
                "d_borda_disco_mm": round(d_borda, 1) if np.isfinite(d_borda) else "",
                "d_parede_mm": round(d_parede, 1) if np.isfinite(d_parede) else "",
                "morto": _padrao(tipo), "observacao": "",
                "_quadro_parou": o["quadro_parou"],
            })
    return saida


# ---------------------------------------------------------------------------
# 2. CSV editavel (S/N) e ficha
# ---------------------------------------------------------------------------

def _padrao(tipo):
    return "S" if tipo == "morto_ou_derrubado" else "N"


def _ler_csv_parados(caminho):
    if not os.path.exists(caminho):
        return []
    with open(caminho, encoding="utf-8-sig", newline="") as fh:
        texto = fh.read()
    if not texto.strip():
        return []
    sep = ";" if texto.count(";") >= texto.count(",") else ","
    return list(csv.DictReader(texto.splitlines(), delimiter=sep))


def mesclar_com_editado(objs, caminho_csv, mmpx):
    """Mantem o S/N e a observacao editados a mao: casa por placa e posicao
    (3 mm). So vale como edicao o S/N que DIFERE do padrao da regra para o tipo
    que a linha antiga tinha (ou que veio com observacao); o resto e
    recalculado, para uma regra nova nao ficar presa ao padrao antigo."""
    antigos = _ler_csv_parados(caminho_csv)
    if not antigos:
        return objs, 0
    tol = 3.0 / float(mmpx or 1.0)
    n = 0
    for o in objs:
        for v in antigos:
            if str(v.get("placa", "")).strip() != o["placa"]:
                continue
            try:
                d = math.hypot(float(str(v["x_px"]).replace(",", ".")) - o["x_px"],
                               float(str(v["y_px"]).replace(",", ".")) - o["y_px"])
            except (KeyError, ValueError):
                continue
            if d <= tol:
                m = str(v.get("morto", "")).strip().upper()
                obs = (v.get("observacao", "") or "").strip()
                editado = m in ("S", "N") and (m != _padrao(str(v.get("tipo", "")).strip()) or obs)
                if editado:
                    if m != o["morto"]:
                        n += 1
                    o["morto"] = m
                o["observacao"] = obs
                break
    return objs, n


def escrever_csv_parados(objs, caminho_csv):
    with open(caminho_csv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CAMPOS, delimiter=";", extrasaction="ignore")
        w.writeheader()
        for o in objs:
            w.writerow({k: (str(o.get(k, "")).replace(".", ",")
                            if isinstance(o.get(k), float) else o.get(k, ""))
                        for k in CAMPOS})


def _quadro(cap, idx, cfg):
    cap.set(1, int(idx))          # cv2.CAP_PROP_POS_FRAMES
    ok, q = cap.read()
    if not ok:
        return None
    return M._preparar(q, cfg)


COR = {"morto_ou_derrubado": "red", "parado_no_disco": "orange",
       "parado_ate_o_fim_curto": "gold", "fixo_aceito": "deepskyblue"}
ROTULO = {"morto_ou_derrubado": "PAROU e nao andou mais, fora do disco",
          "parado_no_disco": "parado ate o fim, no disco",
          "parado_ate_o_fim_curto": "parado ate o fim, pouco tempo",
          "parou_e_voltou_a_andar": "parou e voltou a andar",
          "fixo_aceito": "FIXO desde o inicio da filmagem"}


def ficha(objs, df, cfg, video, destino_png, nome="", rotulo_trecho=""):
    """PNG de conferencia: por placa, a placa com os objetos numerados e, por
    objeto, o recorte no inicio do trecho, quando parou e no fim."""
    import cv2
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle

    cfg = M.aplicar_escala(dict(cfg))
    mmpx = float(cfg.get("mm_por_pixel") or 1.0)
    quadros = np.sort(df["quadro"].unique())
    q_ini, q_fim = int(quadros[0]), int(quadros[-1])
    precisa = sorted({q_ini, q_fim} | {int(o.get("_quadro_parou") or q_ini) for o in objs})
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise RuntimeError("nao abriu o video %s" % video)
    imgs = {}
    for q in precisa:
        im = _quadro(cap, q, cfg)
        if im is not None:
            imgs[q] = im
    cap.release()
    if q_fim not in imgs and q_ini not in imgs:
        raise RuntimeError("nao li nenhum quadro de %s" % video)
    base = imgs.get(q_fim, imgs.get(q_ini))
    arenas = list(cfg.get("arenas") or [])
    # a ficha e para conferir quem parou e nao andou mais (e os fixos); quem
    # parou e voltou a andar fica so no CSV, senao a figura vira um mural
    objs = [o for o in objs if o["tipo"] in TIPOS_PARADO_ATE_O_FIM + ("fixo_aceito",)]
    if not objs:
        raise RuntimeError("nenhum objeto parado ate o fim: ficha nao faz sentido")
    n_obj_max = max([sum(1 for o in objs if o["placa"] == a.get("nome")) for a in arenas] + [1])
    cols = 1 + n_obj_max
    fig_w = max(10.0, 3.2 + 2.6 * n_obj_max)
    fig, axes = plt.subplots(len(arenas), cols, figsize=(fig_w, 3.1 * len(arenas)),
                             squeeze=False)
    rec = int(round(RECORTE_MM / mmpx))
    for i, a in enumerate(arenas):
        pl = a.get("nome")
        ax = axes[i][0]
        cx, cy, r = float(a["x"]), float(a["y"]), float(a.get("raio") or 100)
        x0, y0 = int(max(0, cx - r - 5)), int(max(0, cy - r - 5))
        x1, y1 = int(cx + r + 5), int(cy + r + 5)
        vis = base[y0:y1, x0:x1]
        ax.imshow(cv2.cvtColor(vis, cv2.COLOR_BGR2RGB) if vis.ndim == 3 else vis, cmap="gray")
        z = (a.get("zonas") or [None])[0]
        if z and z.get("raio"):
            ax.add_patch(Circle((float(z["x"]) - x0, float(z["y"]) - y0), float(z["raio"]),
                                fill=False, ec="lime", lw=0.8))
        meus = [o for o in objs if o["placa"] == pl]
        for k, o in enumerate(meus, start=1):
            cor = COR.get(o["tipo"], "yellow")
            ax.add_patch(Circle((o["x_px"] - x0, o["y_px"] - y0), 3.0 / mmpx,
                                fill=False, ec=cor, lw=1.4))
            ax.text(o["x_px"] - x0 + 3.5 / mmpx, o["y_px"] - y0, str(k), color=cor,
                    fontsize=9, fontweight="bold", va="center")
        ax.set_title("%s  (quadro do fim do trecho)" % pl, fontsize=9)
        ax.set_xticks([])
        ax.set_yticks([])
        for k in range(n_obj_max):
            ax2 = axes[i][k + 1]
            ax2.set_xticks([])
            ax2.set_yticks([])
            if k >= len(meus):
                ax2.axis("off")
                continue
            o = meus[k]
            qp = int(o.get("_quadro_parou") or q_ini)
            tiras = []
            for q in (q_ini, qp, q_fim):
                im = imgs.get(q, base)
                xa, ya = int(round(o["x_px"])), int(round(o["y_px"]))
                xx0, yy0 = max(0, xa - rec // 2), max(0, ya - rec // 2)
                c = im[yy0:yy0 + rec, xx0:xx0 + rec]
                if c.size == 0:
                    c = np.zeros((rec, rec, 3), np.uint8)
                c = cv2.resize(c, (120, 120), interpolation=cv2.INTER_NEAREST)
                tiras.append(c)
            tira = np.concatenate([np.concatenate([t, np.full((120, 3, 3), 255, np.uint8)],
                                                  axis=1) for t in tiras], axis=1)
            ax2.imshow(cv2.cvtColor(tira, cv2.COLOR_BGR2RGB) if tira.ndim == 3 else tira,
                       cmap="gray")
            ax2.set_title("%d: %s\nparou aos %.0f min, ficou %.0f min  morto=%s" % (
                k + 1, ROTULO.get(o["tipo"], o["tipo"]), o["parou_min"],
                o["duracao_parado_min"], o["morto"]),
                fontsize=8, color="red" if o["morto"] == "S" else "black")
            ax2.set_xlabel("inicio do trecho | quando parou | fim  (%.0f mm)" % RECORTE_MM,
                           fontsize=7)
    fig.suptitle("%s: conferencia de inseto parado%s\n"
                 "vermelho = parou e nao andou mais ate o fim, fora do disco "
                 "(morto ou derrubado, morto=S); laranja = parado ate o fim no disco "
                 "ou ate %.0f mm da borda (alimentando, morto=N)\n"
                 "amarelo = parado ate o fim por pouco tempo; azul = fixo desde o inicio "
                 "da filmagem (morto antes, ou sujeira). Para mudar: coluna 'morto' do CSV."
                 % (nome, (" | " + rotulo_trecho) if rotulo_trecho else "", BORDA_MM),
                 fontsize=9)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(destino_png, dpi=110)
    plt.close(fig)
    return destino_png


# ---------------------------------------------------------------------------
# 3. metricas compensadas
# ---------------------------------------------------------------------------

def objetos_do_csv(caminho_csv):
    """Le o <nome>_parados.csv de volta como lista de objetos (para os mapas de
    calor, que rodam separados do resumo)."""
    objs = []
    for v in _ler_csv_parados(caminho_csv):
        try:
            objs.append({"placa": str(v["placa"]).strip(), "tipo": str(v["tipo"]).strip(),
                         "x_px": float(str(v["x_px"]).replace(",", ".")),
                         "y_px": float(str(v["y_px"]).replace(",", ".")),
                         "parou_min": float(str(v.get("parou_min", "0")).replace(",", ".") or 0),
                         "morto": str(v.get("morto", "N")).strip().upper()})
        except (KeyError, ValueError):
            continue
    return objs


def linhas_de_mortos(df, objs, mmpx):
    """Mascara das deteccoes que pertencem a objetos com morto = S (dentro de
    RAIO_MM do ponto e a partir do minuto em que ele parou) e a contagem de
    mortos por placa."""
    raio_px = RAIO_MM / float(mmpx or 1.0)
    tirar = pd.Series(False, index=df.index)
    mortos_por_placa = {}
    tem_t = "tempo_s" in df.columns
    for o in objs:
        if o.get("morto") != "S":
            continue
        mortos_por_placa[o["placa"]] = mortos_por_placa.get(o["placa"], 0) + 1
        if o.get("tipo") == "fixo_aceito":
            continue                      # ja fora das deteccoes (status fixo)
        sel = ((df["arena"] == o["placa"]) &
               ((df["x_px"] - o["x_px"]) ** 2 + (df["y_px"] - o["y_px"]) ** 2 <= raio_px ** 2))
        if tem_t and o.get("parou_min") is not None:
            sel &= (df["tempo_s"] >= float(o["parou_min"]) * 60.0 - 1e-6)
        tirar |= sel
    return tirar, mortos_por_placa


def sem_mortos(df, caminho_csv, mmpx):
    """df sem as deteccoes dos objetos com morto = S do <nome>_parados.csv."""
    objs = objetos_do_csv(caminho_csv)
    if not objs:
        return df, {}
    tirar, mortos = linhas_de_mortos(df, objs, mmpx)
    return df[~tirar], mortos


def metricas_vivos(df, cfg, fps, objs):
    """Metricas por placa sem as deteccoes dos objetos com morto = S, divididas
    pelos vivos. Devolve {placa: {coluna_vivos: valor, ...}}."""
    cfg = M.aplicar_escala(dict(cfg))
    mmpx = float(cfg.get("mm_por_pixel") or 1.0)
    tirar, mortos_por_placa = linhas_de_mortos(df, objs, mmpx)
    df2 = df[~tirar]
    cfg2 = dict(cfg)
    novas = []
    for a in cfg.get("arenas") or []:
        a2 = dict(a)
        n = float(a.get("n_esperado") or 0)
        a2["n_esperado"] = max(0, int(round(n - mortos_por_placa.get(a.get("nome"), 0))))
        novas.append(a2)
    cfg2["arenas"] = novas
    linhas = ({m["arena"]: m for m in M.metricas_placa(None, cfg2, fps, df=df2)}
              if len(df2) else {})
    saida = {}
    for a in cfg.get("arenas") or []:
        pl = a.get("nome")
        n = float(a.get("n_esperado") or 0)
        n_mortos = mortos_por_placa.get(pl, 0)
        vivos = max(0, int(round(n - n_mortos)))
        d = {"insetos_mortos_confirmados": n_mortos, "insetos_vivos_estimados": vivos}
        m = linhas.get(pl, {})
        for c in METRICAS_VIVOS:
            d[c + "_vivos"] = (m.get(c, np.nan) if vivos > 0 else np.nan)
        saida[pl] = d
    return saida


# ---------------------------------------------------------------------------
# 4. tudo junto, para uma filmagem
# ---------------------------------------------------------------------------

def processar(pasta, nome, cfg, fps, df=None, video=None, log=print, rotulo_trecho=""):
    """Roda os passos para a filmagem <nome> lida em <pasta>.
    Devolve (objetos, {placa: contagens e metricas _vivos})."""
    c = os.path.join(pasta, nome + "_trajetorias.csv")
    if df is None:
        df = pd.read_csv(c)
    if df.empty or "status" not in df.columns:
        return [], {}
    cfg_e = M.aplicar_escala(dict(cfg))
    mmpx = float(cfg_e.get("mm_por_pixel") or 1.0)
    objs = objetos_da_filmagem(df, cfg, fps, nome)
    csv_p = os.path.join(pasta, nome + "_parados.csv")
    chave = lambda v: (str(v.get("placa")), str(v.get("tipo")), str(v.get("x_px")),
                       str(v.get("y_px")))
    antes = set(chave(v) for v in _ler_csv_parados(csv_p))
    objs, n_edit = mesclar_com_editado(objs, csv_p, mmpx)
    escrever_csv_parados(objs, csv_p)
    depois = set(chave(v) for v in _ler_csv_parados(csv_p))
    png = os.path.join(pasta, nome + "_parados.png")
    if video is None:
        video = (cfg.get("auditoria") or {}).get("filmagem")
    if video and os.path.exists(video) and objs:
        # refaz a ficha se nao existe, se a leitura e mais nova, ou se a lista
        # de objetos mudou (regra nova)
        precisa = ((not os.path.exists(png)) or os.path.getmtime(png) < os.path.getmtime(c)
                   or antes != depois)
        if precisa:
            try:
                ficha(objs, df, cfg, video, png, nome, rotulo_trecho)
            except Exception as e:      # a ficha e conferencia, nao dado
                log("  !! ficha de %s nao saiu: %s" % (nome, e))
    elif objs and log:
        log("  (sem o video de %s aqui: ficha PNG nao gerada, CSV sim)" % nome)
    por_placa = metricas_vivos(df, cfg, fps, objs)
    for pl, d in por_placa.items():
        meus = [o for o in objs if o["placa"] == pl]
        d["insetos_parados_ate_o_fim"] = sum(1 for o in meus
                                             if o["tipo"] in TIPOS_PARADO_ATE_O_FIM)
        d["parados_fora_do_disco"] = sum(1 for o in meus if o["tipo"] == "morto_ou_derrubado")
        d["parados_no_disco"] = sum(1 for o in meus if o["tipo"] == "parado_no_disco")
        d["fixos_aceitos_pelo_classificador"] = sum(1 for o in meus
                                                    if o["tipo"] == "fixo_aceito")
    if log:
        dur = ((float(df["tempo_s"].max()) - float(df["tempo_s"].min())) / 60.0
               if "tempo_s" in df.columns else 0.0)
        if dur and dur < DUR_MORTO_MIN:
            log("  (%s: trecho de %.0f min, curto demais para dizer morto: sao "
                "precisas %.0f min de parada)" % (nome, dur, DUR_MORTO_MIN))
        log("  %-36s parou e nao andou mais: %d fora do disco, %d no disco; "
            "fixos aceitos: %d; morto=S: %d%s"
            % (nome,
               sum(1 for o in objs if o["tipo"] == "morto_ou_derrubado"),
               sum(1 for o in objs if o["tipo"] == "parado_no_disco"),
               sum(1 for o in objs if o["tipo"] == "fixo_aceito"),
               sum(1 for o in objs if o["morto"] == "S"),
               (" (%d editado(s) a mao no CSV)" % n_edit) if n_edit else ""))
    return objs, por_placa


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    pasta = sys.argv[1].rstrip("\\/")
    nome = os.path.basename(pasta)
    if len(sys.argv) > 2:
        cfg_cam = sys.argv[2]
    else:
        # config da rodada a que a pasta pertence (projeto da _rodada.json da
        # pasta de cima), e nao de uma pasta fixa
        import projeto
        _, cfg_dir, _ = projeto.da_rodada(os.path.dirname(pasta))
        cfg_cam = os.path.join(cfg_dir, nome + "_config.yaml")
    cfg = M.carregar_config(cfg_cam)
    fps = float((cfg.get("auditoria") or {}).get("fps") or 30.0)
    objs, por_placa = processar(pasta, nome, cfg, fps)
    for pl, d in sorted(por_placa.items()):
        print(pl, {k: v for k, v in d.items() if not isinstance(v, float) or v == v})
    return 0


if __name__ == "__main__":
    sys.exit(main())
