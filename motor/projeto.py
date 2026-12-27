# -*- coding: utf-8 -*-
"""
projeto.py  -  o projeto do AGRIMIP Track.

Um PROJETO amarra num lugar so tudo que muda de um ensaio para outro e que NAO
e algoritmo: a pasta dos configs, o modelo de deteccao, a tabela das
filmagens, o trecho padrao de leitura, a pasta de saida e o tamanho da arena.
O motor e um so; o que troca e o projeto.

O projeto e um arquivo `projeto.json`. Caminho relativo dentro dele vale a
partir da pasta onde o proprio arquivo esta, entao a pasta do projeto pode ser
copiada inteira para outro computador.

    {
      "nome": "meu_ensaio",
      "titulo": "Ensaio de disco foliar, 12 arenas",
      "configs": "configs",
      "mapa": "filmagens.csv",
      "modelo": "modelos/dcitri-disco-clf-1.npz",
      "saida": "leituras",
      "coluna_sessao": "sessao",
      "coluna_grupo": "grupo",
      "formato_sessao": "Sessao {n}",
      "ordem_grupos": ["Testemunha"],
      "trecho_de_min": 20, "trecho_ate_min": 260, "cena_inicial_min": 10,
      "n_esperado": 5, "n_arenas": 12,
      "diametro_placa_mm": 60.0, "diametro_disco_mm": 20.0, "escala_por": "disco"
    }

A tabela das filmagens (`mapa`) e um CSV com ; ou , e uma linha por filmagem.
Colunas obrigatorias: `nome` e `caminho`. Opcionais: `usar` (S ou N), a coluna
da sessao e a coluna do grupo, com os nomes que o projeto declarar, e `modelo`
(modelo proprio da filmagem; vazia, vale o modelo do projeto).

Como a separacao entre projetos e garantida:
  - cada config gerado para um projeto leva o nome dele no bloco auditoria;
  - a _rodada.json de toda rodada leva o projeto, a pasta dos configs e a
    tabela das filmagens que ela usou;
  - os pos-processamentos leem a pasta dos configs DA _rodada.json, e nao de
    uma constante, entao uma rodada nunca e resumida com config de outro
    projeto;
  - conferir_projeto() para o programa se o config de uma filmagem for de
    outro projeto que nao o da rodada.
"""
import csv
import json
import os

VERSAO = "1.0.0"
ARQUIVO = "projeto.json"

PADROES = {
    "nome": "",
    "titulo": "",
    "configs": "configs",
    "mapa": "filmagens.csv",
    "modelo": "",
    "saida": "leituras",
    "coluna_sessao": "sessao",
    "coluna_grupo": "grupo",
    "formato_sessao": "Sessao {n}",
    "ordem_grupos": [],
    "trecho_de_min": None,
    "trecho_ate_min": None,
    "cena_inicial_min": 10,
    "n_esperado": None,
    "n_arenas": None,
    "diametro_placa_mm": None,
    "diametro_disco_mm": None,
    "escala_por": "disco",
    "alcance_mapa_mm": None,      # meia largura da grade dos mapas de calor
}
_CAMINHOS = ("configs", "mapa", "modelo", "saida")

# Projeto em uso pelos programas que trabalham sobre UMA rodada. Preenchido
# por usar_rodada(); vazio ate la.
PROJETO = dict(PADROES)
CFG_DIR = ""
MAPA_PADRAO = ""


def _abs(base, cam):
    if not cam:
        return cam
    cam = str(cam)
    if os.path.isabs(cam) or (len(cam) > 1 and cam[1] == ":"):
        return cam
    return os.path.normpath(os.path.join(base, cam.replace("\\", "/")))


def carregar(caminho):
    """Projeto como dict. Aceita o arquivo projeto.json ou a pasta dele."""
    if os.path.isdir(caminho):
        caminho = os.path.join(caminho, ARQUIVO)
    if not os.path.exists(caminho):
        raise FileNotFoundError("projeto nao encontrado: %s" % caminho)
    with open(caminho, encoding="utf-8") as fh:
        dados = json.load(fh)
    p = dict(PADROES)
    p.update({k: v for k, v in dados.items() if not str(k).startswith("_")})
    base = os.path.dirname(os.path.abspath(caminho))
    for k in _CAMINHOS:
        p[k] = _abs(base, p.get(k))
    if not p.get("nome"):
        p["nome"] = os.path.basename(base)
    p["arquivo"] = os.path.abspath(caminho)
    return p


def _achar_projeto(pasta):
    """projeto.json na pasta ou em ate tres niveis acima dela."""
    atual = os.path.abspath(pasta)
    for _ in range(4):
        cam = os.path.join(atual, ARQUIVO)
        if os.path.exists(cam):
            return cam
        acima = os.path.dirname(atual)
        if acima == atual:
            break
        atual = acima
    return None


def rotulo_sessao(projeto, n):
    """Texto da sessao n, no formato que o projeto declarar."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n)
    return str(projeto.get("formato_sessao") or PADROES["formato_sessao"]).format(n=n)


def ler_mapa(caminho, projeto=None):
    """Linhas da tabela das filmagens como dicionarios.

    Toda linha sai com `usar` (True ou False), `gravacao` (texto) e, quando a
    tabela tem as colunas declaradas no projeto, `sessao` (inteiro) e `grupo`.
    As colunas originais continuam na linha, com o nome que tem no arquivo.
    """
    projeto = projeto or PROJETO
    if not caminho or not os.path.exists(caminho):
        raise SystemExit("tabela das filmagens nao encontrada: %s" % caminho)
    with open(caminho, encoding="utf-8-sig", newline="") as fh:
        texto = fh.read()
    sep = ";" if texto.count(";") >= texto.count(",") else ","
    linhas = list(csv.DictReader(texto.splitlines(), delimiter=sep))
    falta = {"nome", "caminho"} - set(linhas[0].keys() if linhas else [])
    if falta:
        raise SystemExit("tabela das filmagens sem as colunas %s: %s"
                         % (sorted(falta), caminho))
    col_s = projeto.get("coluna_sessao") or PADROES["coluna_sessao"]
    col_g = projeto.get("coluna_grupo") or PADROES["coluna_grupo"]
    vistos = set()
    for i, r in enumerate(linhas, 2):
        nome = str(r.get("nome") or "").strip()
        if not nome:
            raise SystemExit("tabela das filmagens: linha %d sem nome (%s)" % (i, caminho))
        if nome in vistos:
            raise SystemExit("tabela das filmagens: nome repetido '%s' na linha %d (%s)"
                             % (nome, i, caminho))
        vistos.add(nome)
        r["nome"] = nome
        r["usar"] = str(r.get("usar", "S") or "S").strip().upper() != "N"
        r["gravacao"] = r.get("gravacao", "") or ""
        if col_s in r and str(r[col_s]).strip() != "":
            r["sessao"] = int(str(r[col_s]).strip())
        if col_g in r:
            r["grupo"] = str(r[col_g]).strip()
    return linhas


def ler_rodada(pasta_rodada):
    """_rodada.json da pasta (ou {} se nao houver)."""
    cam = os.path.join(pasta_rodada, "_rodada.json")
    if os.path.exists(cam):
        try:
            with open(cam, encoding="utf-8") as fh:
                return json.load(fh) or {}
        except Exception:
            return {}
    return {}


def da_rodada(pasta_rodada):
    """(projeto, pasta_configs, caminho_da_tabela) que a rodada usou.

    Ordem de procura: o que a _rodada.json gravou; se o caminho gravado nao
    existe nesta maquina (rodada vinda de outro computador), o do projeto; por
    fim, a subpasta `configs` da propria rodada. Sem pasta de configs, para.
    """
    rod = ler_rodada(pasta_rodada)
    cam_proj = rod.get("projeto")
    if not (cam_proj and os.path.exists(str(cam_proj))):
        cam_proj = _achar_projeto(pasta_rodada)
    if cam_proj:
        p = carregar(cam_proj)
    else:
        p = dict(PADROES)
        p["nome"] = str(rod.get("perfil") or rod.get("nome_projeto") or "")
        for k in _CAMINHOS:
            p[k] = ""
    cfg_dir = ""
    for cand in (rod.get("configs"), p.get("configs"),
                 os.path.join(pasta_rodada, "configs")):
        if cand and os.path.isdir(str(cand)):
            cfg_dir = str(cand)
            break
    if not cfg_dir:
        raise SystemExit(
            "!! Nao achei a pasta dos configs da rodada %s. Procurei na "
            "_rodada.json, no projeto.json e na subpasta configs." % pasta_rodada)
    mapa = ""
    for cand in (rod.get("mapa"), p.get("mapa")):
        if cand and os.path.exists(str(cand)):
            mapa = str(cand)
            break
    return p, cfg_dir, mapa


def projeto_do_config(cfg):
    """Nome do projeto gravado no config, ou "" se o config nao tem a marca."""
    aud = cfg.get("auditoria") or {}
    return str(aud.get("projeto") or aud.get("perfil") or "")


def conferir_projeto(cfg, nome_filmagem, projeto_esperado):
    """Para o programa se o config e de outro projeto. E a trava que impede
    resumir uma rodada com config de outro ensaio. Config sem a marca passa:
    nao ha como saber de onde veio."""
    tem = projeto_do_config(cfg)
    if tem and projeto_esperado and tem != projeto_esperado:
        raise SystemExit(
            "!! PROJETO TROCADO: o config de %s e do projeto '%s', mas a rodada e "
            "do projeto '%s'. Nada foi escrito. Confira a pasta dos configs."
            % (nome_filmagem, tem, projeto_esperado))


def pasta_da_filmagem(pasta_saida, r, projeto=None):
    """Onde a leitura desta filmagem esta: <rodada>/<nome> ou
    <rodada>/<sessao>/<nome>. None se nao foi lida."""
    projeto = projeto or PROJETO
    cands = [os.path.join(pasta_saida, r["nome"])]
    if r.get("sessao") is not None:
        cands.append(os.path.join(pasta_saida, rotulo_sessao(projeto, r["sessao"]),
                                  r["nome"]))
    for cand in cands:
        if os.path.exists(os.path.join(cand, r["nome"] + "_trajetorias.csv")):
            return cand
    return None


def usar_rodada(pasta):
    """Aponta este modulo para o projeto da rodada. Chamado pelos programas
    que trabalham sobre uma rodada ja lida."""
    global PROJETO, CFG_DIR, MAPA_PADRAO
    PROJETO, CFG_DIR, MAPA_PADRAO = da_rodada(pasta)
    print("projeto da rodada: %s   configs: %s" % (PROJETO.get("nome") or "(sem nome)", CFG_DIR))
    return PROJETO


def resumo(p):
    """Uma linha por chave, para o registro das janelas."""
    modelo = p.get("modelo") or ""
    return ("projeto %s: %s\n  configs: %s\n  tabela: %s\n  modelo: %s%s\n  saida: %s\n"
            "  trecho padrao: %s a %s min, cena inicial %s min; %s arenas de %s mm, "
            "%s insetos por arena"
            % (p.get("nome"), p.get("titulo"), p.get("configs"), p.get("mapa"), modelo,
               "" if (not modelo or os.path.exists(modelo)) else "  (AINDA NAO EXISTE)",
               p.get("saida"), p.get("trecho_de_min"), p.get("trecho_ate_min"),
               p.get("cena_inicial_min"), p.get("n_arenas"), p.get("diametro_placa_mm"),
               p.get("n_esperado")))
