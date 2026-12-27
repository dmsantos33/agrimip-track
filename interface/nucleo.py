# -*- coding: utf-8 -*-
"""
nucleo.py  -  tudo que a interface do AGRIMIP Track faz e que nao e janela.

A janela (agrimip_track.py) so desenha e chama o que esta aqui. Nada neste
arquivo importa tkinter, entao ele pode ser testado sem tela
(testes/teste_interface.py).

A interface nao tem algoritmo proprio: ela monta o projeto, o config de cada
filmagem e a linha de comando, e chama o motor e os programas de conferencia
como processos separados. A linha de comando de cada acao fica visivel, para
que qualquer leitura feita pela janela possa ser repetida sem ela.
"""
import csv
import json
import os
import subprocess
import sys
import threading

VERSAO = "0.6.0"

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR_DIR = os.path.normpath(os.path.join(AQUI, "..", "motor"))
MOTOR = os.path.join(MOTOR_DIR, "agrimip_motor.py")
TREINO = os.path.join(MOTOR_DIR, "treino.py")
CONFIG_DE_PARTIDA = os.path.join(MOTOR_DIR, "config_de_partida.yaml")
CONFIG_DE_PARTIDA_PLACA150 = os.path.join(MOTOR_DIR, "config_de_partida_placa150.yaml")
# ponto de partida por tamanho de arena: o config_de_partida.yaml e o da arena
# de 60 mm; o da placa de 150 mm e o da leitura do doutorado em placa grande.
PONTOS_DE_PARTIDA = {"arena_60mm": CONFIG_DE_PARTIDA, "placa_150mm": CONFIG_DE_PARTIDA_PLACA150}
PLACA_GRANDE_MM = 100.0


def ponto_de_partida(proj):
    """(chave, arquivo) do config de partida que vale para o projeto.

    'automatico' (ou vazio) escolhe pelo diametro da placa declarado: de
    PLACA_GRANDE_MM para cima, o da placa de 150 mm; abaixo, o da arena de
    60 mm. Na sessao de testes de 20/12/2026 o config da arena de 60 mm,
    usado em placa de 150 mm, detectou de 66% a 75% dos insetos, contra 86%
    com o da placa de 150 mm."""
    escolha = str(proj.get("ponto_de_partida") or "automatico").strip().lower()
    if escolha in PONTOS_DE_PARTIDA:
        return escolha, PONTOS_DE_PARTIDA[escolha]
    try:
        d = float(proj.get("diametro_placa_mm") or 0)
    except (TypeError, ValueError):
        d = 0.0
    chave = "placa_150mm" if d >= PLACA_GRANDE_MM else "arena_60mm"
    return chave, PONTOS_DE_PARTIDA[chave]
ARQ_TEXTOS = os.path.join(AQUI, "textos.json")
RAIZ = os.path.normpath(os.path.join(AQUI, ".."))
# Pastas do aplicativo onde a janela procura modelos (.npz). "modelos" e para
# modelos publicados junto com o programa; "_local/modelos" fica fora do
# repositorio (.gitignore), para modelos que o autor usa e nao publica.
PASTAS_DE_MODELOS = [("aplicativo", os.path.join(RAIZ, "modelos")),
                     ("local", os.path.join(RAIZ, "_local", "modelos"))]
ARQ_PREFERENCIAS = os.path.join(os.path.expanduser("~"), ".agrimip_track.json")

COMANDOS = ["info", "arena", "fundo", "rastrear", "metricas", "conferir",
            "tudo", "quadros", "trecho"]

# opcao da interface -> (flag do motor, tipo). tipo "sim" = flag sem valor.
OPCOES = [
    ("traj", "--traj", "arquivo"),
    ("segundos", "--segundos", "numero"),
    ("n", "--n", "inteiro"),
    ("inicio_min", "--inicio-min", "numero"),
    ("duracao_min", "--duracao-min", "numero"),
    ("processos", "--processos", "inteiro"),
    ("calibrar", "--calibrar", "inteiro"),
    ("janela_min", "--janela-min", "numero"),
    ("threads", "--threads", "inteiro"),
    ("de", "--de", "numero"),
    ("ate", "--ate", "numero"),
    ("a_cada", "--a-cada", "numero"),
    ("ler", "--ler", "numero"),
    ("amostra_no", "--amostra-no", "texto"),
    ("cena_inicio", "--cena-inicio", "numero"),
    ("sem_mapas", "--sem-mapas", "sim"),
    ("mapas_por_janela", "--mapas-por-janela", "sim"),
]
# quais opcoes fazem sentido em cada comando (as outras o motor ignora)
OPCOES_POR_COMANDO = {
    "info": [],
    "arena": [],
    "fundo": [],
    "quadros": ["n"],
    "trecho": ["inicio_min", "duracao_min"],
    "rastrear": ["processos", "threads", "de", "ate", "a_cada", "ler",
                 "amostra_no", "cena_inicio", "calibrar", "janela_min", "traj"],
    "metricas": ["traj", "sem_mapas", "mapas_por_janela"],
    "tudo": ["processos", "threads", "de", "ate", "a_cada", "ler", "amostra_no",
             "cena_inicio", "calibrar", "janela_min", "sem_mapas",
             "mapas_por_janela"],
    "conferir": ["traj", "segundos"],
}
CAMPOS_MAPA = ["usar", "sessao", "grupo", "nome", "caminho"]
# Papel do video. Vazio = sem papel: o video aparece em Treinar, Testar e Ler,
# como nas versoes anteriores. Com papel, ele so aparece na tela do papel, e um
# video de teste ou de leitura nunca entra no treino.
PAPEIS = ("", "treino", "teste", "leitura")
ARQ_PROJETO_TREINO = "projeto_treino.json"
ARQ_MAPA_TREINO = "filmagens_treino.csv"
PASSOS_TREINO = ("quadros", "marcar", "extrair", "treinar", "congelar")

# Grupos de medidas da tela Medicoes. As colunas sao as que o motor grava na
# aba POR_PLACA; as marcadas com (*) sao calculadas pela janela a partir delas
# (ver colunas_derivadas). Coluna que nao esta em grupo nenhum aparece sempre.
GRUPOS_MEDIDAS = (
    ("deslocamento", (
        "distancia_por_inseto_mm", "distancia_por_inseto_mm_por_min",
        "velocidade_media_mm_s", "velocidade_media_em_movimento_mm_s",
        "velocidade_maxima_mm_s", "velocidade_p99_mm_s", "taxa_mobilidade_pct",
        "prop_intervalos_moveis", "insetos_moveis_por_quadro", "celulas_visitadas",
        "area_percorrida_pct", "areas_exploradas", "areas_totais",
        "taxa_exploracao_pct")),
    ("parada", (
        "insetos_imoveis_por_quadro", "prop_tempo_parado")),
    ("disco_parede", (
        "insetos_em_disco_media", "prop_insetos_em_disco", "pct_insetos_em_disco",
        "disco_limite_inferior", "disco_limite_superior",                  # (*)
        "disco_limite_inferior_pct", "disco_limite_superior_pct",          # (*)
        "tempo_por_inseto_em_disco_min", "indice_preferencia_disco",
        "dist_media_ao_centro_do_disco_mm", "dist_media_a_borda_do_disco_mm",
        "area_disco_mm2", "dist_media_ao_centro_da_arena_mm",
        "dist_media_a_parede_mm", "pct_tempo_junto_a_parede")),
    ("qualidade", (
        "insetos_declarados", "insetos_detectados_por_quadro", "taxa_deteccao_pct",
        "nao_localizados_por_quadro", "nao_localizados_pct",               # (*)
        "insetos_nao_vistos_por_quadro", "candidatos_brutos_por_quadro",
        "razao_candidatos_declarado", "tempo_analisado_min", "amostras_analisadas",
        "trechos_lidos", "deteccoes_totais", "recusados_por_quadro",
        "frac_recusada_pelo_classificador", "prop_passos_no_teto",
        "limiar_movimento_mm", "intervalo_do_passo_s", "passos_pareados",
        "objetos_fixos", "rastreamento")),
)
DERIVADAS = ("nao_localizados_por_quadro", "nao_localizados_pct",
             "disco_limite_inferior", "disco_limite_superior",
             "disco_limite_inferior_pct", "disco_limite_superior_pct")
EXT_VIDEO = (".mp4", ".avi", ".mov", ".mkv", ".mts", ".m4v", ".wmv")


class Erro(Exception):
    """Erro com mensagem pronta para mostrar ao usuario (chave de texto)."""

    def __init__(self, chave, **dados):
        Exception.__init__(self, chave)
        self.chave = chave
        self.dados = dados


# ---------------------------------------------------------------- textos
class Textos:
    def __init__(self, idioma="pt", caminho=ARQ_TEXTOS):
        with open(caminho, encoding="utf-8") as fh:
            self.tudo = json.load(fh)
        self.idioma = idioma if idioma in self.idiomas() else "pt"

    def idiomas(self):
        return list(self.tudo["_idiomas"].keys())

    def __call__(self, chave, **dados):
        item = self.tudo.get(chave)
        if item is None:
            return chave
        texto = item.get(self.idioma) or item.get("pt") or chave
        if dados:
            try:
                return texto.format(**dados)
            except (KeyError, IndexError, ValueError):
                return texto
        return texto

    def erro(self, exc):
        if isinstance(exc, Erro):
            return self(exc.chave, **exc.dados)
        return str(exc)


def ler_preferencias():
    try:
        with open(ARQ_PREFERENCIAS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def gravar_preferencias(pref):
    try:
        with open(ARQ_PREFERENCIAS, "w", encoding="utf-8") as fh:
            json.dump(pref, fh, indent=2, ensure_ascii=False)
    except OSError:
        pass


# ---------------------------------------------------------------- projeto
def _projeto_mod():
    if MOTOR_DIR not in sys.path:
        sys.path.insert(0, MOTOR_DIR)
    import projeto
    return projeto


def _yaml():
    import yaml
    return yaml


def _num(v, inteiro=False):
    if v is None:
        return None
    s = str(v).strip().replace(",", ".")
    if s == "":
        return None
    f = float(s)
    return int(round(f)) if inteiro else f


def nome_seguro(texto):
    s = "".join(c if (c.isalnum() or c in "-_") else "_" for c in str(texto).strip())
    return s.strip("_") or "projeto"


def versao_motor():
    """Versao do motor, lida do arquivo (sem importar o motor inteiro)."""
    try:
        with open(MOTOR, encoding="utf-8") as fh:
            for linha in fh:
                if linha.startswith("VERSAO"):
                    valor = linha.split("=", 1)[1].split("#", 1)[0]
                    return valor.strip().strip("\"'")
    except OSError:
        pass
    return "?"


def listar_modelos(arquivo_projeto=None):
    """Modelos (.npz) achados nas pastas de modelos do aplicativo e do projeto.

    Procura em PASTAS_DE_MODELOS e, com projeto aberto, nas pastas "modelos" e
    "versoes" do projeto (onde treino.py congela as versoes). Devolve uma lista
    de (onde, nome relativo a pasta, caminho absoluto), sem repetir arquivo.
    So lista: nao confere nem escolhe o modelo.
    """
    pastas = list(PASTAS_DE_MODELOS)
    if arquivo_projeto:
        base = os.path.dirname(os.path.abspath(arquivo_projeto))
        pastas += [("projeto", os.path.join(base, "modelos")),
                   ("versao", os.path.join(base, "versoes"))]
    achados, vistos = [], set()
    for onde, pasta in pastas:
        if not os.path.isdir(pasta):
            continue
        for raiz, dirs, arqs in os.walk(pasta):
            dirs.sort()
            for a in sorted(arqs):
                if not a.lower().endswith(".npz"):
                    continue
                cam = os.path.normcase(os.path.normpath(os.path.join(raiz, a)))
                if cam in vistos:
                    continue
                vistos.add(cam)
                cam = os.path.normpath(os.path.join(raiz, a))
                rel = os.path.relpath(cam, pasta).replace("\\", "/")
                achados.append((onde, rel, cam))
    return achados


def criar_projeto(pasta, dados):
    """Grava projeto.json e a tabela das filmagens (vazia) em `pasta`."""
    P = _projeto_mod()
    os.makedirs(pasta, exist_ok=True)
    cam = os.path.join(pasta, P.ARQUIVO)
    if os.path.exists(cam):
        raise Erro("erro_projeto_existe", pasta=pasta)
    proj = {"nome": nome_seguro(dados.get("nome") or os.path.basename(pasta)),
            "titulo": dados.get("titulo") or "",
            "configs": "configs", "mapa": "filmagens.csv", "modelo": "",
            "saida": "leituras", "coluna_sessao": "sessao",
            "coluna_grupo": "grupo", "formato_sessao": "Sessao {n}",
            "ordem_grupos": [], "cena_inicial_min": 10, "escala_por": "disco"}
    with open(cam, "w", encoding="utf-8") as fh:
        json.dump(proj, fh, indent=2, ensure_ascii=False)
    for sub in ("configs", "leituras", "modelos"):
        os.makedirs(os.path.join(pasta, sub), exist_ok=True)
    gravar_mapa(os.path.join(pasta, "filmagens.csv"), [])
    salvar_projeto(cam, dados)
    return cam


def abrir_projeto(caminho):
    return _projeto_mod().carregar(caminho)


def salvar_projeto(caminho, dados):
    """Atualiza os campos editaveis do projeto.json, sem tocar nos demais."""
    P = _projeto_mod()
    if os.path.isdir(caminho):
        caminho = os.path.join(caminho, P.ARQUIVO)
    with open(caminho, encoding="utf-8") as fh:
        proj = json.load(fh)
    base = os.path.dirname(os.path.abspath(caminho))
    for k in ("titulo", "escala_por", "ponto_de_partida"):
        if k in dados:
            proj[k] = dados[k] or ""
    for k in ("classificador_corte", "classificador_corte_disco"):
        if k in dados:
            proj[k] = _num(dados[k])
    for k in ("diametro_placa_mm", "diametro_disco_mm", "trecho_de_min",
              "trecho_ate_min", "cena_inicial_min"):
        if k in dados:
            proj[k] = _num(dados[k])
    for k in ("n_esperado", "n_arenas"):
        if k in dados:
            proj[k] = _num(dados[k], inteiro=True)
    if "ordem_grupos" in dados:
        v = dados["ordem_grupos"]
        if isinstance(v, str):
            v = [g.strip() for g in v.replace(";", ",").split(",") if g.strip()]
        proj["ordem_grupos"] = list(v or [])
    if "modelo" in dados:
        proj["modelo"] = caminho_no_projeto(base, dados["modelo"])
    with open(caminho, "w", encoding="utf-8") as fh:
        json.dump(proj, fh, indent=2, ensure_ascii=False)
    return P.carregar(caminho)


def caminho_no_projeto(base, cam):
    """Caminho relativo a pasta do projeto quando esta dentro dela; senao, inteiro."""
    cam = cam or ""
    if cam:
        try:
            rel = os.path.relpath(cam, base)
            if not rel.startswith(".."):
                cam = rel.replace("\\", "/")
        except ValueError:
            pass
    return cam


def modelo_da_filmagem(proj, linha=None):
    """(caminho, origem) do modelo que le a filmagem.

    origem e "filmagem" quando a linha da tabela traz modelo proprio (coluna
    "modelo" de filmagens.csv) e "projeto" quando vale o modelo do projeto.
    Caminho relativo e resolvido a partir da pasta do projeto.
    """
    proprio = (linha or {}).get("modelo") or ""
    if proprio:
        if not os.path.isabs(proprio):
            proprio = os.path.join(os.path.dirname(proj["arquivo"]), proprio)
        return os.path.normpath(proprio), "filmagem"
    return proj.get("modelo") or "", "projeto"


def ler_mapa(proj):
    """Linhas da tabela das filmagens, como o usuario as editou."""
    cam = proj["mapa"]
    if not os.path.exists(cam):
        return []
    with open(cam, encoding="utf-8-sig", newline="") as fh:
        amostra = fh.read(2048)
        fh.seek(0)
        sep = ";" if amostra.count(";") >= amostra.count(",") else ","
        linhas = []
        for r in csv.DictReader(fh, delimiter=sep):
            linhas.append({
                "usar": (r.get("usar") or "S").strip().upper()[:1] != "N",
                "sessao": (r.get(proj.get("coluna_sessao") or "sessao") or "").strip(),
                "grupo": (r.get(proj.get("coluna_grupo") or "grupo") or "").strip(),
                "nome": (r.get("nome") or "").strip(),
                "caminho": (r.get("caminho") or "").strip(),
                "modelo": (r.get("modelo") or "").strip(),
                "papel": papel_valido(r.get("papel"))})
    return [l for l in linhas if l["nome"]]


def papel_valido(texto):
    """Papel como esta em PAPEIS; qualquer outro texto vira sem papel."""
    v = (texto or "").strip().lower()
    return v if v in PAPEIS else ""


def linhas_do_papel(linhas, papel):
    """Filmagens em uso que aparecem na tela do papel: as do papel e as sem papel."""
    return [l for l in linhas if l.get("usar", True) and (l.get("papel") or "") in ("", papel)]


def gravar_mapa(caminho, linhas, col_sessao="sessao", col_grupo="grupo"):
    nomes = [l["nome"] for l in linhas]
    repetidos = sorted({n for n in nomes if nomes.count(n) > 1})
    if repetidos:
        raise Erro("erro_nome_repetido", nomes=", ".join(repetidos))
    # a coluna "modelo" so entra quando alguma filmagem tem modelo proprio:
    # sem ela, o arquivo sai igual ao das versoes anteriores
    # a coluna "papel" segue a mesma regra
    com_modelo = any(l.get("modelo") for l in linhas)
    com_papel = any(papel_valido(l.get("papel")) for l in linhas)
    with open(caminho, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["usar", col_sessao, col_grupo, "nome", "caminho"]
                   + (["modelo"] if com_modelo else [])
                   + (["papel"] if com_papel else []))
        for l in linhas:
            w.writerow(["S" if l.get("usar", True) else "N", l.get("sessao", ""),
                        l.get("grupo", ""), l["nome"], l["caminho"]]
                       + ([l.get("modelo") or ""] if com_modelo else [])
                       + ([papel_valido(l.get("papel"))] if com_papel else []))


def linha_de_video(caminho, sessao="", grupo=""):
    return {"usar": True, "sessao": str(sessao), "grupo": str(grupo),
            "nome": os.path.splitext(os.path.basename(caminho))[0],
            "caminho": os.path.abspath(caminho), "modelo": "", "papel": ""}


# ---------------------------------------------------------------- configs
def caminho_config(proj, nome):
    return os.path.join(proj["configs"], nome + "_config.yaml")


def imagem_arenas(proj, nome):
    return os.path.join(proj["configs"], nome + "_arenas.png")


def ler_config(caminho):
    with open(caminho, encoding="utf-8") as fh:
        return _yaml().safe_load(fh) or {}


def gravar_config(caminho, cfg):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as fh:
        _yaml().safe_dump(cfg, fh, allow_unicode=True, sort_keys=False)


def config_base(proj):
    """Config que serve de ponto de partida para as filmagens do projeto."""
    proprio = os.path.join(proj["configs"], "_base.yaml")
    return proprio if os.path.exists(proprio) else ponto_de_partida(proj)[1]


def aplicar_projeto(cfg, proj, sem_classificador=False, linha=None):
    """Leva para o config da filmagem o que o projeto declara.

    Com a linha da tabela, o modelo proprio da filmagem (se houver) vale no
    lugar do modelo do projeto. Devolve (cfg, faltas): faltas e a lista de
    chaves de texto do que impede a leitura. A escala nao e calculada aqui: o config sai com
    escala_automatica ligada e mm_por_pixel vazio, e o motor calcula.
    """
    cfg = dict(cfg)
    faltas = []
    por = (proj.get("escala_por") or "disco").strip().lower()
    cfg["calibrar_escala_por"] = por
    cfg["diametro_placa_mm"] = proj.get("diametro_placa_mm")
    cfg["diametro_disco_mm"] = proj.get("diametro_disco_mm")
    cfg["escala_automatica"] = True
    cfg["mm_por_pixel"] = None
    cfg["usar_escala_mm"] = True
    if proj.get("n_esperado"):
        cfg["n_esperado"] = int(proj["n_esperado"])
    else:
        faltas.append("falta_n_esperado")
    if proj.get("cena_inicial_min") is not None:
        cfg["cena_inicio_min"] = float(proj["cena_inicial_min"])
    arenas = cfg.get("arenas") or []
    if proj.get("n_esperado") and arenas:
        # o motor tira de cada arena o numero declarado para a taxa de deteccao,
        # os insetos nao vistos e o parecer; sem isso esses campos saem vazios
        arenas = [dict(a, n_esperado=int(proj["n_esperado"])) for a in arenas]
        cfg["arenas"] = arenas
    if not arenas:
        faltas.append("falta_arenas")
    if proj.get("n_arenas") and arenas and len(arenas) != int(proj["n_arenas"]):
        faltas.append("falta_n_arenas")
    if por == "disco":
        if not proj.get("diametro_disco_mm"):
            faltas.append("falta_diametro_disco")
        if arenas and not all(a.get("zonas") for a in arenas):
            faltas.append("falta_disco_marcado")
    elif not proj.get("diametro_placa_mm"):
        faltas.append("falta_diametro_placa")
    modelo, origem = modelo_da_filmagem(proj, linha)
    if sem_classificador:
        cfg["usar_classificador"] = False
        cfg["classificador_npz"] = None
        # sem modelo, as chaves que dependem dele nao podem ficar ligadas
        cfg["fixo_checa_classificador"] = None
    elif modelo and os.path.exists(modelo):
        cfg["usar_classificador"] = True
        cfg["classificador_npz"] = modelo
    else:
        faltas.append("falta_modelo_filmagem" if origem == "filmagem" else "falta_modelo")
    # cortes do classificador declarados no projeto valem sobre os do config
    for chave in ("classificador_corte", "classificador_corte_disco"):
        if proj.get(chave) is not None:
            cfg[chave] = float(proj[chave])
    # cortes do parecer que faltam no config: os do ponto de partida. Sem
    # eles o motor usa os cortes antigos (de rastreamento com identidade) e
    # reprova toda leitura de psilideo.
    try:
        partida = ler_config(ponto_de_partida(proj)[1])
    except Exception:                                    # noqa
        partida = {}
    faltando = [k for k in partida if str(k).startswith("parecer_") and k not in cfg]
    for k in faltando:
        cfg[k] = partida[k]
    aud = dict(cfg.get("auditoria") or {})
    aud["projeto"] = proj.get("nome")
    aud["interface"] = VERSAO
    if faltando:
        aud["parecer_completado_de"] = os.path.basename(ponto_de_partida(proj)[1])
    if linha and linha.get("caminho"):
        # quem le depois (insetos_parados.py, para a ficha com imagem) acha o video aqui
        aud["filmagem"] = linha["caminho"]
    cfg["auditoria"] = aud
    return cfg, faltas


def preparar_config(proj, nome, sem_classificador=False, linha=None):
    cam = caminho_config(proj, nome)
    if not os.path.exists(cam):
        raise Erro("falta_config", nome=nome)
    if linha is None:
        linha = next((l for l in ler_mapa(proj) if l["nome"] == nome), None)
    cfg, faltas = aplicar_projeto(ler_config(cam), proj, sem_classificador, linha)
    gravar_config(cam, cfg)
    return cam, faltas


def situacao(proj, linha):
    """Em que ponto a filmagem esta: video, arenas, pronta para ler."""
    s = {"video": os.path.exists(linha["caminho"]), "arenas": 0, "faltas": []}
    cam = caminho_config(proj, linha["nome"])
    if os.path.exists(cam):
        cfg = ler_config(cam)
        s["arenas"] = len(cfg.get("arenas") or [])
        s["faltas"] = aplicar_projeto(cfg, proj, linha=linha)[1]
    else:
        s["faltas"] = ["falta_arenas"]
    if not s["video"]:
        s["faltas"].insert(0, "falta_video")
    return s


def pendencias(proj, linhas):
    """O que falta para ler, na ordem do menu: lista de (chave de texto, passo, dados)."""
    falta = []
    for campo in ("diametro_placa_mm", "diametro_disco_mm", "n_esperado"):
        if not proj.get(campo):
            falta.append(("pend_campo", "projeto", {"campo": campo}))
    em_uso = [l for l in linhas if l.get("usar", True)]
    if not em_uso:
        falta.append(("pend_sem_videos", "videos", {}))
    sit = [(l, situacao(proj, l)["faltas"]) for l in em_uso]
    n = sum(1 for _l, f in sit if "falta_video" in f)
    if n:
        falta.append(("pend_video", "videos", {"n": n}))
    n = sum(1 for _l, f in sit if set(f) & {"falta_arenas", "falta_n_arenas",
                                           "falta_disco_marcado"})
    if n:
        falta.append(("pend_arenas", "arenas", {"n": n}))
    n = sum(1 for _l, f in sit if "falta_modelo" in f)
    if n:
        falta.append(("pend_modelo", "treinar", {"n": n}))
    if em_uso and not linhas_do_papel(linhas, "leitura"):
        falta.append(("pend_sem_leitura", "videos", {}))
    return falta


def tamanho_do_video(caminho):
    """(largura, altura) do video, ou None se nao abrir."""
    import cv2
    cap = cv2.VideoCapture(caminho)
    try:
        if not cap.isOpened():
            return None
        return (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    finally:
        cap.release()


def copiar_arenas(proj, origem, linhas):
    """Copia as arenas e os discos de `origem` para as outras filmagens da sessao.

    So copia para filmagem da mesma sessao (sessao preenchida) e com o mesmo
    tamanho de imagem. O config de cada destino e mantido; so as arenas mudam.
    Devolve (copiadas, puladas), com o motivo de cada pulada.
    """
    de = next((l for l in linhas if l["nome"] == origem), None)
    cam_o = caminho_config(proj, origem)
    if de is None or not os.path.exists(cam_o):
        raise Erro("falta_config", nome=origem)
    if not str(de.get("sessao") or "").strip():
        raise Erro("erro_copia_sem_sessao", nome=origem)
    arenas = arenas_do_config(ler_config(cam_o))
    if not arenas:
        raise Erro("falta_config", nome=origem)
    tam_o = tamanho_do_video(de["caminho"]) if os.path.exists(de["caminho"]) else None
    copiadas, puladas = [], []
    for l in linhas:
        if l["nome"] == origem or str(l.get("sessao") or "").strip() != str(de["sessao"]).strip():
            continue
        if not os.path.exists(l["caminho"]):
            puladas.append((l["nome"], "falta_video"))
            continue
        if tam_o is not None and tamanho_do_video(l["caminho"]) != tam_o:
            puladas.append((l["nome"], "copia_tamanho_diferente"))
            continue
        cam = caminho_config(proj, l["nome"])
        base = ler_config(cam if os.path.exists(cam) else config_base(proj))
        gravar_config(cam, arenas_para_config(base, [dict(a, disco=dict(a["disco"])
                                                          if a["disco"] else None)
                                                     for a in arenas]))
        preparar_config(proj, l["nome"], linha=l)
        copiadas.append(l["nome"])
    return copiadas, puladas


# ---------------------------------------------------------------- arenas
def arenas_do_config(cfg):
    """Arenas como lista simples: nome, x, y, raio, disco (x, y, raio) ou None."""
    saida = []
    for a in cfg.get("arenas") or []:
        z = (a.get("zonas") or [None])[0]
        saida.append({"nome": a.get("nome"), "x": float(a["x"]), "y": float(a["y"]),
                      "raio": float(a["raio"]),
                      "disco": None if not z else {"x": float(z["x"]), "y": float(z["y"]),
                                                   "raio": float(z["raio"])}})
    return saida


def arenas_para_config(cfg, arenas):
    """Grava a lista simples de volta, renumerando por linha e coluna."""
    cfg = dict(cfg)
    if arenas:
        raio = sum(a["raio"] for a in arenas) / len(arenas)
        arenas = sorted(arenas, key=lambda a: (round(a["y"] / max(raio, 1.0)), a["x"]))
    novas = []
    for i, a in enumerate(arenas, 1):
        item = {"nome": "placa%d" % i, "tipo": "circulo", "x": int(round(a["x"])),
                "y": int(round(a["y"])), "raio": int(round(a["raio"])), "zonas": []}
        d = a.get("disco")
        if d:
            item["zonas"].append({"nome": "disco", "tipo": "circulo",
                                  "x": int(round(d["x"])), "y": int(round(d["y"])),
                                  "raio": int(round(d["raio"]))})
        novas.append(item)
    cfg["arenas"] = novas
    return cfg


def achar_arena(arenas, x, y):
    """(indice, parte) do que esta sob o ponto. parte: disco, borda, placa."""
    melhor = None
    for i, a in enumerate(arenas):
        d = ((x - a["x"]) ** 2 + (y - a["y"]) ** 2) ** 0.5
        if d > a["raio"] * 1.08:
            continue
        disco = a.get("disco")
        if disco:
            dd = ((x - disco["x"]) ** 2 + (y - disco["y"]) ** 2) ** 0.5
            if dd <= disco["raio"] * 1.15:
                parte = "disco_borda" if dd >= disco["raio"] * 0.75 else "disco"
                return i, parte
        parte = "borda" if d >= a["raio"] * 0.88 else "placa"
        if melhor is None or d < melhor[2]:
            melhor = (i, parte, d)
    return (melhor[0], melhor[1]) if melhor else (None, None)


def quadro_do_video(caminho, fracao=0.5):
    """Um quadro do video (BGR) para desenhar as arenas por cima."""
    import cv2
    cap = cv2.VideoCapture(caminho)
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total > 2:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * fracao))
        ok, img = cap.read()
        if not ok:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, img = cap.read()
        return img if ok else None
    finally:
        cap.release()


# ---------------------------------------------------------------- comandos
def python_exe():
    exe = sys.executable or "python"
    base = os.path.basename(exe).lower()
    if base.startswith("pythonw"):
        outro = os.path.join(os.path.dirname(exe), base.replace("pythonw", "python"))
        if os.path.exists(outro):
            return outro
    return exe


def montar_comando(comando, video, config=None, saida=None, **opcoes):
    """Argumentos do motor para um comando. Opcao vazia nao entra."""
    if comando not in COMANDOS:
        raise Erro("erro_comando", comando=comando)
    if not video:
        raise Erro("falta_video")
    args = [MOTOR, comando, video]
    if config:
        args += ["-c", config]
    if saida:
        args += ["-o", saida]
    validas = OPCOES_POR_COMANDO[comando]
    for chave, flag, tipo in OPCOES:
        if chave not in validas:
            continue
        v = opcoes.get(chave)
        if tipo == "sim":
            if v:
                args.append(flag)
            continue
        if v is None or str(v).strip() == "":
            continue
        if tipo == "numero":
            v = "%g" % _num(v)
        elif tipo == "inteiro":
            v = str(_num(v, inteiro=True))
        args += [flag, str(v)]
    if (opcoes.get("a_cada") in (None, "")) != (opcoes.get("ler") in (None, "")) \
            and "a_cada" in validas:
        raise Erro("erro_amostragem")
    return args


def linha_de_comando(args):
    """Texto que o usuario pode colar no terminal para repetir a acao."""
    partes = ["python"]
    for a in args:
        a = str(a)
        partes.append('"%s"' % a if (" " in a or "\\" in a or "/" in a) else a)
    return " ".join(partes)


def pasta_da_rodada(proj, rodada):
    return os.path.join(proj["saida"], nome_seguro(rodada))


def pasta_da_filmagem(proj, rodada, nome):
    return os.path.join(pasta_da_rodada(proj, rodada), nome)


def gravar_rodada(proj, rodada, nomes, opcoes=None):
    pasta = pasta_da_rodada(proj, rodada)
    os.makedirs(pasta, exist_ok=True)
    cam = os.path.join(pasta, "_rodada.json")
    antigos = []
    if os.path.exists(cam):
        try:
            with open(cam, encoding="utf-8") as fh:
                antigos = json.load(fh).get("filmagens") or []
        except (OSError, ValueError):
            antigos = []
    todos = antigos + [n for n in nomes if n not in antigos]
    with open(cam, "w", encoding="utf-8") as fh:
        json.dump({"projeto": proj["arquivo"], "configs": proj["configs"],
                   "mapa": proj["mapa"], "filmagens": todos,
                   "opcoes": opcoes or {}, "interface": VERSAO}, fh, indent=2,
                  ensure_ascii=False)
    return pasta


def tarefa_arena(proj, linha):
    cam = caminho_config(proj, linha["nome"])
    base = cam if os.path.exists(cam) else config_base(proj)
    return ("arena: " + linha["nome"],
            montar_comando("arena", linha["caminho"], base, proj["configs"]), None)


def tarefas_arena(proj, linha):
    """Arena em dois passos: o comando arena do motor e o ajuste da borda da
    placa pela razao entre os diametros declarados (motor/arenas_pela_razao.py).

    Antes, guarda o config que vale (o da filmagem, se houver, ou a base do
    projeto) e entrega ao motor uma copia sem classificador: a deteccao de
    arenas nao usa o modelo, e assim o registro nao mostra avisos do modelo.
    O ajuste grava o config da filmagem = config guardado + arenas novas."""
    nome = linha["nome"]
    cam = caminho_config(proj, nome)
    base = cam if os.path.exists(cam) else config_base(proj)
    antes = ler_config(base)
    os.makedirs(proj["configs"], exist_ok=True)
    arq_antes = os.path.join(proj["configs"], "_arena_%s_antes.yaml" % nome)
    arq_motor = os.path.join(proj["configs"], "_arena_%s_motor.yaml" % nome)
    gravar_config(arq_antes, antes)
    so_arena = {k: v for k, v in antes.items() if k not in ("arenas", "_alertas_validacao")}
    so_arena.update(usar_classificador=False, classificador_npz=None,
                    fixo_checa_classificador=None)
    gravar_config(arq_motor, so_arena)
    ajuste = [os.path.join(MOTOR_DIR, "arenas_pela_razao.py"), linha["caminho"], cam,
              "--antes", arq_antes]
    if proj.get("diametro_placa_mm") and proj.get("diametro_disco_mm"):
        ajuste += ["--placa-mm", str(proj["diametro_placa_mm"]),
                   "--disco-mm", str(proj["diametro_disco_mm"])]
    return [("arena: " + nome,
             montar_comando("arena", linha["caminho"], arq_motor, proj["configs"]), None),
            ("arena (ajuste): " + nome, ajuste, MOTOR_DIR)]


def tarefa_janelas(proj, linha, rodada, serie=False):
    """Medidas por placa em janelas de tempo (por hora) depois da leitura, e,
    com serie=True, a serie temporal inteira em CSV (motor/medidas_por_janela.py)."""
    nome = linha["nome"]
    args = [os.path.join(MOTOR_DIR, "medidas_por_janela.py"),
            pasta_da_filmagem(proj, rodada, nome), caminho_config(proj, nome)]
    if serie:
        args.append("--serie")
    return (("serie: " if serie else "janelas: ") + nome, args, MOTOR_DIR)


def rodada_padrao(proj, rods=None):
    """A rodada gravada por ultimo que nao e teste; se so houver teste, a ultima."""
    rods = rodadas(proj) if rods is None else list(rods)
    if not rods:
        return ""

    def quando(r):
        try:
            return os.path.getmtime(os.path.join(pasta_da_rodada(proj, r), "_rodada.json"))
        except OSError:
            return 0.0
    boas = [r for r in rods if not r.endswith("_teste")]
    return max(boas or rods, key=quando)


def tarefa_leitura(proj, linha, rodada, comando="tudo", **opcoes):
    saida = pasta_da_filmagem(proj, rodada, linha["nome"])
    return (comando + ": " + linha["nome"],
            montar_comando(comando, linha["caminho"],
                           caminho_config(proj, linha["nome"]), saida, **opcoes), None)


def tarefa_conferencia(qual, proj, rodada, nome=None):
    """teto, quadros, folha: sobre a rodada. parados e serie: sobre uma filmagem."""
    if qual == "serie":
        if not nome:
            raise Erro("falta_filmagem")
        return tarefa_janelas(proj, {"nome": nome}, rodada, serie=True)
    pasta = pasta_da_rodada(proj, rodada)
    prog = {"teto": "teto_deteccao.py", "quadros": "quadros_conferencia.py",
            "folha": "folha_recusados.py", "parados": "insetos_parados.py"}[qual]
    args = [os.path.join(MOTOR_DIR, prog)]
    if qual == "parados":
        if not nome:
            raise Erro("falta_filmagem")
        args += [os.path.join(pasta, nome), caminho_config(proj, nome)]
    else:
        args.append(pasta)
        if nome and qual != "teto":
            args.append(nome)
    return (qual + (": " + nome if nome else ""), args, MOTOR_DIR)


def rodadas(proj):
    base = proj["saida"]
    if not os.path.isdir(base):
        return []
    return sorted(d for d in os.listdir(base)
                  if os.path.exists(os.path.join(base, d, "_rodada.json")))


def arquivos_da_filmagem(proj, rodada, nome):
    pasta = pasta_da_filmagem(proj, rodada, nome)
    saida = []
    for raiz, _dirs, arqs in os.walk(pasta):
        for a in sorted(arqs):
            saida.append(os.path.join(raiz, a))
    return saida


def ler_parecer(proj, rodada, nome):
    """Linhas da aba ACEITACAO da planilha por placa: item, valor, criterio, veredito."""
    cam = os.path.join(pasta_da_filmagem(proj, rodada, nome), nome + "_por_placa.xlsx")
    if not os.path.exists(cam):
        return []
    import openpyxl
    wb = openpyxl.load_workbook(cam, read_only=True, data_only=True)
    try:
        if "ACEITACAO" not in wb.sheetnames:
            return []
        linhas = list(wb["ACEITACAO"].iter_rows(values_only=True))
    finally:
        wb.close()
    saida = []
    for r in linhas[1:]:
        if not r or r[0] is None:
            continue
        valor = r[1]
        if isinstance(valor, float):
            valor = "%.3g" % valor
        saida.append({"item": str(r[0]), "valor": "" if valor is None else str(valor),
                      "criterio": str(r[2] or ""), "veredito": str(r[3] or "")})
    return saida


def nao_localizados_da_filmagem(proj, rodada, nome):
    """Media das arenas, na leitura inteira: (insetos nao localizados por quadro, em %).

    Sai das colunas da planilha por placa da filmagem (declarados e detectados
    por quadro). Devolve None quando a filmagem nao tem leitura."""
    cam = os.path.join(pasta_da_filmagem(proj, rodada, nome), nome + "_por_placa.xlsx")
    if not os.path.exists(cam):
        return None
    import openpyxl
    wb = openpyxl.load_workbook(cam, read_only=True, data_only=True)
    try:
        if "POR_PLACA" not in wb.sheetnames:
            return None
        dados = list(wb["POR_PLACA"].iter_rows(min_row=4, values_only=True))
    finally:
        wb.close()
    if len(dados) < 2:
        return None
    cab = ["" if c is None else str(c) for c in dados[0]]
    v, p = [], []
    for r in dados[1:]:
        if r is None or all(x is None for x in r):
            continue
        reg = {c: x for c, x in zip(cab, r) if c}
        if "janela" in reg and str(reg["janela"]) != "total":
            continue
        d = colunas_derivadas(reg)
        if "nao_localizados_por_quadro" in d:
            v.append(d["nao_localizados_por_quadro"])
            p.append(d["nao_localizados_pct"])
    if not v:
        return None
    return sum(v) / len(v), sum(p) / len(p)


def _n(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def colunas_derivadas(reg):
    """Medidas que a janela calcula a partir das colunas do motor, por arena.

    nao_localizados_por_quadro = declarados - detectados por quadro (minimo 0)
    nao_localizados_pct        = o mesmo, em % dos declarados
    disco_limite_inferior      = insetos vistos sobre o disco, por quadro
    disco_limite_superior      = declarados - vistos fora do disco, por quadro
                                 (nunca abaixo do limite inferior)
    Os dois limites do disco cercam o numero real: o inferior conta so quem a
    leitura viu sobre a folha; o superior supoe que todo inseto nao localizado
    estava sobre ela. As versoes em % dividem pelos declarados. O numero de
    declarados e o do projeto: a janela nao sabe de inseto morto ou reposto.
    """
    decl, det = _n(reg.get("insetos_declarados")), _n(reg.get("insetos_detectados_por_quadro"))
    disco = _n(reg.get("insetos_em_disco_media"))
    d = {}
    if decl and det is not None:
        nl = max(0.0, decl - det)
        d["nao_localizados_por_quadro"] = round(nl, 3)
        d["nao_localizados_pct"] = round(100.0 * nl / decl, 1)
        if disco is not None:
            sup = max(disco, min(decl, decl - (det - disco)))
            d["disco_limite_inferior"] = round(disco, 3)
            d["disco_limite_superior"] = round(sup, 3)
            d["disco_limite_inferior_pct"] = round(100.0 * disco / decl, 1)
            d["disco_limite_superior_pct"] = round(100.0 * sup / decl, 1)
    return d


def grupo_da_coluna(coluna):
    for grupo, colunas in GRUPOS_MEDIDAS:
        if coluna in colunas:
            return grupo
    return None


def medicoes_da_rodada(proj, rodada, grupos=None):
    """Junta a aba POR_PLACA de todas as filmagens de uma rodada numa tabela so.

    Devolve (cabecalho, linhas). Cada linha e uma arena (e janela, se houver), com
    rodada, sessao, grupo e filmagem na frente das colunas que o motor gravou. Os
    valores do motor nao sao recalculados; as seis colunas de DERIVADAS sao
    calculadas aqui a partir deles (colunas_derivadas). `grupos` escolhe os grupos
    de GRUPOS_MEDIDAS que entram; None = todos. Coluna sem grupo entra sempre."""
    pasta = pasta_da_rodada(proj, rodada)
    if not rodada or not os.path.isdir(pasta):
        return [], []
    import openpyxl
    mapa = ler_mapa(proj)
    ordem = [l["nome"] for l in mapa]
    de = {l["nome"]: l for l in mapa}
    nomes = [n for n in ordem if os.path.isdir(os.path.join(pasta, n))]
    nomes += sorted(d for d in os.listdir(pasta)
                    if d not in nomes and os.path.isdir(os.path.join(pasta, d)))
    colunas, registros = [], []
    # a linha total de cada placa vem do motor (_por_placa.xlsx); as janelas de
    # tempo, quando calculadas, vem de _por_placa_janelas.xlsx
    for nome, cam in [(n_, os.path.join(pasta, n_, n_ + suf)) for n_ in nomes
                      for suf in ("_por_placa.xlsx", "_por_placa_janelas.xlsx")]:
        if not os.path.exists(cam):
            continue
        wb = openpyxl.load_workbook(cam, read_only=True, data_only=True)
        try:
            if "POR_PLACA" not in wb.sheetnames:
                continue
            dados = list(wb["POR_PLACA"].iter_rows(min_row=4, values_only=True))
        finally:
            wb.close()
        if len(dados) < 2:
            continue
        cab = ["" if c is None else str(c) for c in dados[0]]
        for c in cab:
            if c and c not in colunas:
                colunas.append(c)
        l = de.get(nome, {})
        for r in dados[1:]:
            if r is None or all(v is None for v in r):
                continue
            reg = {c: v for c, v in zip(cab, r) if c}
            reg.update(colunas_derivadas(reg))
            reg["_frente"] = [rodada, l.get("sessao", ""), l.get("grupo", ""), nome]
            registros.append(reg)
    frente = ["rodada", "sessao", "grupo", "filmagem"]
    if registros:
        # cada derivada entra logo depois da coluna do motor de que ela sai
        for nova, depois_de in (("nao_localizados_por_quadro", "taxa_deteccao_pct"),
                                ("nao_localizados_pct", "nao_localizados_por_quadro"),
                                ("disco_limite_inferior", "pct_insetos_em_disco"),
                                ("disco_limite_superior", "disco_limite_inferior"),
                                ("disco_limite_inferior_pct", "disco_limite_superior"),
                                ("disco_limite_superior_pct", "disco_limite_inferior_pct")):
            if any(nova in reg for reg in registros) and nova not in colunas:
                k = colunas.index(depois_de) + 1 if depois_de in colunas else len(colunas)
                colunas.insert(k, nova)
        if grupos is not None:
            grupos = set(grupos)
            colunas = [c for c in colunas
                       if grupo_da_coluna(c) is None or grupo_da_coluna(c) in grupos]
    linhas = [reg["_frente"] + [reg.get(c) for c in colunas] for reg in registros]
    return (frente + colunas if registros else []), linhas


def exportar_rodada(proj, rodada, destino=None, grupos=None):
    """Grava as medicoes da rodada num Excel de UMA aba. Devolve (caminho, n_linhas)."""
    cab, linhas = medicoes_da_rodada(proj, rodada, grupos)
    if not linhas:
        return None, 0
    import openpyxl
    destino = destino or os.path.join(pasta_da_rodada(proj, rodada),
                                      nome_seguro(rodada) + "_medicoes.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "medicoes"
    ws.append(cab)
    for r in linhas:
        ws.append(list(r))
    ws.freeze_panes = "E2"
    wb.save(destino)
    return destino, len(linhas)


# ---------------------------------------------------------------- treino
def pasta_do_conjunto(proj, conjunto):
    return os.path.join(os.path.dirname(proj["arquivo"]), "treino", nome_seguro(conjunto))


def filmagens_de_treino(linhas):
    """Filmagens que entram no treino.

    Com papel em alguma filmagem, so as de papel "treino". Sem papel em nenhuma,
    todas as em uso, como na linha de comando."""
    em_uso = [l for l in linhas if l.get("usar", True)]
    if any(l.get("papel") for l in linhas):
        return [l for l in em_uso if l.get("papel") == "treino"]
    return em_uso


def projeto_de_treino(proj, linhas):
    """Arquivo de projeto que o treino recebe.

    Sem papel em nenhuma filmagem e o proprio projeto.json. Com papel, grava ao
    lado dele projeto_treino.json, igual ao projeto mas com a tabela
    filmagens_treino.csv, que so traz as filmagens de treino: e assim que um
    video de teste ou de leitura fica fora do treino sem mudar o treino.py.
    """
    if not any(l.get("papel") for l in linhas):
        return proj["arquivo"]
    base = os.path.dirname(proj["arquivo"])
    gravar_mapa(os.path.join(base, ARQ_MAPA_TREINO),
                [dict(l, papel="") for l in filmagens_de_treino(linhas)],
                proj.get("coluna_sessao") or "sessao", proj.get("coluna_grupo") or "grupo")
    with open(proj["arquivo"], encoding="utf-8") as fh:
        dados = json.load(fh)
    dados["mapa"] = ARQ_MAPA_TREINO
    destino = os.path.join(base, ARQ_PROJETO_TREINO)
    with open(destino, "w", encoding="utf-8") as fh:
        json.dump(dados, fh, indent=2, ensure_ascii=False)
    return destino


def situacao_treino(proj, linhas, conjunto):
    """Em que passo o treino esta. `feito` diz o que ja existe em disco; `pode`
    diz que passo esta liberado (cada um pede o anterior); `falta` traz a chave
    do motivo quando o primeiro passo nao pode comecar."""
    pasta = pasta_do_conjunto(proj, conjunto)
    cand = os.path.join(pasta, "candidatos")
    feito = {
        "quadros": os.path.exists(os.path.join(pasta, "quadros.csv")),
        "marcar": os.path.exists(os.path.join(pasta, "marcacao.csv")),
        "extrair": os.path.isdir(cand) and any(a.endswith("_candidatos.npz")
                                               for a in os.listdir(cand)),
        "treinar": os.path.exists(os.path.join(pasta, "treino_RESUMO.json"))
        and os.path.exists(os.path.join(pasta, "modelo.npz")),
    }
    film = filmagens_de_treino(linhas)
    falta = None
    if not film:
        falta = "tr_sem_filmagens"
    elif any(not os.path.exists(caminho_config(proj, l["nome"])) for l in film):
        falta = "tr_sem_arenas"
    pode = {"quadros": falta is None, "marcar": feito["quadros"],
            "extrair": feito["quadros"] and feito["marcar"], "treinar": feito["extrair"],
            "congelar": feito["treinar"]}
    return {"pasta": pasta, "pagina": os.path.join(pasta, "recortes", "marcar.html"),
            "feito": feito, "pode": pode, "falta": falta,
            "filmagens": [l["nome"] for l in film], "resumo": resumo_do_treino(proj, conjunto)}


def resumo_do_treino(proj, conjunto):
    """O que o treino gravou em treino_RESUMO.json, ou None."""
    cam = os.path.join(pasta_do_conjunto(proj, conjunto), "treino_RESUMO.json")
    try:
        with open(cam, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def trazer_marcacao(proj, conjunto, arquivo):
    """Copia o marcacao.csv baixado pela pagina para a pasta do conjunto."""
    import shutil
    pasta = pasta_do_conjunto(proj, conjunto)
    if not os.path.exists(os.path.join(pasta, "quadros.csv")):
        raise Erro("erro_tr_ordem")
    destino = os.path.join(pasta, "marcacao.csv")
    if os.path.abspath(arquivo) != os.path.abspath(destino):
        shutil.copyfile(arquivo, destino)
    return destino


def tarefas_treino_em_seguida(proj, linhas, conjunto, **op):
    """Os passos 3, 4 e 5 numa fila so, para rodar sem ninguem por perto.

    Pede o que o passo 3 pede (sorteio e marcacao feitos) e o nome da versao.
    A fila tem de rodar com parar_na_falha: se a extracao falhar, o treino nao
    roda sobre candidatos antigos."""
    if not str(op.get("nome") or "").strip():
        raise Erro("erro_tr_nome")
    return [tarefa_treino("extrair", proj, linhas, conjunto, **op),
            tarefa_treino("treinar", proj, linhas, conjunto, em_fila=True, **op),
            tarefa_treino("congelar", proj, linhas, conjunto, em_fila=True, **op)]


def tarefa_treino(passo, proj, linhas, conjunto, em_fila=False, **op):
    """(titulo, args, cwd) de um passo do treino, com a trava de ordem.

    em_fila: o passo anterior esta na mesma fila, entao a trava nao olha o disco."""
    if passo not in PASSOS_TREINO:
        raise Erro("erro_comando", comando=passo)
    sit = situacao_treino(proj, linhas, conjunto)
    if passo == "quadros" and sit["falta"]:
        raise Erro("erro_" + sit["falta"])
    if not sit["pode"][passo] and not em_fila:
        raise Erro("erro_tr_ordem")
    if passo in ("quadros", "extrair"):
        # o treino le o config de cada filmagem: ele tem de levar os diametros e a
        # escala do projeto, como na leitura (config so com as arenas nao tem escala)
        for l in filmagens_de_treino(linhas):
            preparar_config(proj, l["nome"], linha=l)
    args = [TREINO, passo, projeto_de_treino(proj, linhas)]
    if passo == "congelar":
        nome = str(op.get("nome") or "").strip()
        if not nome:
            raise Erro("erro_tr_nome")
        args.append(nome)
    args += ["--conjunto", nome_seguro(conjunto)]
    if passo == "quadros":
        if str(op.get("instantes") or "").strip():
            args += ["--instantes", str(_num(op["instantes"], inteiro=True))]
        if str(op.get("semente") or "").strip():
            args += ["--semente", str(_num(op["semente"], inteiro=True))]
        if op.get("refazer"):
            args.append("--refazer")
    if passo == "treinar" and op.get("partir_de"):
        args += ["--partir-de", op["partir_de"]]
    if passo == "congelar":
        if str(op.get("corte") or "").strip():
            args += ["--corte", "%g" % _num(op["corte"])]
        if op.get("rascunho"):
            args.append("--rascunho")
        for chave, flag in (("autor", "--autor"), ("especie", "--especie"),
                            ("estagio", "--estagio"), ("limites", "--limites")):
            if str(op.get(chave) or "").strip():
                args += [flag, str(op[chave]).strip()]
    return ("treino " + passo, args, MOTOR_DIR)


def abrir_no_sistema(caminho):
    if sys.platform.startswith("win"):
        os.startfile(caminho)                                  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", caminho])
    else:
        subprocess.Popen(["xdg-open", caminho])


# ---------------------------------------------------------------- executor
class Executor:
    """Roda uma fila de tarefas (titulo, args, cwd), uma por vez, em segundo plano.

    Os avisos saem por `avisar(tipo, dado)`, chamado da thread de trabalho:
      ("inicio", titulo), ("comando", texto), ("linha", texto),
      ("fim", (titulo, codigo)), ("acabou", n_falhas)
    A janela passa uma funcao que so poe o aviso numa fila.
    """

    def __init__(self, avisar):
        self.avisar = avisar
        self._proc = None
        self._parar = False
        self._thread = None
        self.interrompido = False

    def ocupado(self):
        return self._thread is not None and self._thread.is_alive()

    def rodar(self, tarefas, parar_na_falha=False):
        if self.ocupado():
            raise Erro("erro_ocupado")
        self._parar = False
        self.interrompido = False
        self._parar_na_falha = bool(parar_na_falha)
        self._thread = threading.Thread(target=self._laco, args=(list(tarefas),),
                                        daemon=True)
        self._thread.start()

    def parar(self):
        self._parar = True
        p = self._proc
        if p is not None and p.poll() is None:
            if sys.platform.startswith("win"):
                # No Windows, terminate() encerra so o processo do motor; os
                # processos que a leitura em paralelo (-j) abriu ficariam
                # rodando sozinhos. taskkill /T derruba a arvore inteira.
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=0x08000000, timeout=30)
                except (OSError, subprocess.SubprocessError):
                    pass
            try:
                p.terminate()
            except OSError:
                pass

    def esperar(self, tempo=None):
        if self._thread is not None:
            self._thread.join(tempo)

    def _laco(self, tarefas):
        falhas = 0
        amb = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        extra = {}
        if sys.platform.startswith("win"):
            extra["creationflags"] = 0x08000000        # sem janela de console
        for titulo, args, cwd in tarefas:
            if self._parar:
                break
            self.avisar("inicio", titulo)
            self.avisar("comando", linha_de_comando(args))
            try:
                self._proc = subprocess.Popen(
                    [python_exe()] + list(args), cwd=cwd, env=amb,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", bufsize=1, **extra)
                for linha in self._proc.stdout:
                    self.avisar("linha", linha.rstrip("\n"))
                codigo = self._proc.wait()
            except OSError as exc:
                self.avisar("linha", str(exc))
                codigo = -1
            self._proc = None
            if self._parar and codigo != 0:
                # parado pelo botao Parar: nao e falha do programa
                self.interrompido = True
                self.avisar("fim", (titulo, None))
                break
            if codigo != 0:
                falhas += 1
            self.avisar("fim", (titulo, codigo))
            if codigo != 0 and getattr(self, "_parar_na_falha", False):
                break
        self.avisar("acabou", falhas)
