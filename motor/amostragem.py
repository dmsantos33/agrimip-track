# -*- coding: utf-8 -*-
"""Leitura por amostras: "a cada X min, ler Y min; cada amostra equivale a Z min".

Um lugar so para as contas que a janela do comparador, o motor (pela linha de
comando), o resumo por dia, o inseto parado e a comparacao por hora fazem
sobre a amostragem, para os cinco nunca discordarem.

Como fica gravado na _rodada.json:
    "amostragem": {"ciclo_min": 60, "ler_min": 10, "equivale_min": 60,
                   "posicao": "meio"}
ou  "amostragem": null   (leitura inteira do trecho, como ate aqui)

Como as amostras caem no trecho (de = 20, ate = 260, ciclo 60, ler 10):
    posicao "meio"  : 45-55, 105-115, 165-175, 225-235  -> 4 amostras, 40 min
    posicao "inicio": 20-30,  80-90,  140-150, 200-210  -> 4 amostras, 40 min
O padrao e o MEIO de cada ciclo. Testado sobre 24 placas de um mesmo dia (6 filmagens,
leitura inteira de 240 min contra 10 min de cada hora): no meio, a velocidade
sai com vies de -4%, o % no disco com +0,3% e a mobilidade com -0,6%; no
inicio, o % no disco sai 10% abaixo, porque a primeira amostra cai logo depois
do manuseio, quando o inseto ainda esta agitado e fora do disco.
Uma amostra que nao cabe inteira no fim do trecho entra cortada se tiver
pelo menos 10% do tamanho (mesma regra do motor, em janelas_de_leitura).

O que "equivale a Z min" faz, por tipo de variavel:
  - taxa (velocidade em mm/s, % no disco, % na parede, mobilidade, insetos
    vistos por quadro, distancia por inseto por minuto): NADA. Ja sao por
    tempo observado; a amostra e a estimativa do bloco que ela representa
  - distancia acumulada por inseto: multiplicada por Z / Y, e sai numa coluna
    propria com o sufixo _estimada
  - celulas visitadas, area percorrida, taxa de exploracao: NAO se extrapolam
    (saturam); ficam no tempo lido e o resumo avisa que nao sao comparaveis
    com leitura inteira
  - mortos, parados, fixos: contagem de individuo, nao se extrapola
"""
import json
import os


def da_rodada(pasta):
    """dict da amostragem gravada na _rodada.json da pasta, ou None."""
    cam = os.path.join(pasta, "_rodada.json") if pasta else None
    if not cam or not os.path.exists(cam):
        return None
    try:
        with open(cam, encoding="utf-8") as fh:
            j = json.load(fh)
    except Exception:
        return None
    return normalizar(j.get("amostragem"))


POSICOES = ("meio", "inicio")


def normalizar(a):
    """Devolve {'ciclo_min','ler_min','equivale_min','posicao'} ou None."""
    if not a:
        return None
    try:
        ciclo = float(a.get("ciclo_min") or 0)
        ler = float(a.get("ler_min") or 0)
        eq = float(a.get("equivale_min") or ciclo)
        pos = str(a.get("posicao") or "meio").strip().lower()
    except (TypeError, ValueError, AttributeError):
        return None
    if ciclo <= 0 or ler <= 0:
        return None
    if ler >= ciclo:
        return None            # ler o ciclo inteiro = leitura continua
    if pos not in POSICOES:
        pos = "meio"
    return {"ciclo_min": ciclo, "ler_min": ler, "equivale_min": eq, "posicao": pos}


def deslocamento(ciclo, ler, posicao="meio"):
    """Minutos entre o inicio do ciclo e o inicio da amostra."""
    if posicao == "inicio":
        return 0.0
    return max(0.0, (float(ciclo) - float(ler)) / 2.0)


def validar(de, ate, ciclo, ler, equivale):
    """Mensagem de erro (str) ou None quando os numeros fazem sentido."""
    try:
        de, ate, ciclo, ler, eq = (float(de), float(ate), float(ciclo),
                                   float(ler), float(equivale))
    except (TypeError, ValueError):
        return "Amostragem: os minutos tem de ser numeros."
    if ate <= de:
        return "O minuto final tem de ser maior que o inicial."
    if ciclo <= 0 or ler <= 0 or eq <= 0:
        return "Amostragem: ciclo, minutos lidos e equivalencia tem de ser maiores que zero."
    if ler > ciclo:
        return ("Amostragem: nao da para ler %g min a cada %g min (o lido "
                "nao pode passar do ciclo)." % (ler, ciclo))
    if ciclo > ate - de:
        return ("Amostragem: o ciclo (%g min) e maior que o trecho (%g min); "
                "caberia uma amostra so." % (ciclo, ate - de))
    return None


def janelas(de, ate, ciclo, ler, posicao="meio"):
    """[(ini_min, fim_min)] das amostras dentro de [de, ate)."""
    de, ate, ciclo, ler = float(de), float(ate), float(ciclo), float(ler)
    out = []
    a = de + deslocamento(ciclo, ler, posicao)
    while a < ate:
        b = min(ate, a + ler)
        if b - a >= 0.10 * ler:
            out.append((a, b))
        a += ciclo
    return out


def minutos_lidos(de, ate, am):
    """Minutos de video efetivamente lidos no trecho com esta amostragem."""
    if not am:
        return max(0.0, float(ate) - float(de))
    return sum(b - a for a, b in janelas(de, ate, am["ciclo_min"], am["ler_min"],
                                         am.get("posicao", "meio")))


def minutos_lidos_entre(de, ate, am, a, b):
    """Minutos lidos que caem dentro de [a, b), com as amostras ancoradas no
    inicio do trecho (de). Leitura inteira: o proprio comprimento de [a, b)
    recortado ao trecho."""
    a, b = max(float(a), float(de)), min(float(b), float(ate))
    if b <= a:
        return 0.0
    if not am:
        return b - a
    tot = 0.0
    for i, f in janelas(de, ate, am["ciclo_min"], am["ler_min"], am.get("posicao", "meio")):
        tot += max(0.0, min(f, b) - max(i, a))
    return tot


def n_amostras(de, ate, am):
    if not am:
        return 1
    return len(janelas(de, ate, am["ciclo_min"], am["ler_min"], am.get("posicao", "meio")))


def fator(am):
    """Quantas vezes a amostra vale: Z / Y. 1 na leitura inteira."""
    if not am:
        return 1.0
    return float(am["equivale_min"]) / float(am["ler_min"])


def minutos_representados(de, ate, am):
    if not am:
        return max(0.0, float(ate) - float(de))
    return n_amostras(de, ate, am) * float(am["equivale_min"])


def rotulo(am):
    """'a cada 60 min ler 10 (cada amostra = 60 min)' ou 'leitura inteira'."""
    if not am:
        return "leitura inteira"
    return "a cada %g min ler %g no %s do ciclo (cada amostra = %g min)" % (
        am["ciclo_min"], am["ler_min"], am.get("posicao", "meio"), am["equivale_min"])


def sufixo_pasta(am):
    """Entra no nome da pasta da rodada: '_10de60', ou '_10de60eq30' quando a
    equivalencia difere do ciclo. Vazio na leitura inteira."""
    if not am:
        return ""
    s = "_%gde%g" % (am["ler_min"], am["ciclo_min"])
    if am.get("posicao", "meio") == "inicio":
        s += "ini"
    if abs(float(am["equivale_min"]) - float(am["ciclo_min"])) > 1e-9:
        s += "eq%g" % am["equivale_min"]
    return s


def argumentos_motor(am):
    """Pedacos da linha de comando do agrimip_motor.py."""
    if not am:
        return []
    return ["--a-cada", "%g" % am["ciclo_min"], "--ler", "%g" % am["ler_min"],
            "--amostra-no", am.get("posicao", "meio")]


# variaveis que crescem com o tempo lido e NAO se extrapolam
NAO_EXTRAPOLAVEIS = ("celulas_visitadas", "area_percorrida_pct",
                     "taxa_exploracao_pct", "areas_exploradas")
# variaveis acumuladas que se extrapolam linearmente (ganham _estimada)
EXTRAPOLAVEIS = ("distancia_por_inseto_mm",)
