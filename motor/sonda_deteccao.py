# -*- coding: utf-8 -*-
"""
sonda_deteccao.py  -  aviso de nome.

O parecer de aceitacao do motor 6.3.0 manda rodar "sonda_deteccao.py" quando a
leitura reprova. Esse programa nao foi publicado com o pacote: o papel dele e
feito por teto_deteccao.py (tela Conferir, botao Teto), que mede quantos
insetos chegam a virar candidato e separa falta de deteccao de excesso, e por
quadros_conferencia.py (botao Quadros), que mostra o que foi aceito e o que foi
recusado. Este arquivo existe so para a mensagem do motor nao apontar para o
vazio; o motor nao foi alterado para nao mudar a versao citada.
"""
import sys

if __name__ == "__main__":
    print(__doc__)
    print("Use: python teto_deteccao.py PASTA_DA_RODADA")
    sys.exit(0)
