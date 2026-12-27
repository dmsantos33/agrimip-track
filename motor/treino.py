# -*- coding: utf-8 -*-
"""
treino.py  -  treinar o modelo de deteccao do AGRIMIP Track para um projeto.

    python treino.py quadros  <projeto> [--conjunto NOME] [--instantes 3] [--semente 1]
    python treino.py marcar   <projeto> [--conjunto NOME]
    python treino.py extrair  <projeto> [--conjunto NOME] [--marcacao arquivo.csv]
    python treino.py treinar  <projeto> [--conjunto NOME] [--partir-de modelo.npz]
    python treino.py congelar <projeto> <nome-da-versao> [--conjunto NOME] [--corte 0.4]
                              [--rascunho] [--com-marcacao] [--autor "..."]

<projeto> e a pasta (ou o arquivo) do projeto.json. Tudo fica em
<projeto>/treino/<conjunto>/, e a versao pronta em <projeto>/versoes/<nome>/.

O caminho, em cinco passos:

  quadros   sorteia arenas e instantes de todas as filmagens em uso e exporta
            recortes em pares de quadros a 1 s. Cada par ganha um codigo
            sorteado; o nome da filmagem e o grupo ficam so em quadros.csv.
  marcar    monta a pagina de marcacao (recortes/marcar.html). A pagina mostra
            so o codigo: a marcacao e cega. Ela salva a cada clique e baixa
            marcacao.csv.
  extrair   roda a deteccao DO PROPRIO MOTOR nos quadros marcados, com um
            classificador que aceita tudo, e rotula cada candidato pela
            distancia ao inseto marcado: ate 2 mm inseto, de 2 a 4 mm duvida
            (fora do treino), acima de 4 mm ruido.
  treinar   valida em dobras por SESSAO (filmagens gravadas juntas nunca se
            separam) e treina o modelo final. Exporta para o formato que o
            motor le e confere que o export reproduz o scikit-learn.
  congelar  grava a pasta da versao com o modelo, o config de partida e a
            ficha. So congela como validada se os criterios minimos passarem.

Treinar pede scikit-learn, pandas e scipy. Ler videos com o modelo pronto
continua pedindo so o que o motor ja pede.

As distancias de rotulo (2 e 4 mm), a faixa da borda da zona (1,5 mm) e o
recorte do classificador sao os usados com Diaphorina citri (inseto de cerca de
3 mm). Para inseto de outro tamanho, veja as opcoes --tol-mm, --duvida-mm e
--borda-mm e o campo classificador_recorte_mm do config.
"""
import argparse
import csv
import datetime
import glob
import hashlib
import io
import json
import math
import os
import shutil
import sys
import time

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import agrimip_motor as M                                       # noqa: E402
import projeto as P                                             # noqa: E402

VERSAO = "1.0.0"
N_AQUECE = 10                  # quadros antes do marcado, para aquecer o limiar
HIPER = dict(max_iter=300, learning_rate=0.06, max_depth=4, max_leaf_nodes=8,
             min_samples_leaf=8, l2_regularization=1.0)
CORTES = [0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80]
MAX_NEG_POR_POS = 8            # negativos por positivo, por filmagem
SEMENTE_TREINO = 7
PRECISAO_MINIMA = 0.80
DIF_GRUPOS_MAXIMA = 0.10
FILMAGENS_MINIMAS = 4
ZONAS = ("disco", "borda", "chao")


def log(m):
    print(m, flush=True)


def agora():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as fh:
        for bloco in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def ler_csv(caminho):
    with io.open(caminho, encoding="utf-8-sig", newline="") as fh:
        amostra = fh.read(2048)
        fh.seek(0)
        sep = ";" if amostra.count(";") >= amostra.count(",") else ","
        return list(csv.DictReader(fh, delimiter=sep))


def num(s):
    try:
        return float(str(s).replace(",", "."))
    except (TypeError, ValueError):
        return float("nan")


def pasta_conjunto(proj, conjunto):
    return os.path.join(os.path.dirname(proj["arquivo"]), "treino", conjunto)


def filmagens_em_uso(proj):
    linhas = [r for r in P.ler_mapa(proj["mapa"], proj) if r.get("usar")]
    if not linhas:
        sys.exit("Nenhuma filmagem em uso na tabela %s" % proj["mapa"])
    return linhas


def config_da_filmagem(proj, nome):
    cam = os.path.join(proj["configs"], nome + "_config.yaml")
    if not os.path.exists(cam):
        sys.exit("Falta o config de %s (%s). Marque as arenas antes." % (nome, cam))
    cfg = M.aplicar_escala(M.carregar_config(cam))
    if not cfg.get("mm_por_pixel"):
        sys.exit("O config de %s esta sem escala (mm_por_pixel)." % nome)
    return cfg


def passo_de_analise(cfg, fps):
    """De quantos em quantos quadros o motor le, com este config."""
    if cfg.get("fps_analise"):
        return max(1, int(round(fps / float(cfg["fps_analise"]))))
    if cfg.get("intervalo_s"):
        return max(1, int(round(float(cfg["intervalo_s"]) * fps)))
    return max(1, int(cfg.get("passo") or 1))


def zona_de(bx, by, geo, mm_px, borda_mm):
    """disco, borda (faixa de +- borda_mm em volta do contorno da zona) ou chao."""
    dx, dy, rd = geo.get("dx"), geo.get("dy"), geo.get("dr")
    if rd and dx is not None and dy is not None:
        dist = (math.hypot(bx - float(dx), by - float(dy)) - float(rd)) * mm_px
        return "disco" if dist < -borda_mm else ("borda" if dist <= borda_mm else "chao")
    return "chao"


def parear(A, B, teto):
    from scipy.optimize import linear_sum_assignment
    if len(A) == 0 or len(B) == 0:
        return []
    D = np.hypot(A[:, None, 0] - B[None, :, 0], A[:, None, 1] - B[None, :, 1])
    li, co = linear_sum_assignment(D)
    return [(i, j, D[i, j]) for i, j in zip(li, co) if D[i, j] <= teto]


# ---------------------------------------------------------------- quadros
def cmd_quadros(a):
    import cv2
    proj = P.carregar(a.projeto)
    pasta = pasta_conjunto(proj, a.conjunto)
    rec_dir = os.path.join(pasta, "recortes")
    if os.path.exists(os.path.join(pasta, "quadros.csv")) and not a.refazer:
        sys.exit("Ja existe um sorteio em %s. Use --refazer para sortear de novo "
                 "(a marcacao feita deixa de valer)." % pasta)
    os.makedirs(rec_dir, exist_ok=True)
    rng = np.random.default_rng(a.semente)
    itens = []
    for r in filmagens_em_uso(proj):
        nome, video = r["nome"], r["caminho"]
        if not os.path.exists(video):
            sys.exit("Video nao encontrado: %s" % video)
        cfg = config_da_filmagem(proj, nome)
        info = M.ler_info(video)
        passo = passo_de_analise(cfg, info.fps)
        salto = max(passo, int(round(round(info.fps / passo) * passo)))   # ~1 s, na grade
        de = float(proj.get("trecho_de_min") or 0.0) * 60.0 * info.fps
        ate = float(proj["trecho_ate_min"]) * 60.0 * info.fps if proj.get("trecho_ate_min") \
            else info.n_quadros
        q_min = int(math.ceil((de + N_AQUECE * passo) / passo) * passo)
        q_max = int(min(ate, info.n_quadros) - salto - 1)
        if q_max <= q_min:
            sys.exit("%s: trecho curto demais para sortear quadros." % nome)
        grade = np.arange(q_min, q_max, passo)
        esc = float(cfg.get("escala") or 1.0)
        forma = (int(info.altura * esc), int(info.largura * esc))
        arenas = M.arenas_efetivas(cfg, forma)
        # instantes espalhados: um sorteio dentro de cada fatia do trecho
        fatias = np.array_split(grade, a.instantes)
        qs = [int(rng.choice(f)) for f in fatias if len(f)]
        for k, qA in enumerate(qs, 1):
            for ar in arenas:
                x, y, w, hh = M._bbox(ar)
                x, y = max(0, x), max(0, y)
                itens.append({"nome": nome, "grupo": r.get("grupo", ""),
                              "sessao": r.get("sessao", ""), "arena": ar["nome"],
                              "instante": k, "qA": qA, "qB": qA + salto, "passo": passo,
                              "x0": x, "y0": y, "w": min(w, forma[1] - x),
                              "h": min(hh, forma[0] - y), "video": video})
    ordem = rng.permutation(len(itens))
    for cod, i in enumerate(ordem, 1):
        itens[int(i)]["codigo"] = "J%04d" % cod
    # recortes: um video por vez, lendo so os quadros sorteados
    por_video = {}
    for it in itens:
        por_video.setdefault(it["video"], []).append(it)
    for video, lista in por_video.items():
        cap = cv2.VideoCapture(video)
        quer = {}
        for it in lista:
            quer.setdefault(it["qA"], []).append((it, "A"))
            quer.setdefault(it["qB"], []).append((it, "B"))
        for q in sorted(quer):
            cap.set(cv2.CAP_PROP_POS_FRAMES, q)
            ok, img = cap.read()
            if not ok:
                sys.exit("%s: nao consegui ler o quadro %d" % (video, q))
            for it, lado in quer[q]:
                rec = img[it["y0"]:it["y0"] + it["h"], it["x0"]:it["x0"] + it["w"]]
                rec = cv2.resize(rec, None, fx=a.ampliar, fy=a.ampliar,
                                 interpolation=cv2.INTER_CUBIC)
                cv2.imwrite(os.path.join(rec_dir, "%s_%s.jpg" % (it["codigo"], lado)), rec,
                            [cv2.IMWRITE_JPEG_QUALITY, 92])
        cap.release()
    itens.sort(key=lambda it: it["codigo"])
    campos = ["codigo", "nome", "grupo", "sessao", "arena", "instante", "qA", "qB", "passo",
              "x0", "y0", "w", "h", "ampliar"]
    with io.open(os.path.join(pasta, "quadros.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(campos)
        for it in itens:
            it["ampliar"] = a.ampliar
            w.writerow([it[c] for c in campos])
    log("%d pares de quadros sorteados em %d filmagens. Chave em %s" % (
        len(itens), len(por_video), os.path.join(pasta, "quadros.csv")))
    return 0


# ---------------------------------------------------------------- marcar
PAGINA = u"""<!doctype html>
<html lang="pt"><head><meta charset="utf-8"><title>AGRIMIP Track: marcar / mark</title>
<style>
body{font-family:sans-serif;margin:10px;background:#f3f3f3}
#topo{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:8px}
button{padding:6px 12px;font-size:14px} .par{display:flex;gap:12px;flex-wrap:wrap}
canvas{background:#000;cursor:crosshair;border:2px solid #888} .feito{border-color:#2a2}
#ajuda{color:#444;font-size:13px;max-width:1100px}
</style></head><body>
<div id="topo"><button id="ant">&larr;</button><b id="cod"></b><span id="pos"></span>
<button id="prox">&rarr;</button><button id="pronto">Par conferido / Pair done (Enter)</button>
<button id="pend">Ir ao proximo pendente / Next pending</button>
<button id="baixar">Baixar marcacao.csv / Download</button><span id="conta"></span></div>
<div id="ajuda">Clique em cada inseto visivel, nos dois quadros (A e B, 1 s depois). Clique num ponto
para apagar. Sem inseto visivel: so marque o par como conferido. Tudo fica salvo no navegador a cada
clique. / Click every visible insect in both frames. Click a point to delete it. No insect visible:
just mark the pair as done. Everything is saved in the browser at each click.</div>
<div class="par"><div>A<br><canvas id="cA"></canvas></div><div>B<br><canvas id="cB"></canvas></div></div>
<script src="indice.js"></script>
<script>
const CHAVE='agrimip_marcacao_'+CONJUNTO; let m={};
try{m=JSON.parse(localStorage.getItem(CHAVE)||'{}')}catch(e){m={}}
let i=0; const imgs={A:new Image(),B:new Image()};
function reg(c){if(!m[c])m[c]={A:[],B:[],feito:0};return m[c]}
function salvar(){try{localStorage.setItem(CHAVE,JSON.stringify(m))}catch(e){alert(e)}}
function desenha(l){const cv=document.getElementById('c'+l),g=cv.getContext('2d'),im=imgs[l];
 cv.width=im.width;cv.height=im.height;g.drawImage(im,0,0);const r=reg(PARES[i]);
 cv.className=r.feito?'feito':'';g.strokeStyle='#ff0';g.lineWidth=2;
 r[l].forEach(p=>{g.beginPath();g.arc(p[0],p[1],9,0,7);g.stroke()})}
function mostra(){const c=PARES[i];document.getElementById('cod').textContent=c;
 document.getElementById('pos').textContent=(i+1)+' / '+PARES.length;
 const f=PARES.filter(x=>m[x]&&m[x].feito).length;
 document.getElementById('conta').textContent=f+' conferidos / done';
 ['A','B'].forEach(l=>{imgs[l].onload=()=>desenha(l);imgs[l].src=c+'_'+l+'.jpg'})}
['A','B'].forEach(l=>document.getElementById('c'+l).addEventListener('click',e=>{
 const r=reg(PARES[i]),b=e.target.getBoundingClientRect(),x=e.clientX-b.left,y=e.clientY-b.top;
 const k=r[l].findIndex(p=>Math.hypot(p[0]-x,p[1]-y)<10);
 if(k>=0)r[l].splice(k,1);else r[l].push([Math.round(x*10)/10,Math.round(y*10)/10]);
 salvar();desenha(l)}));
function vai(d){i=Math.max(0,Math.min(PARES.length-1,i+d));mostra()}
function pronto(){reg(PARES[i]).feito=1;salvar();if(i<PARES.length-1)vai(1);else mostra()}
document.getElementById('ant').onclick=()=>vai(-1);document.getElementById('prox').onclick=()=>vai(1);
document.getElementById('pronto').onclick=pronto;
document.getElementById('pend').onclick=()=>{const k=PARES.findIndex(x=>!(m[x]&&m[x].feito));
 if(k>=0){i=k;mostra()}};
document.addEventListener('keydown',e=>{if(e.key==='Enter')pronto();
 if(e.key==='ArrowRight')vai(1);if(e.key==='ArrowLeft')vai(-1)});
document.getElementById('baixar').onclick=()=>{const L=['codigo;lado;x;y;feito'];
 PARES.forEach(c=>{const r=m[c];if(!r)return;['A','B'].forEach(l=>{
  if(!r[l].length)L.push([c,l,'','',r.feito].join(';'));
  r[l].forEach(p=>L.push([c,l,p[0],p[1],r.feito].join(';')))})});
 const b=new Blob(['\\ufeff'+L.join('\\r\\n')+'\\r\\n'],{type:'text/csv;charset=utf-8'});
 const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='marcacao.csv';a.click()};
mostra();
</script></body></html>
"""


def cmd_marcar(a):
    proj = P.carregar(a.projeto)
    pasta = pasta_conjunto(proj, a.conjunto)
    cam = os.path.join(pasta, "quadros.csv")
    if not os.path.exists(cam):
        sys.exit("Rode 'quadros' antes: nao achei %s" % cam)
    cods = [r["codigo"] for r in ler_csv(cam)]
    rec_dir = os.path.join(pasta, "recortes")
    with io.open(os.path.join(rec_dir, "indice.js"), "w", encoding="utf-8") as fh:
        fh.write("const CONJUNTO=%s;\nconst PARES=%s;\n" % (
            json.dumps(proj["nome"] + "_" + a.conjunto), json.dumps(cods)))
    pagina = os.path.join(rec_dir, "marcar.html")
    with io.open(pagina, "w", encoding="utf-8") as fh:
        fh.write(PAGINA)
    log("Pagina de marcacao: %s" % pagina)
    log("Abra no navegador, marque os %d pares, baixe marcacao.csv e salve em %s" % (
        len(cods), pasta))
    return 0


def ler_marcacao(pasta, caminho=None):
    """{codigo: {"A": [(x, y)], "B": [...]}} em pixel do VIDEO, so pares conferidos."""
    chave = {r["codigo"]: r for r in ler_csv(os.path.join(pasta, "quadros.csv"))}
    cam = caminho or os.path.join(pasta, "marcacao.csv")
    if not os.path.exists(cam):
        sys.exit("Nao achei a marcacao: %s" % cam)
    marc = {}
    for r in ler_csv(cam):
        cod = r["codigo"]
        if cod not in chave:
            sys.exit("A marcacao tem o codigo %s, que nao esta em quadros.csv. "
                     "A marcacao e de outro sorteio." % cod)
        if str(r.get("feito") or "0").strip() not in ("1", "1.0"):
            continue
        k = chave[cod]
        d = marc.setdefault(cod, {"A": [], "B": []})
        x, y = num(r.get("x")), num(r.get("y"))
        if x == x and y == y:
            amp = float(k.get("ampliar") or 1.0)
            d[r["lado"]].append((x / amp + float(k["x0"]), y / amp + float(k["y0"])))
    return chave, marc


# ---------------------------------------------------------------- extrair
class AceitaTudo:
    corte = 0.0

    def pontuar(self, medidas, recortes):
        return np.ones(len(medidas), np.float64)


def extrair_filmagem(proj, nome, itens, marc, destino, a):
    import cv2
    cfg = config_da_filmagem(proj, nome)
    video = itens[0]["video"]
    info = M.ler_info(video)
    passo = int(itens[0]["passo"])
    cfg["quadro_inicial"] = max(0, min(int(i["qA"]) for i in itens) - N_AQUECE * passo)
    cfg["quadro_final"] = max(int(i["qB"]) for i in itens)
    esc = float(cfg.get("escala") or 1.0)
    forma = (int(info.altura * esc), int(info.largura * esc))
    arenas = M.arenas_efetivas(cfg, forma)
    estatico = M.fundo_estatico(video, cfg, int(cfg.get("estatico_n_amostras") or 120),
                                verbose=False)
    estatico_ini = M.cena_inicial(video, cfg, info, log=lambda m: None)
    mm_px = float(cfg["mm_por_pixel"])
    rec_mm = float(cfg.get("classificador_recorte_mm") or 9.0)
    ctxs = {}
    for ar in arenas:
        x, y, w, hh = M._bbox(ar)
        x, y = max(0, x), max(0, y)
        w, hh = min(w, forma[1] - x), min(hh, forma[0] - y)
        cfg_a = dict(cfg)
        cfg_a["n_esperado"] = ar.get("n_esperado", cfg.get("n_esperado"))
        cfg_a["limitar_ao_n"] = False          # candidato bruto, nao so os N melhores
        ctxs[ar["nome"]] = {
            "caixa": (x, y, w, hh), "cfg": cfg_a,
            "mascara": M._mascara_arena(ar, (hh, w), (x, y), cfg),
            "disco": M._mascara_disco_regiao(ar, (hh, w), (x, y), cfg),
            "geo": M._geometria_no_recorte(ar, (x, y)),
            "estatico": estatico[y:y + hh, x:x + w],
            "estatico_ini": (estatico_ini[y:y + hh, x:x + w]
                             if estatico_ini is not None else None)}
    instantes = {}
    for it in itens:
        if it["codigo"] in marc:
            instantes.setdefault((int(it["qA"]), int(it["qB"])), []).append(it)
    if not instantes:
        return None
    col = AceitaTudo()
    MED, REC = [], []
    meta = {k: [] for k in ("arena", "instante", "lado", "quadro", "x", "y", "area_px", "fixo",
                            "imovel", "evidencia", "zona", "rotulo", "dist_mm", "zona_alvo")}
    visiveis, perdidos = [], []
    tol_px, duv_px = a.tol_mm / mm_px, a.duvida_mm / mm_px
    cap = cv2.VideoCapture(video)
    for (qA, qB), lista in sorted(instantes.items()):
        alvos = [q for q in [qA - k * passo for k in range(N_AQUECE, 0, -1)] + [qA, qB] if q >= 0]
        cap.set(cv2.CAP_PROP_POS_FRAMES, alvos[0])
        q, quer, fim = alvos[0], set(alvos), max(alvos)
        while q <= fim:
            ok, imagem = cap.read()
            if not ok:
                break
            if q in quer:
                cinza = cv2.cvtColor(imagem, cv2.COLOR_BGR2GRAY)
                lado = "A" if q == qA else "B"
                for it in lista:
                    ctx = ctxs.get(it["arena"])
                    if ctx is None:
                        continue
                    x, y, w, hh = ctx["caixa"]
                    rec = cinza[y:y + hh, x:x + w]
                    achados = M.detectar_detalhado(
                        rec, ctx["mascara"], ctx["cfg"], None, ctx["estatico"], ctx["disco"],
                        bgr=imagem[y:y + hh, x:x + w], geo=ctx["geo"], mm_px=mm_px, clf=col,
                        estatico_ini=ctx["estatico_ini"])
                    if q not in (qA, qB):
                        continue
                    inst = int(it["instante"])
                    cand = [b for b in achados if b.get("_medidas") is not None]
                    C = np.array([[b["x"] + x, b["y"] + y] for b in cand], float).reshape(-1, 2)
                    V = np.array(marc[it["codigo"]][lado], float).reshape(-1, 2)
                    zonas_v = [zona_de(v[0] - x, v[1] - y, ctx["geo"], mm_px, a.borda_mm)
                               for v in V]
                    for z in zonas_v:
                        visiveis.append((it["arena"], inst, lado, z))
                    pares = parear(V, C, tol_px)
                    cas_c = {j: (i, d) for i, j, d in pares}
                    achou = {i for i, _j, _d in pares}
                    for i in range(len(V)):
                        if i not in achou:
                            perdidos.append((it["arena"], inst, lado, zonas_v[i]))
                    for j, b in enumerate(cand):
                        if j in cas_c:
                            rot, dist = 1, cas_c[j][1] * mm_px
                            zona_alvo = zonas_v[cas_c[j][0]]
                        else:
                            dmin = float(np.min(np.hypot(V[:, 0] - C[j, 0], V[:, 1] - C[j, 1]))) \
                                if len(V) else 1e9
                            rot, dist, zona_alvo = (0 if dmin > duv_px else -1), dmin * mm_px, ""
                        MED.append(np.asarray(b["_medidas"], np.float32))
                        REC.append(M.recorte_fisico(rec, b["x"], b["y"], mm_px, rec_mm))
                        for k, v in (("arena", it["arena"]), ("instante", inst), ("lado", lado),
                                     ("quadro", int(q)), ("x", float(C[j, 0])), ("y", float(C[j, 1])),
                                     ("area_px", float(b.get("area") or 0.0)),
                                     ("fixo", bool(b.get("fixo"))), ("imovel", bool(b.get("imovel"))),
                                     ("evidencia", float(b.get("evidencia") or 0.0)),
                                     ("zona", zona_de(b["x"], b["y"], ctx["geo"], mm_px, a.borda_mm)),
                                     ("rotulo", int(rot)), ("dist_mm", float(dist)),
                                     ("zona_alvo", zona_alvo)):
                            meta[k].append(v)
            q += 1
    cap.release()
    if not MED:
        return None
    r0 = itens[0]
    info_m = {"filmagem": nome, "grupo": r0["grupo"], "sessao": r0["sessao"],
              "mm_por_pixel": mm_px, "n_esperado": int(cfg.get("n_esperado") or 0),
              "tol_mm": a.tol_mm, "duvida_mm": a.duvida_mm, "borda_mm": a.borda_mm,
              "recorte_mm": rec_mm, "n_insetos_sem_candidato": len(perdidos),
              "treino": VERSAO, "motor": getattr(M, "VERSAO", ""), "gerado_em": agora()}
    np.savez_compressed(destino, medidas=np.asarray(MED, np.float32),
                        recortes=np.asarray(REC, np.uint8), meta=np.array([json.dumps(info_m)]),
                        visiveis=np.array([json.dumps(visiveis)]),
                        perdidos=np.array([json.dumps(perdidos)]),
                        **{k: np.asarray(v) for k, v in meta.items()})
    rot = np.asarray(meta["rotulo"])
    return "%d candidatos (%d inseto, %d ruido, %d duvida), %d marcados sem candidato" % (
        len(rot), int((rot == 1).sum()), int((rot == 0).sum()), int((rot == -1).sum()),
        len(perdidos))


def cmd_extrair(a):
    proj = P.carregar(a.projeto)
    pasta = pasta_conjunto(proj, a.conjunto)
    chave, marc = ler_marcacao(pasta, a.marcacao)
    videos = {r["nome"]: r["caminho"] for r in filmagens_em_uso(proj)}
    por_nome = {}
    for it in chave.values():
        if it["nome"] not in videos:
            continue
        it = dict(it, video=videos[it["nome"]])
        por_nome.setdefault(it["nome"], []).append(it)
    destino = os.path.join(pasta, "candidatos")
    os.makedirs(destino, exist_ok=True)
    log("%d pares conferidos de %d sorteados" % (len(marc), len(chave)))
    for nome, itens in sorted(por_nome.items()):
        t0 = time.time()
        r = extrair_filmagem(proj, nome, itens, marc,
                             os.path.join(destino, nome + "_candidatos.npz"), a)
        log("  %s: %s (%.0f s)" % (nome, r or "sem par conferido, fica fora", time.time() - t0))
    return 0


# ---------------------------------------------------------------- treinar
def exportar_npz(modelo, caminho, n_feat):
    """HistGradientBoostingClassifier -> arrays que o motor le sem scikit-learn."""
    arvores = [p[0] for p in modelo._predictors]
    K, N = len(arvores), max(len(t.nodes) for t in arvores)
    feat = np.zeros((K, N), np.int64)
    lim = np.zeros((K, N), np.float64)
    esq = np.zeros((K, N), np.int64)
    dir_ = np.zeros((K, N), np.int64)
    folha = np.ones((K, N), bool)
    fe = np.zeros((K, N), bool)
    val = np.zeros((K, N), np.float64)
    for k, t in enumerate(arvores):
        nd = t.nodes
        n = len(nd)
        feat[k, :n] = nd["feature_idx"]
        lim[k, :n] = nd["num_threshold"]
        esq[k, :n] = nd["left"]
        dir_[k, :n] = nd["right"]
        folha[k, :n] = nd["is_leaf"]
        fe[k, :n] = nd["missing_go_to_left"]
        val[k, :n] = nd["value"]
        if int(nd["is_categorical"].sum()):
            raise RuntimeError("arvore com no categorico: o motor nao le isso")
    base = np.asarray(modelo._baseline_prediction, np.float64).ravel()[:1]
    if int(feat.max()) >= n_feat:
        raise RuntimeError("indice de caracteristica fora das %d" % n_feat)
    np.savez(caminho, feat=feat, limiar=lim, esq=esq, dir=dir_, folha=folha, falta_esq=fe,
             valor=val, baseline=base)


def conferir_export(modelo, caminho, X):
    c = M.ClassificadorBlob(caminho, 0.5)
    return float(np.max(np.abs(modelo.predict_proba(X)[:, 1]
                               - c.pontuar_medidas(X.astype(np.float32)))))


def carregar_candidatos(pasta):
    import pandas as pd
    arqs = sorted(glob.glob(os.path.join(pasta, "candidatos", "*_candidatos.npz")))
    if not arqs:
        sys.exit("Nenhum arquivo de candidatos em %s. Rode 'extrair' antes." % pasta)
    partes, X_med, X_rec, vis, infos = [], [], [], [], []
    colunas = ("arena", "instante", "lado", "quadro", "fixo", "evidencia", "zona", "rotulo",
               "zona_alvo")
    for arq in arqs:
        Z = np.load(arq, allow_pickle=False)
        info = json.loads(str(Z["meta"][0]))
        df = pd.DataFrame({k: Z[k] for k in colunas})
        for k in ("filmagem", "grupo", "sessao"):
            df[k] = str(info.get(k, ""))
        partes.append(df)
        X_med.append(Z["medidas"])
        X_rec.append(Z["recortes"])
        infos.append(info)
        for arena, inst, lado, zona in json.loads(str(Z["visiveis"][0])):
            vis.append((info["filmagem"], str(info.get("grupo", "")), str(info.get("sessao", "")),
                        zona))
    D = pd.concat(partes, ignore_index=True)
    X = np.hstack([np.vstack(X_med).astype(np.float32),
                   M.medidas_do_recorte(np.vstack(X_rec)).astype(np.float32)]).astype(np.float32)
    V = pd.DataFrame(vis, columns=["filmagem", "grupo", "sessao", "zona"])
    return D, X, V, infos


def dobras(D):
    """Dobra por sessao; sem sessao declarada, por filmagem. No maximo 4."""
    chave = D.sessao.where(D.sessao.astype(str).str.strip() != "", D.filmagem)
    unid = sorted(chave.unique())
    n = min(4, len(unid))
    if n < 2:
        sys.exit("Sao precisas ao menos duas sessoes (ou filmagens) para validar.")
    de = {u: i % n for i, u in enumerate(unid)}
    return chave.map(de).to_numpy(), n, {u: de[u] for u in unid}


def avaliar(D, V, prob, corte, n_esp):
    """Aceitacao como a do motor, sem rastreador: por arena e quadro, candidato nao
    fixo com probabilidade >= corte, os n_esp melhores. Uma linha por filmagem."""
    import pandas as pd
    linhas = []
    D = D.assign(_p=prob)
    for f, g in D.groupby("filmagem"):
        ac = g[(~g.fixo.astype(bool)) & (g._p >= corte)]
        ac = ac.sort_values(["_p", "evidencia"], ascending=False) \
               .groupby(["arena", "instante", "lado"], sort=False).head(n_esp)
        v = V[V.filmagem == f]
        l = {"filmagem": f, "grupo": g.grupo.iloc[0], "sessao": g.sessao.iloc[0], "corte": corte,
             "n_visiveis": len(v), "n_aceitas": len(ac), "acertos": int((ac.rotulo == 1).sum())}
        for z in ZONAS:
            l["n_vis_" + z] = int((v.zona == z).sum())
            l["acertos_" + z] = int(((ac.rotulo == 1) & (ac.zona_alvo == z)).sum())
            l["n_aceitas_" + z] = int((ac.zona == z).sum())
            l["certas_" + z] = int(((ac.zona == z) & (ac.rotulo == 1)).sum())
        linhas.append(l)
    return pd.DataFrame(linhas)


def resumo(t):
    r = {"filmagens": len(t), "n_visiveis": int(t.n_visiveis.sum()),
         "recall": t.acertos.sum() / max(1, t.n_visiveis.sum()),
         "precisao": t.acertos.sum() / max(1, t.n_aceitas.sum()),
         "pior_precisao": float((t.acertos / t.n_aceitas.clip(lower=1)).min())}
    for z in ZONAS:
        r["n_vis_" + z] = int(t["n_vis_" + z].sum())
        r["recall_" + z] = t["acertos_" + z].sum() / max(1, t["n_vis_" + z].sum())
        r["precisao_" + z] = t["certas_" + z].sum() / max(1, t["n_aceitas_" + z].sum())
    # diferenca entre grupos: so nas sessoes em que ha mais de um grupo filmado junto.
    # Comparar um grupo com outro de sessoes diferentes mistura o efeito do dia de
    # filmagem com o do grupo.
    n_grupos = t.groupby("sessao").grupo.nunique()
    pareadas = t[t.sessao.isin(n_grupos.index[n_grupos > 1])]
    base = pareadas if len(pareadas) else t
    g = base.groupby("grupo").agg(a=("acertos", "sum"), v=("n_visiveis", "sum"))
    rec = (g.a / g.v.clip(lower=1))
    r["recall_por_grupo"] = {str(k): round(float(v), 4) for k, v in rec.items()}
    r["dif_recall_grupos"] = float(rec.max() - rec.min()) if len(rec) > 1 else 0.0
    r["sessoes_com_mais_de_um_grupo"] = int((n_grupos > 1).sum())
    return r


def cmd_treinar(a):
    from sklearn.ensemble import HistGradientBoostingClassifier
    import pandas as pd
    proj = P.carregar(a.projeto)
    pasta = pasta_conjunto(proj, a.conjunto)
    D, X, V, infos = carregar_candidatos(pasta)
    n_esp = int(a.n_esperado or infos[0].get("n_esperado") or proj.get("n_esperado") or 0)
    if n_esp <= 0:
        sys.exit("Falta o numero de insetos por arena (n_esperado no projeto).")
    y = (D.rotulo == 1).to_numpy()
    log("%d candidatos em %d filmagens: %d inseto, %d ruido, %d duvida | %d medidas | "
        "%d insetos marcados" % (len(D), D.filmagem.nunique(), int(y.sum()),
                                 int((D.rotulo == 0).sum()), int((D.rotulo == -1).sum()),
                                 X.shape[1], len(V)))
    if int(y.sum()) < 20 or int((D.rotulo == 0).sum()) < 20:
        sys.exit("Poucos exemplos para treinar (menos de 20 insetos ou de 20 ruidos).")
    fold, n_folds, de = dobras(D)
    log("dobras: " + "; ".join("%d: %s" % (k, ", ".join(u for u in de if de[u] == k))
                               for k in range(n_folds)))
    # amostra de treino: todos os insetos; ruido ate MAX_NEG_POR_POS por inseto, por
    # filmagem. Com um modelo de partida, metade do ruido sao os mais dificeis para ele.
    rng = np.random.default_rng(a.semente)
    dificil = None
    if a.partir_de:
        dificil = M.ClassificadorBlob(a.partir_de, 0.5).pontuar_medidas(X)
    usa = np.zeros(len(D), bool)
    for _f, g in D.groupby("filmagem"):
        pos = g.index[g.rotulo == 1].to_numpy()
        neg = g.index[g.rotulo == 0].to_numpy()
        n_neg = min(len(neg), max(50, MAX_NEG_POR_POS * len(pos)))
        if dificil is not None and len(neg):
            ordem = neg[np.argsort(-dificil[neg])]
            metade = ordem[:n_neg // 2]
            resto = ordem[n_neg // 2:]
            esc = np.concatenate([metade, rng.choice(resto, min(len(resto), n_neg - len(metade)),
                                                     replace=False)])
        else:
            esc = rng.choice(neg, n_neg, replace=False) if len(neg) else neg
        usa[pos] = True
        usa[esc] = True
    log("amostra de treino: %d (%d inseto, %d ruido)" % (usa.sum(), int((y & usa).sum()),
                                                         int((~y & usa).sum())))
    fora = np.full(len(D), np.nan)
    for k in range(n_folds):
        tr, te = usa & (fold != k), fold == k
        if not te.any() or y[tr].sum() == 0 or (~y[tr]).sum() == 0:
            sys.exit("A dobra %d ficou sem exemplo de treino ou de teste." % k)
        m = HistGradientBoostingClassifier(random_state=SEMENTE_TREINO, **HIPER).fit(X[tr], y[tr])
        fora[te] = m.predict_proba(X[te])[:, 1]
        cam = os.path.join(pasta, "dobra%d.npz" % k)
        exportar_npz(m, cam, X.shape[1])
        err = conferir_export(m, cam, X[te][:2000])
        log("  dobra %d: treino %d, teste %d, export confere (diferenca maxima %.1e)" % (
            k, tr.sum(), te.sum(), err))
        if err > 1e-5:
            sys.exit("O export da dobra %d nao reproduz o scikit-learn." % k)
    tabelas, linhas = [], []
    for c in CORTES:
        t = avaliar(D, V, fora, c, n_esp)
        tabelas.append(t)
        linhas.append(dict(corte=c, **resumo(t)))
    F = pd.concat(tabelas, ignore_index=True)
    R = pd.DataFrame(linhas)
    kw = dict(index=False, sep=";", decimal=",", encoding="utf-8-sig")
    F.to_csv(os.path.join(pasta, "validacao_por_filmagem.csv"), **kw)
    R.drop(columns=["recall_por_grupo"]).round(4).to_csv(
        os.path.join(pasta, "validacao_por_corte.csv"), **kw)
    log("\nVALIDACAO FORA DA DOBRA (aceitacao do motor, sem rastreador):")
    log(R[["corte", "recall", "precisao", "recall_disco", "recall_borda", "recall_chao",
           "dif_recall_grupos", "pior_precisao"]].round(3).to_string(index=False))
    ok = R[R.precisao >= PRECISAO_MINIMA]
    if len(ok):
        sug = float(ok.sort_values("recall", ascending=False).corte.iloc[0])
    else:
        f1 = 2 * R.recall * R.precisao / (R.recall + R.precisao).clip(lower=1e-9)
        sug = float(R.loc[f1.idxmax(), "corte"])
    log("\ncorte sugerido (precisao >= %.2f, maior recall): %.2f" % (PRECISAO_MINIMA, sug))
    final = HistGradientBoostingClassifier(random_state=SEMENTE_TREINO, **HIPER).fit(X[usa], y[usa])
    cam_final = os.path.join(pasta, "modelo.npz")
    exportar_npz(final, cam_final, X.shape[1])
    err = conferir_export(final, cam_final, X[:5000])
    if err > 1e-5:
        sys.exit("O export do modelo final nao reproduz o scikit-learn (%.1e)." % err)
    sem_cand = int(sum(i.get("n_insetos_sem_candidato", 0) for i in infos))
    res = {"treino": VERSAO, "motor": getattr(M, "VERSAO", ""), "gerado_em": agora(),
           "projeto": proj["nome"], "conjunto": a.conjunto,
           "n_filmagens": int(D.filmagem.nunique()), "n_insetos_marcados": int(len(V)),
           "n_candidatos": int(len(D)), "n_inseto": int(y.sum()),
           "n_ruido": int((D.rotulo == 0).sum()), "n_duvida": int((D.rotulo == -1).sum()),
           "n_treino": int(usa.sum()), "insetos_sem_candidato": sem_cand,
           "teto_de_recall": round(1.0 - sem_cand / max(1, len(V)), 4),
           "n_esperado": n_esp, "tol_mm": infos[0].get("tol_mm"),
           "duvida_mm": infos[0].get("duvida_mm"), "borda_mm": infos[0].get("borda_mm"),
           "recorte_mm": infos[0].get("recorte_mm"),
           "mm_por_pixel": sorted({round(float(i["mm_por_pixel"]), 4) for i in infos}),
           "modelo": dict(tipo="HistGradientBoostingClassifier", medidas=int(X.shape[1]),
                          semente=SEMENTE_TREINO, **HIPER),
           "partiu_de": os.path.basename(a.partir_de) if a.partir_de else None,
           "dobras": {str(k): [u for u in de if de[u] == k] for k in range(n_folds)},
           "corte_sugerido": sug, "validacao_por_corte": linhas,
           "modelo_sha256": sha256(cam_final)}
    with io.open(os.path.join(pasta, "treino_RESUMO.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    log("modelo final: %s (diferenca maxima no export %.1e)" % (cam_final, err))
    return 0


# ---------------------------------------------------------------- congelar
def cmd_congelar(a):
    proj = P.carregar(a.projeto)
    pasta = pasta_conjunto(proj, a.conjunto)
    cam_res = os.path.join(pasta, "treino_RESUMO.json")
    if not os.path.exists(cam_res):
        sys.exit("Rode 'treinar' antes: nao achei %s" % cam_res)
    with io.open(cam_res, encoding="utf-8") as fh:
        res = json.load(fh)
    modelo = os.path.join(pasta, "modelo.npz")
    if sha256(modelo) != res["modelo_sha256"]:
        sys.exit("O modelo.npz nao e o do treino registrado. Rode 'treinar' de novo.")
    corte = float(a.corte if a.corte is not None else res["corte_sugerido"])
    val = next((v for v in res["validacao_por_corte"] if abs(v["corte"] - corte) < 1e-9), None)
    if val is None:
        sys.exit("Corte %.2f nao foi avaliado. Avaliados: %s" % (
            corte, ", ".join("%.2f" % v["corte"] for v in res["validacao_por_corte"])))
    cega = os.path.exists(os.path.join(pasta, "quadros.csv"))
    criterios = {
        "precisao_fora_da_dobra_minima_%.2f" % PRECISAO_MINIMA: val["precisao"] >= PRECISAO_MINIMA,
        "diferenca_de_recall_entre_grupos_maxima_%.2f" % DIF_GRUPOS_MAXIMA:
            val["dif_recall_grupos"] <= DIF_GRUPOS_MAXIMA,
        "marcacao_cega": cega,
        "ao_menos_%d_filmagens" % FILMAGENS_MINIMAS: res["n_filmagens"] >= FILMAGENS_MINIMAS}
    passou = all(criterios.values())
    for k, v in criterios.items():
        log("  [%s] %s" % ("ok" if v else "NAO", k))
    if not passou and not a.rascunho:
        sys.exit("A versao nao passa nos criterios minimos. Para guardar mesmo assim, como "
                 "nao validada, repita com --rascunho.")
    nome = a.nome.strip()
    if not nome or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in nome):
        sys.exit("Nome de versao: so minusculas, numeros e hifen, no formato "
                 "<inseto>-<arena>-<linha>-<numero>. Exemplo: meuinseto-disco-clf-1")
    destino = os.path.join(os.path.dirname(proj["arquivo"]), "versoes", nome)
    if os.path.exists(destino):
        sys.exit("Ja existe a versao %s. Versao congelada nao muda: use o numero seguinte." % nome)
    os.makedirs(os.path.join(destino, "validacao"))
    shutil.copy2(modelo, os.path.join(destino, "modelo.npz"))
    base = os.path.join(proj["configs"], "_base.yaml")
    if not os.path.exists(base):
        base = os.path.join(AQUI, "config_de_partida.yaml")
    shutil.copy2(base, os.path.join(destino, "config_de_partida.yaml"))
    for arq in ("validacao_por_filmagem.csv", "validacao_por_corte.csv", "treino_RESUMO.json"):
        shutil.copy2(os.path.join(pasta, arq), os.path.join(destino, "validacao", arq))
    marc_sha = None
    cam_marc = os.path.join(pasta, "marcacao.csv")
    if os.path.exists(cam_marc):
        marc_sha = sha256(cam_marc)
        if a.com_marcacao:
            os.makedirs(os.path.join(destino, "marcacao"))
            for arq in ("marcacao.csv", "quadros.csv"):
                shutil.copy2(os.path.join(pasta, arq), os.path.join(destino, "marcacao", arq))
    ficha = {
        "nome": nome, "validada": bool(passou), "congelada_em": agora(),
        "autor": a.autor or "", "como_citar": "", "licenca": "",
        "inseto": {"especie": a.especie or "", "estagio": a.estagio or "",
                   "comprimento_mm": a.comprimento_mm, "escuro": True},
        "arena": {"diametro_mm": proj.get("diametro_placa_mm"),
                  "zona_diametro_mm": proj.get("diametro_disco_mm"),
                  "insetos_por_arena": res["n_esperado"]},
        "camera": {"mm_por_pixel": res["mm_por_pixel"]},
        "dados": {"filmagens": res["n_filmagens"], "insetos_marcados": res["n_insetos_marcados"],
                  "candidatos": res["n_candidatos"], "marcacao_cega": cega,
                  "marcacao_sha256": marc_sha, "marcacao_incluida": bool(a.com_marcacao)},
        "treino": {"modelo": res["modelo"], "dobras": res["dobras"],
                   "partiu_de": res.get("partiu_de"), "programa": res["treino"]},
        "validacao": {"corte": corte, "tolerancia_mm": res["tol_mm"],
                      "faixa_da_borda_mm": res["borda_mm"],
                      "teto_de_recall": res["teto_de_recall"],
                      **{k: (round(v, 4) if isinstance(v, float) else v)
                         for k, v in val.items() if k != "corte"}},
        "criterios": criterios,
        "limites": a.limites or "",
        "motor": res.get("motor", ""), "modelo_sha256": res["modelo_sha256"],
        "uso": {"classificador_corte": corte,
                "classificador_recorte_mm": res.get("recorte_mm")}}
    with io.open(os.path.join(destino, "ficha.json"), "w", encoding="utf-8") as fh:
        json.dump(ficha, fh, ensure_ascii=False, indent=1)
    log("Versao %s gravada em %s (%s)" % (nome, destino,
                                         "validada" if passou else "RASCUNHO, nao validada"))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Treinar o modelo de deteccao de um projeto.")
    ap.add_argument("comando", choices=["quadros", "marcar", "extrair", "treinar", "congelar"])
    ap.add_argument("projeto")
    ap.add_argument("nome", nargs="?", default="", help="nome da versao (so em congelar)")
    ap.add_argument("--conjunto", default="conjunto_1")
    ap.add_argument("--instantes", type=int, default=3, help="instantes por filmagem (quadros)")
    ap.add_argument("--semente", type=int, default=1)
    ap.add_argument("--ampliar", type=float, default=2.0, help="ampliacao dos recortes")
    ap.add_argument("--refazer", action="store_true")
    ap.add_argument("--marcacao", default=None)
    ap.add_argument("--tol-mm", dest="tol_mm", type=float, default=2.0)
    ap.add_argument("--duvida-mm", dest="duvida_mm", type=float, default=4.0)
    ap.add_argument("--borda-mm", dest="borda_mm", type=float, default=1.5)
    ap.add_argument("--partir-de", dest="partir_de", default=None,
                    help="modelo .npz existente, para aprimorar")
    ap.add_argument("--n-esperado", dest="n_esperado", type=int, default=None)
    ap.add_argument("--corte", type=float, default=None)
    ap.add_argument("--rascunho", action="store_true")
    ap.add_argument("--com-marcacao", dest="com_marcacao", action="store_true")
    ap.add_argument("--autor", default="")
    ap.add_argument("--especie", default="")
    ap.add_argument("--estagio", default="")
    ap.add_argument("--comprimento-mm", dest="comprimento_mm", type=float, default=None)
    ap.add_argument("--limites", default="")
    a = ap.parse_args(argv)
    return {"quadros": cmd_quadros, "marcar": cmd_marcar, "extrair": cmd_extrair,
            "treinar": cmd_treinar, "congelar": cmd_congelar}[a.comando](a)


if __name__ == "__main__":
    raise SystemExit(main())
