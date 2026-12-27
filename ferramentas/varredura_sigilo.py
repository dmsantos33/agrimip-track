#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
varredura_sigilo.py

Trava de publicacao do AGRIMIP Track. Procura termos vetados em uma pasta,
no NOME dos arquivos e no CONTEUDO, e ABORTA com codigo 1 nomeando arquivo e
linha de cada ocorrencia. Com codigo 0, nada foi achado.

A lista de termos NAO fica dentro do pacote publico: ela mesma revela o que
se quer omitir. Passe o caminho dela por argumento.

Uso:
  python varredura_sigilo.py <pasta_a_publicar> <arquivo_de_termos.txt>

Arquivo de termos: um termo por linha, sem diferenca de maiusculas. Linha que
comeca com # e comentario. Termo terminado em * casa como prefixo
(ex.: abc* casa abc, abcd, abc50). Sem *, o termo casa como palavra inteira.
Termo iniciado por ~ so e procurado em nome de arquivo (para siglas curtas
que dariam falso positivo dentro do codigo).
"""
import os
import re
import sys
import unicodedata
import zipfile

TEXTO = {".py", ".md", ".txt", ".csv", ".yaml", ".yml", ".json", ".bat", ".r",
         ".html", ".ini", ".cfg", ".toml", ".spec", ".ps1", ".tsv", ".log"}
PULAR_PASTAS = {"__pycache__", ".git", ".venv", "build", "dist"}
LIMITE_BINARIO = 50 * 1024 * 1024


def sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s)
                   if not unicodedata.combining(c)).lower()


def ler_termos(caminho):
    conteudo, so_nome = [], []
    with open(caminho, encoding="utf-8") as f:
        for linha in f:
            t = linha.strip()
            if not t or t.startswith("#"):
                continue
            alvo = conteudo
            if t.startswith("~"):
                alvo, t = so_nome, t[1:]
            t = sem_acento(t)
            if t.endswith("*"):
                padrao = r"(?<![a-z0-9])" + re.escape(t[:-1]) + r"[a-z0-9]*"
            else:
                padrao = r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])"
            alvo.append((t, re.compile(padrao)))
    return conteudo, so_nome


def casar(texto, termos):
    texto = sem_acento(texto)
    return [t for t, p in termos if p.search(texto)]


def varrer_texto(caminho, termos, achados, rotulo=None):
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            for n, linha in enumerate(f, 1):
                for t in casar(linha, termos):
                    achados.append((rotulo or caminho, n, t, linha.strip()[:100]))
    except OSError as e:
        achados.append((rotulo or caminho, 0, "NAO FOI POSSIVEL LER", str(e)))


def varrer_binario(caminho, termos, achados):
    """Procura os termos de 4 letras ou mais nos bytes (nomes guardados dentro
    de modelos, planilhas e imagens) e nos nomes internos de arquivos zip."""
    if os.path.getsize(caminho) > LIMITE_BINARIO:
        return
    longos = [(t, p) for t, p in termos if len(t.rstrip("*")) >= 4]
    try:
        with open(caminho, "rb") as f:
            bruto = f.read().decode("latin-1")
        for t in casar(bruto, longos):
            achados.append((caminho, 0, t, "dentro do arquivo binario"))
        if zipfile.is_zipfile(caminho):
            with zipfile.ZipFile(caminho) as z:
                for nome in z.namelist():
                    for t in casar(nome, termos):
                        achados.append((caminho, 0, t, "nome interno: " + nome))
    except OSError as e:
        achados.append((caminho, 0, "NAO FOI POSSIVEL LER", str(e)))


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    pasta, arq_termos = argv[1], argv[2]
    if not os.path.isdir(pasta):
        print("ABORTADO: pasta nao encontrada: " + pasta)
        return 2
    conteudo, so_nome = ler_termos(arq_termos)
    if not conteudo and not so_nome:
        print("ABORTADO: a lista de termos esta vazia: " + arq_termos)
        return 2
    achados, n_arq = [], 0
    for raiz, pastas, arquivos in os.walk(pasta):
        pastas[:] = [p for p in pastas if p not in PULAR_PASTAS]
        for nome in pastas + arquivos:
            for t in casar(nome, conteudo + so_nome):
                achados.append((os.path.join(raiz, nome), 0, t, "no NOME"))
        for nome in arquivos:
            caminho = os.path.join(raiz, nome)
            if os.path.abspath(caminho) == os.path.abspath(arq_termos):
                continue
            n_arq += 1
            if os.path.splitext(nome)[1].lower() in TEXTO:
                varrer_texto(caminho, conteudo, achados)
            else:
                varrer_binario(caminho, conteudo, achados)
    print("Arquivos conferidos: %d | termos: %d (+%d so em nome)"
          % (n_arq, len(conteudo), len(so_nome)))
    if achados:
        print("ABORTADO: %d ocorrencia(s) de termo vetado." % len(achados))
        for caminho, n, t, trecho in achados:
            onde = ("linha %d" % n) if n else "arquivo"
            print("  %s | %s | termo '%s' | %s" % (caminho, onde, t, trecho))
        return 1
    print("OK: nenhum termo vetado encontrado.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
