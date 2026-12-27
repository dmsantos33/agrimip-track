#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
agrimip_motor.py

Motor de analise do AGRIMIP Track: comportamento de insetos a partir de videos
ja gravados.
Feito para arquivos longos: o video nunca e carregado na memoria, a leitura e
por streaming e as trajetorias sao gravadas de forma incremental em CSV.

Novidades da versao 2, voltadas ao ensaio de disco foliar:
  - deteccao "blackhat" (realce morfologico de objetos escuros pequenos), que
    NAO depende do inseto se mover. E o modo correto para inseto quase imovel,
    onde a subtracao de fundo falha.
  - varias arenas (placas de Petri) analisadas numa unica passagem de leitura,
    cada uma com suas proprias zonas.
  - subamostragem temporal com cv2.grab(), que pula o custo de decodificar os
    quadros descartados. Um video de 6 h analisado a 1 quadro por segundo cai
    de 648.000 para 21.600 quadros efetivos.
  - rastreamento em paralelo por blocos de tempo (-j N), com costura de IDs.
  - deteccao automatica das placas e dos discos foliares verdes, com a
    configuracao ja escrita em arquivo.

Subcomandos
-----------
  info        metadados do video
  arena       detecta placas e discos verdes e escreve um config inicial
  fundo       estima a imagem de fundo (apenas no metodo "fundo")
  rastrear    detecta e rastreia, gera trajetorias.csv
  metricas    le trajetorias.csv e gera as metricas + planilha Excel
  conferir    gera um video curto anotado para conferencia visual
  tudo        rastrear + metricas

Parte do AGRIMIP Track. Grupo AGRIMIP, UNESP/FCA.
Licenca: a definir (ver README.md).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

VERSAO = "6.3.0"   # versao do pacote; ver VERSOES.md

try:
    import cv2
except ImportError:  # pragma: no cover
    sys.exit("OpenCV nao encontrado. Instale com: pip install opencv-python")

try:
    from scipy.optimize import linear_sum_assignment
except ImportError:  # pragma: no cover
    sys.exit("SciPy nao encontrado. Instale com: pip install scipy")


# ---------------------------------------------------------------------------
# Configuracao
# ---------------------------------------------------------------------------

CONFIG_PADRAO: Dict = {
    # ---- calibracao e recorte -------------------------------------------
    "mm_por_pixel": None,
    # diametro real da arena, usado para calibrar a escala. Muda de montagem
    # para montagem: 150 mm na montagem de 4 placas, 60 mm na de 20 placas, menor
    # ainda no de 12 arenas. Por isso NAO tem padrao: um numero de fabrica aqui
    # e herdado calado por quem nunca mexeu no campo, e foi assim que 150 mm
    # sobreviveu a cinco leituras completas de um ensaio de placas de 60 mm.
    # Sem ele preenchido nao ha escala, e validar_config cobra o preenchimento.
    "diametro_placa_mm": None,
    # De que circulo sai a escala. "placa" serve quando a parede da placa e
    # visivel. "disco" serve quando ela nao e: em placa transparente pequena
    # sobre papel branco, o interior e o exterior tem o mesmo brilho e nao ha
    # borda para detectar. O disco foliar, ao contrario, e sempre nitido, e o
    # vazador tem diametro conhecido.
    "calibrar_escala_por": "placa",
    "diametro_disco_mm": None,        # None = resultados em pixels
    # Calcula mm_por_pixel a partir do diametro declarado quando o campo
    # mm_por_pixel esta vazio: diametro / (2 x raio medio marcado), o raio da
    # placa ou o do disco conforme calibrar_escala_por. DESLIGADO por padrao,
    # para um config antigo com a escala vazia continuar lendo como lia. O
    # config de partida liga. Se estiver ligado e faltar o diametro ou o
    # circulo, o programa para e diz o que falta, em vez de ler em pixel.
    "escala_automatica": False,
    "escala": 1.0,               # reduz a resolucao antes de processar
    "quadro_inicial": 0,
    "quadro_final": None,
    "passo": 1,                  # analisa 1 quadro a cada N
    "intervalo_s": None,         # se preenchido, calcula "passo" a partir do fps
    "fps_analise": None,         # alternativa: quantos quadros por segundo analisar
                                 # (tem prioridade sobre intervalo_s)

    # ---- deteccao --------------------------------------------------------
    "metodo_deteccao": "blackhat",  # "blackhat" (inseto quase imovel) ou "fundo"
    "inseto_escuro": True,
    "blackhat_kernel": 13,       # deve ser maior que o inseto e menor que a zona
    "limiar": 18,                # no blackhat, use valor fixo (12 a 30)
    "area_min_px": 10,
    "area_max_px": 200,
    "extensao_min": 0.35,
    # Tamanhos em milimetros. Quando mm_por_pixel e conhecido, estes valores
    # mandam e os equivalentes em pixel sao recalculados por filmagem.
    "usar_escala_mm": True,
    "area_min_mm2": 1.8,
    "area_max_mm2": 20.0,
    # Teto e piso da peneira grossa que roda ANTES do classificador. Ficam em
    # None de proposito: sem eles o motor se comporta exatamente como antes,
    # com a janela alargada (area_min * 0,35 a area_max * 3). Declarar os dois
    # no config fecha a janela. Ver o bloco em detectar_blobs.
    "area_clf_min_mm2": None,
    "area_clf_max_mm2": None,
    # Intervalo entre os dois quadros comparados para medir deslocamento.
    # Zero mantem o comportamento antigo, que e quadro a quadro.
    "intervalo_passo_s": 0.0,
    # Acima deste deslocamento num intervalo, conta como movimento de verdade
    # (alimenta prop_intervalos_moveis).
    "limiar_movimento_mm": 1.0,
    "blackhat_kernel_mm": 4.0,
    "desloc_min_mm": 0.47,
    "dist_max_mm": 14.0,
    "abertura": 2,
    "margem_px": 10,             # encolhe a mascara da arena, para nao detectar
                                 # a borda da placa nem o corte do quadro
    "n_esperado": None,          # numero de insetos por arena

    # ---- deteccao robusta (ligada por padrao) ----------------------------
    # Limiar tirado do contraste de cada arena, em vez de um numero unico para
    # a bancada inteira. Resolve a placa em que so metade do circulo tinha
    # deteccao porque a outra metade estava na sombra.
    "limiar_por_arena": True,
    "limiar_k": 3.0,             # quantos desvios robustos acima da mediana
    # Cena permanente por mediana temporal. Cisco, gota e borda de disco ficam
    # parados e entram na mediana; inseto nao entra, porque passa por cada pixel
    # uma fracao pequena do tempo. Um blob que coincide com a mediana e
    # marcado como fixo e nao vira trilha.
    "usar_fundo_estatico": True,
    "estatico_n_amostras": 120,
    "estatico_k": 2.5,           # quantos desvios de ruido para nao ser fixo
    # Cena INICIAL: mediana dos primeiros minutos da filmagem, quando os insetos
    # acabaram de ser soltos e ainda andam. Serve para separar duas coisas que a
    # cena permanente do trecho lido mistura: sujeira e marca da placa (existem
    # desde o inicio) e INSETO QUE PAROU (nao existia no inicio). Objeto
    # permanente presente nas duas cenas continua "fixo" e fora da conta; objeto
    # que so existe no trecho e que o classificador aceita como inseto vira
    # "imovel", conta como inseto visto (no disco, junto a parede) e entra no
    # pareamento com deslocamento zero. Sem isto, psilideo alimentando no disco
    # e inseto derrubado pelo produto somem de todas as metricas, e a
    # ocupacao do disco sai subestimada justamente nos tratados.
    # Zero desliga (comportamento antigo). Fica DESLIGADO por padrao para nao
    # mudar em silencio leituras ja validadas; a leitura comparativa liga com 10.
    "cena_inicio_min": 0.0,
    # Aceita ate n_esperado candidatos por quadro, ordenados por evidencia.
    # Permite limiar generoso sem encher a placa de falso positivo.
    "limitar_ao_n": True,
    # Com limitar_ao_n ligado, os candidatos que sobram do corte sao gravados
    # com id -1 e status "descartado", e viram as colunas
    # candidatos_brutos_por_quadro e razao_candidatos_declarado na tabela por
    # placa. Sem isso a taxa de deteccao e contada depois do corte e nunca
    # denuncia super-deteccao.
    # ---- correcoes provadas no extrator de amostras v2 (07/09/2026) ------
    # As tres ficam DESLIGADAS por padrao, porque ligar por padrao mudaria em
    # silencio o resultado de leituras ja validadas.
    # Quem liga e o config da filmagem.
    #
    # 1. Mascara em FRACAO DO RAIO, e nao em pixels. Um margem_px fixo da
    #    margem fisica diferente em cada enquadramento: 10 px sao 2,9 mm a
    #    0,29 mm/px e 4,6 mm a 0,46 mm/px, ou seja, a mesma bancada filmada em
    #    720p perde quase o dobro de anel junto a parede. A 0,985 do raio a
    #    zona da parede entra: nas 40 filmagens do acervo ela concentrava 32%
    #    dos candidatos e 21% dos insetos aceitos. Quem recusa a borda da placa
    #    passa a ser o classificador, nao a mascara.
    #    None = usa margem_px (comportamento antigo).
    "margem_frac_raio": None,
    # 2. A estatistica de ruido de cada regiao medida SEM a faixa de +-N mm em
    #    volta da borda do disco. A borda do disco e o contorno mais forte da
    #    imagem: incluida na conta, ela levanta o percentil 99,5 de dentro do
    #    disco para o dobro (ate 2,97x em filmagem real) e apaga o inseto
    #    pousado sobre a folha. A DETECCAO continua cobrindo a borda; o que
    #    muda e so de onde sai o numero que vira limiar.
    #    Zero = comportamento antigo.
    "limiar_anel_disco_mm": 0.0,
    # 3. Piso do limiar do blackhat. Baixo de proposito, porque quem separa
    #    inseto de ruido passa a ser o classificador; o piso so tira o ruido
    #    mais grosseiro. None = piso antigo de 3.
    "limiar_piso": None,
    # 4. (v6, 01/10/2026) Piso e k SO PARA DENTRO DO DISCO. A verdade de campo
    #    das 32 filmagens mostrou que o disco e a zona fraca (recall 28 a 36%
    #    no miolo contra 82% no chao; precisao 40 a 46% contra 89%). O limiar
    #    de dentro do disco ja e medido em separado, mas usava o mesmo piso e
    #    o mesmo k do chao. None = usa limiar_piso / limiar_k (comportamento
    #    identico ao anterior).
    "limiar_piso_disco": None,
    "limiar_k_disco": None,

    # ---- classificador de blob (opcional) --------------------------------
    # Modelo treinado em recortes rotulados a olho, que julga cada candidato
    # do blackhat como inseto ou ruido. Roda so com numpy e OpenCV. Com ele
    # desligado o motor se comporta como antes: quem corta e area, extensao e
    # o n_esperado.
    "usar_classificador": False,
    "classificador_npz": None,       # caminho do classificador_inseto.npz
    "classificador_corte": 0.5,      # probabilidade minima para aceitar
    "classificador_recorte_mm": 9.0, # lado fisico do recorte, reamostrado 28x28
    # Interrompe a leitura quando o config se contradiz (ver validar_config).
    "parar_se_config_incoerente": False,
    # Placa cujas deteccoes percorreram menos que esta fracao da propria placa
    # nao foi rastreada: e um objeto quase parado, e nao deve entrar na analise.
    # Medido em filmagens de validacao: placas rastreadas de verdade percorreram de
    # 18 a 37% da placa; placas com cisco parado percorreram menos de 1%.
    "area_percorrida_min_pct": 5.0,

    # ---- fundo (apenas metodo "fundo") -----------------------------------
    "fundo_n_amostras": 60,
    "fundo_metodo": "percentil",
    "fundo_percentil": 92,

    # ---- rastreamento ----------------------------------------------------
    "dist_max_px": 25,
    "memoria_quadros": 10,

    # ---- v6 (25/09/2026): alavancas B3, B4 e B5 do estudo de deteccao ------
    # Todas desligadas por padrao: sem elas o motor faz EXATAMENTE o que fazia.
    # B3a. Teto do crescimento da tolerancia de re-pareamento de uma trilha
    # perdida. Hoje tol = dist_max x (1 + 0,5 x perdida): 14 mm no quadro
    # seguinte, 84 mm depois de 10 falhas (maior que a placa de 60 mm), e a
    # trilha perdida rouba qualquer blob da placa. 2.0 limita a 28 mm. None
    # mantem o crescimento sem teto.
    "tol_max_fator": None,
    # B3c. Se True (comportamento antigo), uma trilha "perdido" ocupa uma das
    # n_esperado vagas e, com as vagas cheias, um blob aceito e descartado em
    # silencio (nem entra no CSV). Se False, so trilha vista neste quadro
    # ocupa vaga; a perdida continua existindo para ser retomada, mas nao
    # bloqueia deteccao real.
    "vaga_conta_perdidas": True,
    # B4a. Casamento de brilho e piso da cena inicial calculados POR REGIAO
    # (dentro e fora do disco) em vez de um escalar da arena inteira, que e
    # dominado pelo papel branco. A folha escurece e muda de tom ao longo das
    # horas de um jeito diferente do papel; com o escalar unico, qualquer
    # ponto escuro sobre o disco difere da cena inicial mais que o piso e vira
    # "inseto imovel" (marca de folha aceita como inseto, verdade de campo
    # 14/09/2026, item 3).
    "cena_inicial_por_regiao": False,
    # B4b. Para decidir "imovel", usar a diferenca COM SINAL para a cena
    # inicial: inseto escuro que chegou deixa o pixel MAIS ESCURO que a cena
    # inicial; marca de folha que ja estava la fica igual ou mais clara. O piso
    # continua vindo da diferenca absoluta (senao a metade de zeros achata o
    # sigma). Nao apaga inseto parado real, que e o desfecho do ensaio.
    "imovel_dif_com_sinal": False,
    # B5. Suaviza o limiar por arena no tempo (media movel exponencial sobre
    # N quadros efetivos, por regiao). 0 = recalcular do zero a cada quadro,
    # como hoje, que faz a aceitacao piscar por flutuacao da mediana + 3 MAD.
    "limiar_suavizar_quadros": 0,

    # ---- frentes de deteccao (06/10/2026), todas desligadas por padrao -----
    # Medidas na verdade de campo das 32 filmagens (1.118 pares marcados): o
    # chao esta resolvido (recall 0,93) e o disco e a zona fraca (recall 0,32).
    # Cada chave abaixo ataca uma causa de inseto perdido; nenhuma muda a
    # leitura quando esta em None/0, entao o config v6_c60_p16_d10 continua
    # dando o que deu.
    # F3. Objeto fixo com cara de inseto: 12% dos perdidos sao inseto parado
    # desde o inicio da filmagem (coincide com a cena do trecho E com a cena
    # inicial) e saem como "fixo". Com um numero aqui, o blob fixo cuja
    # probabilidade no classificador e >= esse numero vira "imovel" e entra na
    # trilha. Usa-se um corte mais alto que o classificador_corte de proposito:
    # a persistencia de posicao deixa de proteger contra marca de folha.
    "fixo_checa_classificador": None,
    # F2. Detector do disco: o inseto escuro sobre a folha escura tem pouco
    # contraste e o blackhat da placa inteira nao o forma (42% dos perdidos,
    # quase todos no disco). Com disco_clahe_clip > 0, o recorte passa por
    # equalizacao local (CLAHE, blocos de disco_clahe_bloco_mm) ANTES do
    # blackhat usado so dentro do disco; com blackhat_kernel_disco_mm > 0, o
    # blackhat de dentro do disco usa esse kernel (menor que o da placa). O
    # limiar continua saindo da propria regiao (mediana + k MAD), e as medidas
    # do classificador continuam vindo do realce da placa, para o modelo
    # enxergar o que viu no treino.
    "disco_clahe_clip": 0.0,
    "disco_clahe_bloco_mm": 6.0,
    "blackhat_kernel_disco_mm": 0.0,
    # F5. Resgate local da trilha perdida: 22% dos perdidos tem trilha ativa a
    # menos de 4 mm mas nenhum candidato no quadro (o blob sumiu por pouco no
    # limiar). Com resgate_perdida_fator entre 0 e 1, numa janela de
    # resgate_raio_mm em volta de cada trilha que nao foi vista neste quadro o
    # limiar da regiao e multiplicado por esse fator. So ali; o resto da placa
    # nao muda, e o candidato resgatado ainda passa pelo classificador.
    "resgate_perdida_fator": 0.0,
    "resgate_raio_mm": 3.0,
    # F1b. Corte do classificador proprio de dentro do disco (None = o mesmo
    # classificador_corte na placa toda).
    "classificador_corte_disco": None,

    # ---- metricas --------------------------------------------------------
    "suavizacao": 3,
    "vel_imovel": 0.5,           # mm/s (ou px/s)
    "tempo_knockdown_s": 600.0,  # imovel por este tempo continuo = imobilizado
    "desloc_min_px": 1.5,        # deslocamento abaixo disso conta como ruido
    "tempo_congelado_s": 30.0,   # parada continua acima disso conta como evento
                                 # de imobilidade ("frozen event")
    "grade_exploracao": 7,
    # amostragem para calibracao e medida de ruido
    "amostra_seg_por_hora": 120.0,
    "amostra_seg_por_bloco": 10.0,
    "travar_n": False,
    "janela_curva_min": 5.0,       # arena dividida em grade N por N para medir
                                 # a taxa de exploracao
    "janela_min": 60.0,          # tamanho da janela de tempo dos resultados
                                 # parciais, em minutos (0 desliga)
    "janelar_acima_de_min": 60.0,
    "janelas_personalizadas": None,
    # leitura intermitente: le "ler_min" e pula "pular_min", repetindo dentro do
    # trecho escolhido. Zero em qualquer um dos dois significa ler tudo.
    "ler_min": 0.0,
    "pular_min": 0.0,
    # deslocamento do inicio da primeira amostra em relacao ao inicio do trecho
    # (min). A janela do comparador poe a amostra no MEIO de cada ciclo:
    # (ciclo - ler) / 2. Zero = amostra no comeco do ciclo
    "amostra_deslocamento_min": 0.0,
    # modo calibracao: N janelas de M minutos igualmente espacadas no trecho,
    # a primeira comecando no inicio e a ultima terminando no fim. Serve para
    # conferir o motor numa filmagem longa sem processar as 6 h. Tres janelas,
    # e nao uma: nas primeiras horas o inseto ainda explora a arena e no fim ja
    # assentou, e a luz da bancada deriva ao longo da exposicao; calibrar so no
    # comeco ajusta o motor para a hora de maior movimento e esconde a deriva
    # justamente na fase em que a permanencia no disco e medida.
    # Zero desliga. Tem prioridade sobre ler_min/pular_min.
    "janelas_calibracao": 0,
    "janela_calibracao_min": 10.0,
    # mapa de calor no padrao de publicacao
    "mapa_celula_mm": 1.0,
    "mapa_suavizacao_mm": 2.5,
    "mapa_dpi": 600,
    "mapa_rampa": "Blues",
    "mapa_percentil_escala": 99.5,
    "mapa_barra_mm": 20.0,  # so gera janelas se o trecho tiver ao menos
                                   # este tempo, em minutos

    # ---- vocabulario -----------------------------------------------------
    # Arena e zona sao os conceitos do programa. Estes dois campos guardam como
    # VOCE chama cada um no seu ensaio, e aparecem na interface e nos nomes
    # padrao. Ex.: placa e disco no ensaio de disco foliar; gaiola e armadilha
    # num ensaio de atracao; olfatometro e braco num ensaio de olfatometria.
    "termo_arena": "arena",
    "termo_zona": "zona",

    # ---- cortes do parecer (aba ACEITACAO) --------------------------------
    # Os valores padrao sao os do painel original e reproduzem o parecer de
    # antes. Mudar um corte so muda o veredito daquele item, nunca a leitura.
    # parecer_origem, quando preenchido, entra na coluna "origem" dos itens
    # cujo corte foi mudado, para quem ler a planilha saber de onde ele veio.
    "parecer_trilhas_max": 1.5,
    "parecer_candidatos_max": 1.3,
    "parecer_teto_max_pct": 1.0,
    "parecer_visibilidade_min_pct": 85.0,
    "parecer_pareamento_min_pct": 75.0,
    "parecer_deteccao_min_pct": 80.0,
    "parecer_velocidade_razao_max": 20.0,     # velocidade maxima / media
    "parecer_velocidade_amplitude_pct": 2.0,  # amplitude entre placas abaixo disso
    "parecer_origem": "",

    # ---- arenas ----------------------------------------------------------
    # Lista de arenas. Cada arena tem nome, geometria e zonas proprias.
    # Se ficar vazia, o quadro inteiro e tratado como uma unica arena.
    "arenas": [],
}


def carregar_config(caminho: Optional[str]) -> Dict:
    cfg = dict(CONFIG_PADRAO)
    if not caminho:
        return cfg
    with open(caminho, "r", encoding="utf-8") as fh:
        texto = fh.read()
    if caminho.lower().endswith((".yaml", ".yml")):
        try:
            import yaml
        except ImportError:
            sys.exit("Para usar YAML instale: pip install pyyaml (ou use um .json)")
        dados = yaml.safe_load(texto) or {}
    else:
        dados = json.loads(texto)
    # "auditoria" e um bloco de anotacao escrito pelo gerador de config: guarda o
    # que foi medido naquela filmagem e os alertas. Nao e parametro, mas precisa
    # sobreviver a leitura para o usuario poder consultar depois.
    livres = {"auditoria", "observacoes", "calibracao", "trecho_min"}
    desconhecidas = set(dados) - set(CONFIG_PADRAO) - livres
    if desconhecidas:
        print(f"[aviso] chaves ignoradas no config: {sorted(desconhecidas)}")
    cfg.update({k: v for k, v in dados.items()
                if k in CONFIG_PADRAO or k in livres})
    cfg = escala_pelo_diametro(cfg, caminho)
    validar_config(cfg)
    return cfg


def escala_pelo_diametro(cfg: Dict, origem: str = "") -> Dict:
    """Preenche mm_por_pixel pelo diametro declarado, se escala_automatica
    estiver ligada e o campo estiver vazio. Com a chave desligada, ou com
    mm_por_pixel ja preenchido, devolve o config como veio.

    A conta e a mesma de quem gera o config: diametro real dividido pelo
    diametro medio marcado em pixels. Ligada e sem dado para a conta, para.
    """
    if not cfg.get("escala_automatica") or cfg.get("mm_por_pixel"):
        return cfg
    por = str(cfg.get("calibrar_escala_por") or "placa").strip().lower()
    arenas = cfg.get("arenas") or []
    if not arenas:
        # config ainda sem arenas (o de partida, antes do comando arena): nao
        # ha o que medir aqui. Quem le video confere de novo, em main().
        return cfg
    onde = f" ({origem})" if origem else ""
    if por == "disco":
        diam, chave = cfg.get("diametro_disco_mm"), "diametro_disco_mm"
        raios = [float(z["raio"]) for a in arenas for z in (a.get("zonas") or [])[:1]
                 if z.get("raio")]
        circulo = "disco marcado em cada arena"
    else:
        diam, chave = cfg.get("diametro_placa_mm"), "diametro_placa_mm"
        raios = [float(a["raio"]) for a in arenas if a.get("raio")]
        circulo = "arena circular marcada"
    if not diam:
        sys.exit(f"[escala] escala_automatica esta ligada e mm_por_pixel esta vazio, "
                 f"mas {chave} nao foi preenchido{onde}. Preencha o diametro real em mm.")
    if not raios:
        sys.exit(f"[escala] escala_automatica esta ligada e mm_por_pixel esta vazio, "
                 f"mas o config nao tem {circulo}{onde}. Rode o comando arena antes.")
    raio = sum(raios) / len(raios)
    c = dict(cfg)
    c["mm_por_pixel"] = float(diam) / (2.0 * raio)
    print(f"[escala] mm_por_pixel = {c['mm_por_pixel']:.6f} "
          f"({chave} {float(diam):g} mm / diametro medio de {2.0 * raio:.1f} px "
          f"em {len(raios)} circulo(s))")
    return c


def validar_config(cfg: Dict) -> List[str]:
    """Confere o config contra ele mesmo, antes de gastar horas de video.

    Existe porque tres erros de um mesmo ensaio sobreviveram a quatro leituras
    completas de arquivos de 6 GB sem que nada os apontasse:

      - diametro_placa_mm trazia 150 mm, herdado de outro ensaio, enquanto as
        arenas marcadas mediam 60 mm. A escala estava certa; o campo, nao.
      - os derivados em pixel ficaram fora de sincronia com os valores em mm.
      - a marcacao da borda variava 16% entre placas, e com um unico
        mm_por_pixel para o video inteiro isso vira erro de escala por placa.

    Nenhum deles precisa do video para ser encontrado: todos aparecem em
    comparacao interna. Os avisos ficam em cfg["_alertas_validacao"] para quem
    quiser mostra-los na interface, e viram erro se parar_se_config_incoerente
    estiver ligado.
    """
    alertas: List[str] = []
    graves: List[str] = []
    arenas = cfg.get("arenas") or []
    mmpx = cfg.get("mm_por_pixel")
    try:
        mmpx = float(mmpx) if mmpx else None
    except (TypeError, ValueError):
        mmpx = None

    if arenas and not cfg.get("diametro_placa_mm"):
        alertas.append(
            "diametro_placa_mm nao foi preenchido. Sem ele o mm_por_pixel passa "
            "sem conferencia: nada compara a escala contra a geometria marcada, "
            "que e a checagem que pega escala herdada de outro ensaio. Preencha "
            "o diametro real da arena na aba de calibracao.")

    if arenas and mmpx and mmpx > 0:
        raios = [float(a["raio"]) for a in arenas if a.get("raio")]
        if raios:
            diam_marcado = (sum(raios) / len(raios)) * mmpx * 2
            declarado = cfg.get("diametro_placa_mm")
            if declarado:
                erro = abs(float(declarado) - diam_marcado) / diam_marcado * 100
                if erro > 15.0:
                    graves.append(
                        f"diametro_placa_mm declara {float(declarado):.0f} mm, mas as arenas "
                        f"marcadas medem {diam_marcado:.1f} mm (fator "
                        f"{float(declarado)/diam_marcado:.2f}). Ou a escala esta errada, ou o "
                        f"campo veio de outro ensaio. Toda medida absoluta em mm sai errada "
                        f"pelo mesmo fator.")
                elif erro > 5.0:
                    alertas.append(
                        f"diametro_placa_mm declara {float(declarado):.0f} mm contra "
                        f"{diam_marcado:.1f} mm marcados ({erro:.1f}%).")
                # dispersao da marcacao entre placas
                esc = [float(declarado) / (2 * r) for r in raios]
                media = sum(esc) / len(esc)
                disp = (max(esc) - min(esc)) / media * 100
                if disp > 5.0:
                    pior = max(abs(e / media - 1) * 100 for e in esc)
                    alertas.append(
                        f"a marcacao da borda varia {disp:.1f}% entre as {len(raios)} placas. "
                        f"Com um unico mm_por_pixel para o video, cada placa carrega ate "
                        f"{pior:.0f}% de erro de escala em distancia e velocidade. E ruido "
                        f"entre repeticoes, nao vies entre tratamentos, mas infla o CV e "
                        f"reduz o poder.")

    # derivados em pixel contra os valores em mm
    if mmpx and mmpx > 0 and cfg.get("usar_escala_mm", True):
        for px, chave_mm, expo in (("area_min_px", "area_min_mm2", 2),
                                   ("area_max_px", "area_max_mm2", 2),
                                   ("dist_max_px", "dist_max_mm", 1),
                                   ("desloc_min_px", "desloc_min_mm", 1)):
            atual, em_mm = cfg.get(px), cfg.get(chave_mm)
            if atual is None or em_mm is None:
                continue
            esperado = float(em_mm) / mmpx ** expo
            if abs(float(atual) - esperado) > max(1.0, 0.02 * esperado):
                alertas.append(
                    f"'{px}' = {atual} nao bate com '{chave_mm}' = {em_mm} "
                    f"(esperado {esperado:.2f}). O motor re-deriva em aplicar_escala, "
                    f"entao vale o valor em mm; o campo em px no arquivo esta velho.")

    # ---- classificador de blob -------------------------------------------
    if cfg.get("usar_classificador"):
        cam = caminho_do_classificador(cfg)
        if not os.path.exists(cam):
            alertas.append(
                f"usar_classificador esta ligado mas nao achei o modelo em "
                f"'{cam}'. A leitura segue com o criterio antigo de area, e o "
                f"resultado NAO sera o do classificador.")
        if not mmpx:
            graves.append(
                "usar_classificador esta ligado sem mm_por_pixel. As medidas do "
                "modelo sao em milimetros; sem escala ele nao roda.")
        if int(cfg.get("abertura") or 0) != 3:
            alertas.append(
                f"abertura = {cfg.get('abertura')} com o classificador ligado. "
                f"O modelo foi treinado sobre blobs com abertura 3x3; com outra "
                f"abertura area, extensao e circularidade mudam de valor.")
        if not cfg.get("limiar_por_arena"):
            alertas.append(
                "classificador ligado com limiar_por_arena desligado. O modelo "
                "normaliza o contraste pela regiao; sem limiar por arena o "
                "candidato que ele recebe nao e o que ele viu no treino.")
    if cfg.get("margem_frac_raio"):
        nao_circ = [a.get("nome") for a in arenas if a.get("tipo") != "circulo"]
        if nao_circ:
            alertas.append(
                f"margem_frac_raio so vale para arena circular; "
                f"{', '.join(str(n) for n in nao_circ)} vao continuar usando "
                f"margem_px.")

    cfg["_alertas_validacao"] = graves + alertas
    if graves or alertas:
        print("\n" + "!" * 78)
        print("VALIDACAO DO CONFIG")
        for m in graves:
            print("  x " + m)
        for m in alertas:
            print("  ! " + m)
        print("!" * 78 + "\n")
    if graves and cfg.get("parar_se_config_incoerente"):
        sys.exit("config incoerente; corrija os itens marcados com x acima.")
    return graves + alertas


def salvar_config(cfg: Dict, caminho: str) -> str:
    try:
        import yaml
        texto = yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False,
                               default_flow_style=False)
    except ImportError:
        texto = json.dumps(cfg, indent=2, ensure_ascii=False)
        caminho = os.path.splitext(caminho)[0] + ".json"
    with open(caminho, "w", encoding="utf-8") as fh:
        fh.write(texto)
    return caminho


# ---------------------------------------------------------------------------
# Metadados
# ---------------------------------------------------------------------------

@dataclass
class InfoVideo:
    caminho: str
    largura: int
    altura: int
    fps: float
    n_quadros: int
    duracao_s: float
    tamanho_gb: float
    codec: str

    def resumo(self) -> str:
        return (
            f"arquivo   : {os.path.basename(self.caminho)}\n"
            f"tamanho   : {self.tamanho_gb:.2f} GB\n"
            f"resolucao : {self.largura} x {self.altura}\n"
            f"fps       : {self.fps:.3f}\n"
            f"quadros   : {self.n_quadros}\n"
            f"duracao   : {self.duracao_s/3600:.2f} h ({self.duracao_s:.0f} s)\n"
            f"codec     : {self.codec}"
        )


def ler_info(caminho: str) -> InfoVideo:
    if not os.path.exists(caminho):
        sys.exit(f"Video nao encontrado: {caminho}")
    largura = altura = n_quadros = 0
    fps, dur, codec = 0.0, 0.0, "?"
    try:
        saida = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,avg_frame_rate,nb_frames,codec_name:format=duration",
             "-of", "json", caminho],
            capture_output=True, text=True, check=True).stdout
        meta = json.loads(saida)
        st = meta["streams"][0]
        largura, altura = int(st["width"]), int(st["height"])
        num, den = st.get("avg_frame_rate", "0/1").split("/")
        fps = float(num) / float(den) if float(den) else 0.0
        codec = st.get("codec_name", "?")
        n_quadros = int(st.get("nb_frames") or 0)
        dur = float(meta.get("format", {}).get("duration") or 0)
    except Exception:
        pass
    cap = cv2.VideoCapture(caminho)
    if not cap.isOpened():
        sys.exit(f"Nao foi possivel abrir o video: {caminho}")
    largura = largura or int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    altura = altura or int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = fps or float(cap.get(cv2.CAP_PROP_FPS))
    n_quadros = n_quadros or int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    if not dur:
        dur = n_quadros / fps if fps else 0.0
    if not n_quadros and fps and dur:
        n_quadros = int(round(dur * fps))
    return InfoVideo(caminho, largura, altura, fps, n_quadros, dur,
                     os.path.getsize(caminho) / 1024 ** 3, codec)


def resolver_passo(cfg: Dict, fps: float) -> int:
    """Quantos quadros do arquivo pular entre duas amostras analisadas.

    Tres formas de dizer a mesma coisa, nesta ordem de prioridade:
      fps_analise  = quantos quadros por segundo voce quer analisar
      intervalo_s  = quantos segundos entre amostras (aceita valor quebrado)
      passo        = de quantos em quantos quadros
    """
    f = float(fps or 30)
    if cfg.get("fps_analise"):
        return max(1, int(round(f / float(cfg["fps_analise"]))))
    if cfg.get("intervalo_s"):
        return max(1, int(round(float(cfg["intervalo_s"]) * f)))
    return max(1, int(cfg.get("passo") or 1))


def texto_para_segundos(texto) -> Optional[float]:
    """Aceita '90', '1:30', '01:02:03' ou '2,5' e devolve segundos."""
    if texto is None:
        return None
    texto = str(texto).strip().replace(",", ".")
    if not texto:
        return None
    try:
        if ":" in texto:
            partes = [float(p) for p in texto.split(":")]
            total = 0.0
            for parte in partes:
                total = total * 60 + parte
            return total
        return float(texto)
    except ValueError:
        return None


def segundos_para_texto(seg: Optional[float]) -> str:
    if seg is None:
        return ""
    seg = max(0.0, float(seg))
    h, resto = divmod(seg, 3600)
    m, s = divmod(resto, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:04.1f}"


# ---------------------------------------------------------------------------
# Leitura por streaming, com grab() nos quadros descartados
# ---------------------------------------------------------------------------

def _preparar(quadro: np.ndarray, cfg: Dict) -> np.ndarray:
    esc = float(cfg.get("escala") or 1.0)
    if esc != 1.0:
        quadro = cv2.resize(quadro, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA)
    return quadro


def janelas_de_leitura(cfg: Dict, fps: float, n_quadros: int
                       ) -> List[Tuple[int, int]]:
    """Trechos do video que serao efetivamente lidos, em quadros.

    Leitura intermitente: le "ler_min" minutos, pula "pular_min" minutos, e
    repete ate o fim do trecho escolhido. Com pular_min igual a zero, le tudo.

    Serve para cobrir uma exposicao longa sem processar o arquivo inteiro. Numa
    gravacao de 60 a 220 min lendo 10 e pulando 10, sao 8 trechos de 10 minutos,
    80 minutos processados no lugar de 160, com a resposta acompanhada do comeco
    ao fim.

    Cuidado de interpretacao, que o programa trata sozinho: entre um trecho e o
    seguinte ha um salto de minutos. Nenhum passo de deslocamento e calculado
    atravessando esse salto, e a identidade dos individuos recomeca em cada
    trecho, porque nao ha como saber qual inseto e qual depois de dez minutos
    sem observacao.
    """
    inicio = int(cfg.get("quadro_inicial") or 0)
    fim = cfg.get("quadro_final")
    fim = int(fim) if fim is not None else int(n_quadros - 1)
    fim = max(inicio, min(fim, int(n_quadros - 1)))

    # modo calibracao: N janelas igualmente espacadas, a primeira ancorada no
    # inicio e a ultima terminando no fim do trecho
    n_cal = int(cfg.get("janelas_calibracao") or 0)
    if n_cal > 0:
        q_jan = max(1, int(round(float(cfg.get("janela_calibracao_min") or 10.0)
                                 * 60.0 * (fps or 30.0))))
        util = fim - inicio + 1
        if n_cal == 1 or util <= q_jan:
            return [(inicio, min(fim, inicio + q_jan - 1))]
        if n_cal * q_jan >= util:        # nao cabem sem se tocar: le tudo
            return [(inicio, fim)]
        passo_j = (util - q_jan) / float(n_cal - 1)
        janelas = []
        for k in range(n_cal):
            a = int(round(inicio + k * passo_j))
            janelas.append((a, min(fim, a + q_jan - 1)))
        return janelas

    ler = float(cfg.get("ler_min") or 0)
    pular = float(cfg.get("pular_min") or 0)
    if ler <= 0 or pular <= 0:
        return [(inicio, fim)]
    q_ler = max(1, int(round(ler * 60.0 * (fps or 30.0))))
    q_pular = max(1, int(round(pular * 60.0 * (fps or 30.0))))
    desloc = float(cfg.get("amostra_deslocamento_min") or 0.0)
    janelas, a = [], inicio + max(0, int(round(desloc * 60.0 * (fps or 30.0))))
    minimo = max(1, int(0.10 * q_ler))     # descarta sobra curta demais no fim
    while a <= fim:
        b = min(fim, a + q_ler - 1)
        if b - a + 1 >= minimo:
            janelas.append((int(a), int(b)))
        a = b + 1 + q_pular
    return janelas or [(inicio, fim)]


def iterar_quadros(caminho: str, cfg: Dict, cinza: bool = True,
                   com_bloco: bool = False):
    """Gera (indice, imagem), ou (indice, imagem, bloco) se com_bloco.

    Quadros pulados dentro de um trecho usam grab(), que nao decodifica a
    imagem e por isso e muito mais rapido que read(). Entre um trecho de leitura
    e o seguinte o programa salta direto, sem percorrer o intervalo.
    """
    cap = cv2.VideoCapture(caminho)
    if not cap.isOpened():
        sys.exit(f"Nao foi possivel abrir o video: {caminho}")
    info_fps = float(cap.get(cv2.CAP_PROP_FPS)) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    passo = resolver_passo(cfg, info_fps)
    janelas = janelas_de_leitura(cfg, info_fps, total or (1 << 30))
    ancora = janelas[0][0]
    try:
        for n_bloco, (ini, fim) in enumerate(janelas, start=1):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(ini))
            idx = ini
            while idx <= fim:
                if (idx - ancora) % passo == 0:
                    ok, quadro = cap.read()
                    if not ok:
                        return
                    img = _preparar(quadro, cfg)
                    saida = (cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                             if cinza and img.ndim == 3 else img)
                    yield (idx, saida, n_bloco) if com_bloco else (idx, saida)
                else:
                    if not cap.grab():
                        return
                idx += 1
    finally:
        cap.release()


# ---------------------------------------------------------------------------
# Arenas e zonas
# ---------------------------------------------------------------------------

def _bbox(g: Dict) -> Tuple[int, int, int, int]:
    if g.get("tipo") == "circulo":
        r = int(g["raio"])
        return int(g["x"]) - r, int(g["y"]) - r, 2 * r, 2 * r
    if g.get("tipo") == "poligono":
        pts = np.array(g["pontos"], dtype=int)
        x, y = pts[:, 0].min(), pts[:, 1].min()
        return int(x), int(y), int(pts[:, 0].max() - x), int(pts[:, 1].max() - y)
    return int(g["x"]), int(g["y"]), int(g["largura"]), int(g["altura"])


def _mascara(g: Dict, forma: Tuple[int, int], desloc: Tuple[int, int]) -> np.ndarray:
    m = np.zeros(forma, np.uint8)
    dx, dy = desloc
    if g.get("tipo") == "circulo":
        cv2.circle(m, (int(g["x"]) - dx, int(g["y"]) - dy), int(g["raio"]), 255, -1)
    elif g.get("tipo") == "poligono":
        pts = np.array(g["pontos"], dtype=np.int32) - np.array([dx, dy])
        cv2.fillPoly(m, [pts], 255)
    else:
        cv2.rectangle(m, (int(g["x"]) - dx, int(g["y"]) - dy),
                      (int(g["x"]) + int(g["largura"]) - dx,
                       int(g["y"]) + int(g["altura"]) - dy), 255, -1)
    return m


def _mascara_arena(a: Dict, forma: Tuple[int, int], desloc: Tuple[int, int],
                   cfg: Dict) -> np.ndarray:
    """Mascara da arena ja encolhida pela margem escolhida no config.

    Duas maneiras de encolher, e a escolha muda o resultado:
      - margem_px: numero fixo de pixels. O mesmo config aplicado a dois
        enquadramentos tira faixas fisicas diferentes.
      - margem_frac_raio: fracao do raio (so para arena circular). Tira sempre
        a mesma faixa em milimetros, seja qual for a resolucao.
    """
    frac = cfg.get("margem_frac_raio")
    if frac and a.get("tipo") == "circulo":
        f = max(0.10, min(1.0, float(frac)))
        m = np.zeros(forma, np.uint8)
        dx, dy = desloc
        cv2.circle(m, (int(a["x"]) - dx, int(a["y"]) - dy),
                   max(1, int(round(float(a["raio"]) * f))), 255, -1)
        return m
    m = _mascara(a, forma, desloc)
    mg = int(cfg.get("margem_px") or 0)
    if mg > 0:
        m = cv2.erode(m, np.ones((2 * mg + 1, 2 * mg + 1), np.uint8))
    return m


def _mascara_disco_regiao(a: Dict, forma: Tuple[int, int],
                          desloc: Tuple[int, int], cfg: Dict) -> Optional[np.ndarray]:
    """Mascara do disco usada para SEPARAR AS REGIOES do limiar (nao para medir).

    Sai 2% maior que o disco declarado, igual ao extrator que gerou o treino do
    classificador: o contorno desenhado tem espessura, e sem essa folga uma
    fatia da borda cai na regiao de fora e leva para la a estatistica que
    deveria ficar de fora das duas. Com o anel de exclusao ligado a folga nem
    aparece na conta; ela existe para o motor dar exatamente o mesmo numero que
    o extrator deu.
    """
    z = None
    for zz in (a.get("zonas") or []):
        if str(zz.get("nome", "")).lower().startswith("disco"):
            z = zz
            break
    if z is None:
        return None
    if z.get("tipo") == "circulo" and float(cfg.get("limiar_anel_disco_mm") or 0) > 0:
        z = dict(z)
        z["raio"] = int(float(z["raio"]) * 1.02)
    return _mascara(z, forma, desloc)


def _geometria_no_recorte(a: Dict, desloc: Tuple[int, int]) -> Dict:
    """Centro e raio da placa e do disco em coordenadas do recorte da arena.

    O classificador usa distancia ate a parede e ate a borda do disco; sem
    estes numeros ele nao tem como saber em que zona o candidato esta.
    """
    dx, dy = desloc
    g: Dict = {"cx": None, "cy": None, "r": None,
               "dx": None, "dy": None, "dr": None}
    if a.get("tipo") == "circulo":
        g["cx"] = float(a["x"]) - dx
        g["cy"] = float(a["y"]) - dy
        g["r"] = float(a["raio"])
    else:
        cx, cy = centro_da_forma(a)
        g["cx"], g["cy"] = cx - dx, cy - dy
        x0, y0, w, h = _bbox(a)
        g["r"] = 0.5 * min(w, h)
    for z in (a.get("zonas") or []):
        if str(z.get("nome", "")).lower().startswith("disco") and z.get("tipo") == "circulo":
            g["dx"] = float(z["x"]) - dx
            g["dy"] = float(z["y"]) - dy
            g["dr"] = float(z["raio"])
            break
    return g


def centro_da_forma(g: Dict) -> Tuple[float, float]:
    tipo = g.get("tipo", "circulo")
    if tipo in ("circulo", "anel"):
        return float(g["x"]), float(g["y"])
    if tipo == "poligono":
        pts = np.array(g["pontos"], dtype=float)
        return float(pts[:, 0].mean()), float(pts[:, 1].mean())
    return (float(g["x"]) + float(g["largura"]) / 2,
            float(g["y"]) + float(g["altura"]) / 2)


def desenhar_forma_cv(img: np.ndarray, g: Dict, cor, espessura: int = 2) -> None:
    """Desenha circulo, anel, retangulo ou poligono numa imagem do OpenCV."""
    tipo = g.get("tipo", "circulo")
    if tipo == "poligono":
        cv2.polylines(img, [np.array(g["pontos"], np.int32)], True, cor, espessura)
    elif tipo == "retangulo":
        cv2.rectangle(img, (int(g["x"]), int(g["y"])),
                      (int(g["x"] + g["largura"]), int(g["y"] + g["altura"])),
                      cor, espessura)
    else:
        cv2.circle(img, (int(g["x"]), int(g["y"])), int(g["raio"]), cor, espessura)
        if tipo == "anel":
            cv2.circle(img, (int(g["x"]), int(g["y"])),
                       int(g.get("raio_interno", 0)), cor, max(1, espessura - 1))


def canto_do_rotulo(g: Dict) -> Tuple[int, int]:
    x, y, w, h = _bbox(g)
    return int(x), max(14, int(y) - 8)


def dentro_da_zona(x: float, y: float, z: Dict) -> bool:
    tipo = z.get("tipo", "retangulo")
    if tipo == "circulo":
        return math.hypot(x - float(z["x"]), y - float(z["y"])) <= float(z["raio"])
    if tipo == "anel":
        # faixa entre dois raios. Serve para medir tigmotaxia, ou seja, o tempo
        # que o inseto passa encostado na parede da placa.
        d = math.hypot(x - float(z["x"]), y - float(z["y"]))
        return float(z.get("raio_interno", 0)) <= d <= float(z["raio"])
    if tipo == "poligono":
        pts = np.array(z["pontos"], dtype=np.float32)
        return cv2.pointPolygonTest(pts, (float(x), float(y)), False) >= 0
    return (float(z["x"]) <= x <= float(z["x"]) + float(z["largura"])
            and float(z["y"]) <= y <= float(z["y"]) + float(z["altura"]))


def arenas_efetivas(cfg: Dict, forma: Tuple[int, int]) -> List[Dict]:
    arenas = cfg.get("arenas") or []
    if arenas:
        return arenas
    h, w = forma
    return [{"nome": "arena", "tipo": "retangulo", "x": 0, "y": 0,
             "largura": w, "altura": h, "zonas": []}]


# ---------------------------------------------------------------------------
# Exportacao de amostras (para calibrar parametros sem mover o video inteiro)
# ---------------------------------------------------------------------------

def exportar_quadros(caminho: str, cfg: Dict, pasta: str, n: int = 10) -> List[str]:
    """Salva n quadros em PNG, igualmente espacados ao longo do video.

    Serve para ajustar os parametros de deteccao sem precisar transferir o
    arquivo de video inteiro. Cada PNG tem poucos megabytes.
    """
    info = ler_info(caminho)
    base = os.path.splitext(os.path.basename(caminho))[0]
    destino = os.path.join(pasta, f"{base}_quadros")
    os.makedirs(destino, exist_ok=True)
    inicio = primeiro_quadro_claro(caminho)
    if inicio > 0:
        print(f"[quadros] abertura sem imagem: comecando no minuto "
              f"{inicio / (info.fps or 30) / 60:.1f}")
    indices = np.linspace(inicio, max(inicio, info.n_quadros - 2),
                          num=max(1, n), dtype=int)
    cap = cv2.VideoCapture(caminho)
    salvos = []
    for i in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, quadro = cap.read()
        if not ok:
            continue
        if not (30 < float(cv2.cvtColor(quadro, cv2.COLOR_BGR2GRAY).mean()) < 245):
            continue
        t = i / info.fps if info.fps else 0
        nome = os.path.join(destino, f"{base}_min{int(t//60):04d}_seg{int(t%60):02d}.png")
        cv2.imwrite(nome, quadro)
        salvos.append(nome)
    cap.release()
    print(f"[quadros] {len(salvos)} imagens salvas em {destino}")
    for nome in salvos:
        print("   ", os.path.basename(nome),
              f"({os.path.getsize(nome)/1024/1024:.1f} MB)")
    return salvos


def primeiro_quadro_claro(caminho: str, passo_s: float = 30.0) -> int:
    """Primeiro quadro com imagem utilizavel, varrendo o arquivo de minuto a minuto.

    Gravacoes noturnas comecam no escuro e a luz do laboratorio entra depois.
    Extrair a amostra do minuto zero devolveria um arquivo preto, que foi o que
    aconteceu com quatro gravacoes das 22 h.
    """
    cap = cv2.VideoCapture(caminho)
    if not cap.isOpened():
        return 0
    fps = float(cap.get(cv2.CAP_PROP_FPS)) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    salto = max(1, int(passo_s * fps))
    achado = 0
    try:
        i = 0
        while i < total:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
            ok, q = cap.read()
            if not ok:
                break
            if 30 < float(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY).mean()) < 245:
                achado = int(i)
                break
            i += salto
    finally:
        cap.release()
    return achado


def exportar_trecho(caminho: str, cfg: Dict, pasta: str,
                    inicio_min: float = 0.0, duracao_min: float = 10.0) -> str:
    """Grava um trecho curto e leve do video, reduzido a 2 quadros por segundo.

    Util quando e preciso conferir o rastreamento ao longo do tempo, e nao
    apenas a deteccao num quadro. O arquivo gerado costuma ser dezenas de vezes
    menor que o original.
    """
    info = ler_info(caminho)
    base = os.path.splitext(os.path.basename(caminho))[0]
    destino = os.path.join(pasta, f"{base}_trecho.mp4")
    os.makedirs(pasta, exist_ok=True)
    fps = info.fps or 30
    ini = int(inicio_min * 60 * fps)
    if inicio_min <= 0:
        pulo = primeiro_quadro_claro(caminho)
        if pulo > 0:
            ini = pulo
            print(f"[trecho] abertura sem imagem: comecando no minuto "
                  f"{pulo / fps / 60:.1f}")
    fim = int(ini + duracao_min * 60 * fps)
    passo = max(1, int(round(fps / 2.0)))     # 2 quadros por segundo
    cap = cv2.VideoCapture(caminho)
    cap.set(cv2.CAP_PROP_POS_FRAMES, ini)
    escritor, n = None, 0
    idx = ini
    while idx <= fim:
        if (idx - ini) % passo == 0:
            ok, quadro = cap.read()
            if not ok:
                break
            if escritor is None:
                h, w = quadro.shape[:2]
                escritor = cv2.VideoWriter(destino,
                                           cv2.VideoWriter_fourcc(*"mp4v"),
                                           2.0, (w, h))
            escritor.write(quadro)
            n += 1
        else:
            if not cap.grab():
                break
        idx += 1
    cap.release()
    if escritor:
        escritor.release()
    tam = os.path.getsize(destino) / 1024 / 1024 if os.path.exists(destino) else 0
    print(f"[trecho] {n} quadros gravados em {destino} ({tam:.1f} MB)")
    return destino


# ---------------------------------------------------------------------------
# Deteccao automatica de placas e discos foliares
# ---------------------------------------------------------------------------

# Parametros que definem O QUE E medido. Precisam ser iguais em todos os videos
# que vao ser comparados entre si: sao a regua, nao a leitura. Mudar qualquer um
# deles entre tratamentos e trocar de instrumento no meio do experimento.
# (chave, rotulo, tolerancia relativa, severidade). Tolerancia 0 = tem de ser
# identico. Os valores derivados da escala (kernel, deslocamento, velocidade)
# herdam o errinho do mm por pixel, entao ganham uma folga de 5%: diferenca
# maior que isso ja nao e arredondamento, e criterio diferente.
CRITICOS_PARA_COMPARAR = [
    ("area_min_mm2",        "tamanho minimo do inseto (mm2)",        0.02, "QUEBRA"),
    ("area_max_mm2",        "tamanho maximo do inseto (mm2)",        0.02, "QUEBRA"),
    ("extensao_min",        "filtro de forma",                       0.02, "QUEBRA"),
    ("blackhat_kernel_mm",  "tamanho do realce (mm)",                0.05, "QUEBRA"),
    ("desloc_min_mm",       "deslocamento minimo (mm)",              0.05, "QUEBRA"),
    ("vel_imovel",          "velocidade abaixo da qual esta parado", 0.05, "QUEBRA"),
    ("fps_analise",         "quadros por segundo analisados",        0.0,  "QUEBRA"),
    ("grade_exploracao",    "grade da taxa de exploracao",           0.0,  "QUEBRA"),
    ("metodo_deteccao",     "metodo de deteccao",                    0.0,  "QUEBRA"),
    ("inseto_escuro",       "inseto escuro ou claro",                0.0,  "QUEBRA"),
    ("limiar_por_arena",    "limiar por arena",                      0.0,  "QUEBRA"),
    ("usar_fundo_estatico", "descarte de objeto permanente",         0.0,  "QUEBRA"),
    ("limitar_ao_n",        "aceitar no maximo o n declarado",       0.0,  "QUEBRA"),
    ("abertura",            "abertura morfologica",                  0.0,  "atencao"),
    ("margem_px",           "margem da borda (px)",                  0.50, "atencao"),
]

# Parametros que podem variar um pouco, mas nao muito. A tolerancia e relativa.
TOLERADOS_PARA_COMPARAR = [
    ("mm_por_pixel", "escala (mm por pixel)", 0.03),
]


def _iguais_dentro_da_folga(vals, tol: float) -> bool:
    """Iguais, aceitando uma folga relativa quando os valores sao numeros."""
    if all(v == vals[0] for v in vals):
        return True
    if tol <= 0:
        return False
    try:
        v = [float(x) for x in vals]
    except (TypeError, ValueError):
        return False
    if min(v) <= 0:
        return max(v) == min(v)
    return (max(v) - min(v)) / min(v) <= tol


def conferir_comparabilidade(configs: Dict[str, Dict]) -> List[Dict]:
    """Diz se dois ou mais videos podem ser comparados entre si.

    Calibrar cada filmagem separadamente e necessario para a GEOMETRIA: se a
    camera mudou de altura ou as placas mudaram de lugar, o circulo tem de
    seguir a placa, e isso nao atrapalha comparacao nenhuma - posicao nao e
    medida.

    O que atrapalha e calibrar o CRITERIO junto com a geometria. Se um video
    aceita blob de 0,47 a 16,3 mm2 e o outro de 1,19 a 9,5 mm2, os dois nao
    estao medindo a mesma coisa, e a diferenca que aparecer entre eles pode ser
    so isso. Foi o que aconteceu entre duas filmagens de um mesmo ensaio.

    O limiar de contraste e o caso especial: manter o mesmo numero nos dois
    videos parece justo, mas se a iluminacao mudou, o mesmo numero detecta bem
    num e mal no outro - o que tambem quebra a comparacao. A saida e
    limiar_por_arena: a REGRA e a mesma nos dois, e o numero sai do contraste de
    cada placa.

    Recebe {nome do video: config} e devolve uma linha por parametro conferido.
    """
    nomes = list(configs)
    saida: List[Dict] = []
    if len(nomes) < 2:
        return saida

    def _linha(chave, rotulo, grupo, veredito, detalhe=""):
        return {"parametro": rotulo, "chave": chave, "grupo": grupo,
                "veredito": veredito, "detalhe": detalhe,
                **{n: configs[n].get(chave) for n in nomes}}

    for chave, rotulo, tol, grav in CRITICOS_PARA_COMPARAR:
        vals = [configs[n].get(chave) for n in nomes]
        iguais = _iguais_dentro_da_folga(vals, tol)
        if chave == "limiar_por_arena" and iguais and not vals[0]:
            saida.append(_linha(
                chave, rotulo, "criterio", "atencao",
                "desligado nos dois: o limiar fixo so e justo se a iluminacao "
                "for igual nas duas filmagens"))
            continue
        saida.append(_linha(chave, rotulo, "criterio",
                            "ok" if iguais else grav,
                            "" if iguais else "difere entre os videos"))

    # o limiar fixo so importa quando o limiar por arena esta desligado
    if not all(configs[n].get("limiar_por_arena") for n in nomes):
        vals = [configs[n].get("limiar") for n in nomes]
        iguais = all(v == vals[0] for v in vals)
        saida.append(_linha("limiar", "limiar de contraste", "criterio",
                            "ok" if iguais else "QUEBRA",
                            "" if iguais else "difere, e o limiar por arena "
                                              "esta desligado"))

    for chave, rotulo, tol in TOLERADOS_PARA_COMPARAR:
        vals = [configs[n].get(chave) for n in nomes]
        try:
            v = [float(x) for x in vals]
        except (TypeError, ValueError):
            saida.append(_linha(chave, rotulo, "escala", "atencao",
                                "nao preenchido em algum video"))
            continue
        if min(v) <= 0:
            saida.append(_linha(chave, rotulo, "escala", "atencao",
                                "zero ou vazio"))
            continue
        dif = (max(v) - min(v)) / min(v)
        saida.append(_linha(
            chave, rotulo, "escala",
            "ok" if dif <= tol else "atencao",
            f"diferenca de {100 * dif:.1f}% entre os videos"
            + ("" if dif <= tol else "; toda distancia e velocidade sai "
                                     "reescalada nessa proporcao")))

    # tempo de leitura: nao e criterio, mas distancia acumulada nao se compara
    # entre leituras de duracao diferente
    mins = {}
    for n in nomes:
        c = configs[n]
        fps = float(c.get("fps_video") or 0) or 30.0
        qi = float(c.get("quadro_inicial") or 0)
        qf = float(c.get("quadro_final") or 0)
        mins[n] = round((qf - qi) / fps / 60.0, 1) if qf > qi else None
    vv = [m for m in mins.values() if m]
    if len(vv) == len(nomes) and min(vv) > 0:
        dif = (max(vv) - min(vv)) / min(vv)
        L = {"parametro": "minutos de leitura", "chave": "tempo",
             "grupo": "leitura",
             "veredito": "ok" if dif <= 0.05 else "atencao",
             "detalhe": (f"diferenca de {100 * dif:.0f}%"
                         + ("" if dif <= 0.05 else "; use as metricas por "
                                                   "minuto, nao as acumuladas")),
             **mins}
        saida.append(L)

    # numero de insetos declarado
    decl = {}
    for n in nomes:
        vs = {a.get("n_esperado") for a in (configs[n].get("arenas") or [])}
        decl[n] = (sorted(x for x in vs if x)[0] if len([x for x in vs if x]) == 1
                   else ("misto" if vs else None))
    iguais = len(set(map(str, decl.values()))) == 1
    saida.append({"parametro": "insetos declarados por placa", "chave": "n_esperado",
                  "grupo": "ensaio", "veredito": "ok" if iguais else "atencao",
                  "detalhe": "" if iguais else "difere entre os videos", **decl})
    return saida


def texto_comparabilidade(linhas: List[Dict]) -> str:
    """O resultado de conferir_comparabilidade em texto, para o log."""
    if not linhas:
        return ""
    quebras = [L for L in linhas if L["veredito"] == "QUEBRA"]
    atencoes = [L for L in linhas if L["veredito"] == "atencao"]
    if not quebras and not atencoes:
        return ("[comparabilidade] os videos desta rodada usam o mesmo criterio "
                "de medida: podem ser comparados entre si")
    out = []
    if quebras:
        out.append("[comparabilidade] ATENCAO: estes videos NAO estao medindo a "
                   "mesma coisa, e a diferenca entre eles pode ser so isso:")
        for L in quebras:
            vals = {k: v for k, v in L.items()
                    if k not in ("parametro", "chave", "grupo", "veredito", "detalhe")}
            out.append(f"    {L['parametro']}: " +
                       " | ".join(f"{k} = {v}" for k, v in vals.items()))
    for L in atencoes:
        out.append(f"[comparabilidade] atencao - {L['parametro']}: {L['detalhe']}")
    return "\n".join(out)


def preparar_amostra_para_calibrar(caminho: str, cfg: Dict, pasta: str,
                                   n_momentos: int = 3, com_trecho: bool = True,
                                   seg_trecho: float = 4.0,
                                   fps_trecho: float = 8.0,
                                   log=None) -> Dict:
    """Monta um pacote pequeno da filmagem, para calibrar sem mandar o video.

    A filmagem tem gigabytes e nao sobe para lugar nenhum. O que e preciso para
    calibrar a deteccao nao e o video inteiro: e ver os insetos no tamanho e no
    contraste reais, e saber o que a deteccao atual esta achando em cada placa.

    Por isso o pacote leva, para cada momento amostrado:
      - o quadro inteiro em JPG, para dar contexto da bancada e da iluminacao
      - um recorte PNG SEM PERDA de cada placa, no tamanho original em pixels.
        Sem perda porque limiar de contraste e area em pixel sao exatamente o
        que a compressao com perda estraga; e no tamanho original porque
        redimensionar mudaria o mm por pixel, que e a base de tudo.
      - um JPG de conferencia com as arenas, os discos e as deteccoes desenhadas
    Mais um diagnostico em texto com a escala, a geometria e quantos insetos a
    deteccao atual acha em cada placa, contra quantos foram declarados.

    O trecho curto de video e opcional e sai em poucos quadros por segundo, na
    resolucao original: serve para ver movimento, nao para medir tempo.
    """
    fala = log or (lambda m: None)
    info = ler_info(caminho)
    base = os.path.splitext(os.path.basename(caminho))[0]
    pasta = os.path.join(pasta, base)
    os.makedirs(pasta, exist_ok=True)
    cfg_e = aplicar_escala(cfg)
    fps = info.fps or 30.0

    ini = int(cfg.get("quadro_inicial") or 0)
    fim = int(cfg.get("quadro_final") or (info.n_quadros - 1))
    if fim <= ini:
        fim = max(ini + 1, info.n_quadros - 1)
    claro = primeiro_quadro_claro(caminho)
    if claro > ini:
        fala(f"[amostra] abertura sem imagem ate o quadro {claro}")
        ini = claro
    n_momentos = max(1, int(n_momentos))
    momentos = [int(ini + (fim - ini) * (k + 0.5) / n_momentos)
                for k in range(n_momentos)]

    arenas = cfg.get("arenas") or []
    estatico = None
    if cfg.get("usar_fundo_estatico", True) and arenas:
        try:
            estatico = fundo_estatico(caminho, cfg, 60, verbose=False)
        except SystemExit:
            estatico = None

    linhas = [
        f"filmagem: {os.path.basename(caminho)}",
        f"resolucao: {info.largura} x {info.altura} px",
        f"fps: {fps:g} | quadros: {info.n_quadros} | "
        f"duracao: {info.n_quadros / fps / 60:.1f} min",
        f"trecho analisado: quadro {ini} a {fim} "
        f"({ini / fps / 60:.1f} a {fim / fps / 60:.1f} min)",
        "",
        f"mm_por_pixel: {cfg.get('mm_por_pixel')}",
        f"diametro_placa_mm: {cfg.get('diametro_placa_mm')} | "
        f"calibrar_escala_por: {cfg.get('calibrar_escala_por')} | "
        f"diametro_disco_mm: {cfg.get('diametro_disco_mm')}",
        "",
        "parametros de deteccao em uso:",
        f"  metodo {cfg.get('metodo_deteccao')} | inseto_escuro "
        f"{cfg.get('inseto_escuro')} | limiar {cfg.get('limiar')}",
        f"  blackhat_kernel {cfg_e.get('blackhat_kernel')} px | area "
        f"{cfg_e.get('area_min_px'):.0f} a {cfg_e.get('area_max_px'):.0f} px | "
        f"extensao_min {cfg.get('extensao_min')}",
        f"  limiar_por_arena {cfg.get('limiar_por_arena')} (k "
        f"{cfg.get('limiar_k')}) | usar_fundo_estatico "
        f"{cfg.get('usar_fundo_estatico')} (k {cfg.get('estatico_k')}) | "
        f"limitar_ao_n {cfg.get('limitar_ao_n')}",
        f"  margem_px {cfg.get('margem_px')} | margem_frac_raio "
        f"{cfg.get('margem_frac_raio')} | abertura {cfg.get('abertura')}",
        f"  limiar_piso {cfg.get('limiar_piso')} (disco: piso "
        f"{cfg.get('limiar_piso_disco')}, k {cfg.get('limiar_k_disco')}) | limiar_anel_disco_mm "
        f"{cfg.get('limiar_anel_disco_mm')} | classificador "
        f"{'ligado' if cfg.get('usar_classificador') else 'desligado'}"
        + (f" (corte {cfg.get('classificador_corte')})"
           if cfg.get('usar_classificador') else ""),
        "",
        f"arenas: {len(arenas)}",
    ]
    for a in arenas:
        z = (a.get("zonas") or [{}])[0]
        linhas.append(
            f"  {a.get('nome')}: centro ({a.get('x')}, {a.get('y')}) raio "
            f"{a.get('raio')} px | n_esperado {a.get('n_esperado')} | disco "
            f"centro ({z.get('x')}, {z.get('y')}) raio {z.get('raio')} px")
    linhas += ["", "deteccao atual, por momento e por placa:",
               f"{'momento':<12}{'placa':<10}{'achados':>9}{'brutos':>8}"
               f"{'declarado':>11}{'fixos':>8}"]

    cap = cv2.VideoCapture(caminho)
    achados_tot = declarados_tot = brutos_tot = 0
    for k, q in enumerate(momentos, start=1):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(q))
        ok, quadro = cap.read()
        if not ok:
            linhas.append(f"  momento {k}: nao foi possivel ler o quadro {q}")
            continue
        quadro = _preparar(quadro, cfg)
        cinza = (cv2.cvtColor(quadro, cv2.COLOR_BGR2GRAY)
                 if quadro.ndim == 3 else quadro)
        rot = f"{q / fps / 60:.0f}min"
        cv2.imwrite(os.path.join(pasta, f"{base}_m{k}_{rot}_quadro.jpg"),
                    quadro, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        vis = quadro.copy() if quadro.ndim == 3 else cv2.cvtColor(
            quadro, cv2.COLOR_GRAY2BGR)
        for a in arenas:
            x, y, w, h = _bbox(a)
            x, y = max(0, x), max(0, y)
            w = min(w, cinza.shape[1] - x); h = min(h, cinza.shape[0] - y)
            if w <= 0 or h <= 0:
                continue
            rec = cinza[y:y + h, x:x + w]
            # recorte sem perda: e nele que a calibracao e feita
            cv2.imwrite(os.path.join(
                pasta, f"{base}_m{k}_{rot}_{a.get('nome')}.png"), rec)
            masc = _mascara_arena(a, (h, w), (x, y), cfg)
            m_disco = _mascara_disco_regiao(a, (h, w), (x, y), cfg)
            cfg_a = dict(cfg); cfg_a["n_esperado"] = a.get("n_esperado")
            try:
                bl = detectar_detalhado(
                    rec, masc, cfg_a, None,
                    estatico[y:y + h, x:x + w] if estatico is not None else None,
                    m_disco,
                    bgr=(quadro[y:y + h, x:x + w] if quadro is not None
                         and getattr(quadro, "ndim", 2) == 3 else None),
                    geo=_geometria_no_recorte(a, (x, y)),
                    mm_px=cfg.get("mm_por_pixel"),
                    clf=obter_classificador(cfg, log=(lambda m: linhas.append("  " + m))))
            except Exception as exc:
                linhas.append(f"  {a.get('nome')}: deteccao falhou: {exc}")
                continue
            moveis = [b for b in bl if not b["fixo"] and not b.get("descartado")
                      and not b.get("recusado")]
            descart = [b for b in bl if b.get("descartado") or b.get("recusado")]
            fixos = [b for b in bl if b["fixo"]]
            decl = a.get("n_esperado") or 0
            achados_tot += len(moveis); declarados_tot += int(decl or 0)
            brutos_tot += len(moveis) + len(descart)
            linhas.append(f"{rot:<12}{a.get('nome'):<10}{len(moveis):>9}"
                          f"{len(moveis) + len(descart):>8}"
                          f"{decl if decl else '-':>11}{len(fixos):>8}")
            desenhar_forma_cv(vis, a, (0, 140, 255), 2)
            for z in (a.get("zonas") or []):
                desenhar_forma_cv(vis, z, (255, 0, 255), 2)
            for b in moveis:
                cv2.circle(vis, (int(b["x"] + x), int(b["y"] + y)), 9,
                           (0, 0, 255), 2)
            for b in fixos:
                cx_, cy_ = int(b["x"] + x), int(b["y"] + y)
                cv2.line(vis, (cx_ - 6, cy_ - 6), (cx_ + 6, cy_ + 6), (140, 140, 140), 2)
                cv2.line(vis, (cx_ - 6, cy_ + 6), (cx_ + 6, cy_ - 6), (140, 140, 140), 2)
        cv2.imwrite(os.path.join(pasta, f"{base}_m{k}_{rot}_conferencia.jpg"),
                    vis, [int(cv2.IMWRITE_JPEG_QUALITY), 88])

    # trecho curto, na resolucao original e com poucos quadros por segundo
    if com_trecho:
        salto = max(1, int(round(fps / max(1.0, float(fps_trecho)))))
        n_q = int(max(1.0, float(seg_trecho)) * float(fps_trecho))
        q0 = momentos[len(momentos) // 2]
        destino = os.path.join(pasta, f"{base}_trecho.avi")
        vw = cv2.VideoWriter(destino, cv2.VideoWriter_fourcc(*"MJPG"),
                             float(fps_trecho), (info.largura, info.altura))
        escritos = 0
        for i in range(n_q):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(q0 + i * salto))
            ok, qd = cap.read()
            if not ok:
                break
            vw.write(qd if qd.ndim == 3 else cv2.cvtColor(qd, cv2.COLOR_GRAY2BGR))
            escritos += 1
        vw.release()
        linhas += ["", f"trecho: {escritos} quadros a {fps_trecho:g} qps, "
                       f"comecando no minuto {q0 / fps / 60:.1f}, resolucao "
                       f"original"]
    cap.release()

    if declarados_tot:
        razao = brutos_tot / declarados_tot
        linhas += ["", f"taxa de deteccao media: "
                       f"{100.0 * achados_tot / declarados_tot:.1f}% "
                       f"({achados_tot} achados de {declarados_tot} declarados)"]
        if cfg.get("limitar_ao_n", False) or cfg.get("travar_n"):
            linhas += [f"candidatos ANTES do corte por limitar_ao_n: {brutos_tot} "
                       f"({razao:.2f}x o declarado)",
                       "",
                       "A coluna 'achados' e contada DEPOIS do corte por limitar_ao_n, entao a",
                       "taxa acima nunca passa de 100%: e a coluna 'brutos' que diz se o",
                       "detector esta enxergando demais ou de menos."]
            if razao > 1.3:
                linhas += ["",
                           f"  ATENCAO: {razao:.2f}x mais candidatos que insetos declarados.",
                           "  Com mais candidatos que vagas, QUAIS sobrevivem ao corte muda a cada",
                           "  quadro: a identidade troca e cada troca abre uma trilha nova. SUBA o",
                           "  limiar ate os brutos chegarem perto do declarado."]
            elif razao < 0.7:
                linhas += ["",
                           f"  ATENCAO: so {razao:.2f}x o declarado em candidatos. O inseto esta",
                           "  sumindo. BAIXE o limiar, ou confira se ha inseto sob o disco foliar."]
    else:
        linhas += ["", "n_esperado nao foi preenchido: sem ele nao da para "
                       "medir taxa de deteccao. Preencha na aba 2."]

    salvar_config(cfg, os.path.join(pasta, f"{base}_config.yaml"))
    with open(os.path.join(pasta, f"{base}_diagnostico.txt"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(linhas) + "\n")

    tam = sum(os.path.getsize(os.path.join(pasta, f))
              for f in os.listdir(pasta)
              if os.path.isfile(os.path.join(pasta, f)))
    fala(f"[amostra] {base}: {len(os.listdir(pasta))} arquivos, "
         f"{tam / 1e6:.1f} MB")
    return {"filmagem": base, "pasta": pasta, "bytes": tam,
            "momentos": len(momentos),
            "taxa_deteccao_pct": (round(100.0 * achados_tot / declarados_tot, 1)
                                  if declarados_tot else None),
            "candidatos_brutos": brutos_tot,
            "razao_candidatos_declarado": (round(brutos_tot / declarados_tot, 2)
                                           if declarados_tot else None)}


def quadro_util(caminho: str, cfg: Optional[Dict] = None, tentativas: int = 40):
    """Le um quadro que preste, pulando abertura preta ou estourada.

    Os arquivos exportados do editor de video costumam comecar com alguns
    segundos pretos. Detectar arena nesse quadro devolve zero disco e zero
    placa, que foi o que aconteceu em 3 das 31 filmagens auditadas.
    """
    cfg = cfg or {}
    cap = cv2.VideoCapture(caminho)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    inicio = int(cfg.get("quadro_inicial") or 0)
    candidatos = [inicio]
    if total > 1:
        candidatos += list(np.linspace(inicio, max(inicio, total - 1),
                                       min(tentativas, max(2, total))).astype(int))
    melhor, nota_melhor = None, -1.0
    for i in candidatos:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, q = cap.read()
        if not ok:
            continue
        g = cv2.cvtColor(q, cv2.COLOR_BGR2GRAY)
        media = float(g.mean())
        if 30 < media < 245:
            cap.release()
            return q, int(i)
        nota = min(media, 255 - media)
        if nota > nota_melhor:
            melhor, nota_melhor = (q, int(i)), nota
    cap.release()
    if melhor is None:
        return None, -1
    return melhor


def discos_verdes(quadro: np.ndarray, area_min_frac: float = 0.0008,
                  maximo: int = 0, sat_min: int = 25) -> List[Dict]:
    """Discos foliares por cor, com filtro de forma e de borda.

    Sem os filtros, uma marca de caneta na folha de papel ou uma faixa verde na
    borda do enquadramento entra como se fosse mais um disco. Aconteceu em 3 das
    31 filmagens auditadas, que apareceram com 5 discos.

    Criterios: o componente precisa ser aproximadamente redondo, nao pode
    encostar na borda da imagem e precisa ter pelo menos 40% da area mediana dos
    maiores componentes.
    """
    h, w = quadro.shape[:2]
    # Saturacao minima 25, nao 40: no oitavo dia depois da aplicacao a folha
    # perde cor e o disco fica quase cinza. Com o corte em 40, tres dos doze
    # discos de uma filmagem real deixaram de ser encontrados. Em 25 os doze
    # aparecem, e a montagem antiga de quatro placas continua igual.
    # sat_min e parametro desde 14/09/2026: em disco envelhecido a folha fica
    # acinzentado e 3 dos 12 nao passavam em 25. Quem chama pode baixar o piso
    # numa segunda tentativa; os filtros de redondeza, preenchimento e borda
    # continuam valendo, entao baixar o piso nao abre a porta para o plastico.
    hsv = cv2.cvtColor(quadro, cv2.COLOR_BGR2HSV)
    verde = cv2.inRange(hsv, (20, int(sat_min), 40), (100, 255, 255))
    verde = cv2.morphologyEx(verde, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    verde = cv2.morphologyEx(verde, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    n, _, st, cen = cv2.connectedComponentsWithStats(verde, 8)
    brutos = []
    for i in range(1, n):
        a = float(st[i, cv2.CC_STAT_AREA])
        if a < h * w * area_min_frac:
            continue
        x, y = int(st[i, cv2.CC_STAT_LEFT]), int(st[i, cv2.CC_STAT_TOP])
        bw, bh = int(st[i, cv2.CC_STAT_WIDTH]), int(st[i, cv2.CC_STAT_HEIGHT])
        if x <= 1 or y <= 1 or x + bw >= w - 1 or y + bh >= h - 1:
            continue                      # encosta na borda do enquadramento
        if not (0.70 <= bw / max(1, bh) <= 1.43):
            continue                      # nao e redondo
        if a / max(1, bw * bh) < 0.65:    # nao preenche o retangulo
            continue
        brutos.append({"x": float(cen[i][0]), "y": float(cen[i][1]),
                       "raio": float(math.sqrt(a / math.pi)), "area": a})
    if not brutos:
        return []
    brutos.sort(key=lambda d: d["area"], reverse=True)
    referencia = float(np.median([d["area"] for d in brutos[:4]]))
    discos = [d for d in brutos if d["area"] >= 0.40 * referencia]
    if maximo:
        discos = discos[:maximo]
    return ordenar_em_grade(discos)


def ordenar_em_grade(itens: List[Dict]) -> List[Dict]:
    """Ordena as arenas por linha e depois por coluna, como se le uma pagina.

    A ordenacao ingenua, por faixa fixa de altura, troca placa3 com placa4
    quando as duas ficam a alturas ligeiramente diferentes. Isso apareceu na
    auditoria: em algumas filmagens a placa de baixo a esquerda era a 4 e em
    outras era a 3, o que embaralharia o tratamento na hora de juntar tudo.

    Aqui as linhas sao formadas por proximidade: uma nova linha comeca quando o
    salto em y passa de um diametro de disco.
    """
    if not itens:
        return itens
    r = float(np.median([i.get("raio", 1.0) for i in itens]))
    ordenados = sorted(itens, key=lambda d: d["y"])
    linhas, atual = [], [ordenados[0]]
    for a in ordenados[1:]:
        if a["y"] - atual[-1]["y"] > 2.0 * r:
            linhas.append(atual)
            atual = [a]
        else:
            atual.append(a)
    linhas.append(atual)
    saida = []
    for linha in linhas:
        saida += sorted(linha, key=lambda d: d["x"])
    return saida


def raio_inicial_da_placa(discos: List[Dict]) -> float:
    """Chute do raio da placa, a partir do espacamento entre as arenas.

    O ajuste radial precisa de uma faixa de busca, e um chute fixo em multiplos
    do raio do disco nao serve: no ensaio de placa de 150 mm a razao entre placa
    e disco foi 3,75, e no de 12 arenas pequenas foi 2,6. Um chute de 3,6 na
    segunda montagem invade a placa vizinha.

    Como as placas ficam encostadas ou quase, metade da distancia entre centros
    de arenas vizinhas e um limite superior natural para o raio, e nao depende de
    nenhuma suposicao sobre o tamanho do disco. Com uma arena so, cai no
    multiplo do disco.
    """
    if len(discos) < 2:
        return float(discos[0]["raio"]) * 3.2 if discos else 0.0
    P = np.array([[d["x"], d["y"]] for d in discos], dtype=float)
    vizinhos = []
    for i in range(len(P)):
        d = np.hypot(P[:, 0] - P[i, 0], P[:, 1] - P[i, 1])
        d[i] = np.inf
        vizinhos.append(float(d.min()))
    return float(np.median(vizinhos)) / 2.0


def raios_seguros_por_vizinhanca(discos: List[Dict], margem: float = 0.97) -> List[float]:
    """Limite superior de raio de placa, UM POR ARENA, que nao invade a vizinha.

    Substitui o uso de raio_inicial_da_placa (que tira a MEDIANA das distancias
    e por isso nao protege os pares mais apertados da grade) quando cada arena
    pode ter seu proprio raio: aqui cada arena usa metade da distancia ate o
    SEU vizinho mais proximo, com uma pequena folga (margem < 1) para nao
    deixar os circulos exatamente tangentes. Uma bandeja com espacamento
    irregular (canto vs meio, por exemplo) fica com placas de tamanhos ligeira-
    mente diferentes em pixels, mas nenhuma invade a outra, e as bem espacadas
    nao ficam artificialmente pequenas por causa de um par apertado em outro
    canto da bandeja.
    """
    if not discos:
        return []
    if len(discos) < 2:
        return [float(discos[0]["raio"]) * 3.2]
    P = np.array([[d["x"], d["y"]] for d in discos], dtype=float)
    saida = []
    for i in range(len(P)):
        d = np.hypot(P[:, 0] - P[i, 0], P[:, 1] - P[i, 1])
        d[i] = np.inf
        saida.append(float(d.min()) / 2.0 * margem)
    return saida


def ajustar_circulo_por_bordas(cinza: np.ndarray, cx: float, cy: float,
                               rmin: float, rmax: float,
                               voltas: int = 4) -> Tuple[float, float, float]:
    """Ajusta o circulo da placa por busca radial de borda.

    A transformada de Hough falha na placa de Petri transparente: a parede quase
    nao tem contraste e o que ela produz sao arcos curtos. Aqui, partindo do
    centro do disco foliar, o metodo caminha em 360 raios, marca em cada um o
    ponto de maior variacao de brilho na faixa de raio esperada, descarta a
    metade mais fraca e ajusta um circulo por minimos quadrados. Repete algumas
    vezes, cada uma com a faixa mais estreita ao redor do raio encontrado.
    """
    g = cv2.GaussianBlur(cinza.astype(np.float32), (5, 5), 0)
    alt, lar = g.shape[:2]
    for _ in range(max(1, voltas)):
        pts = []
        for th in np.linspace(0, 2 * np.pi, 360, endpoint=False):
            rs = np.arange(rmin, rmax, 0.5)
            xs = cx + rs * np.cos(th)
            ys = cy + rs * np.sin(th)
            ok = (xs > 1) & (xs < lar - 2) & (ys > 1) & (ys < alt - 2)
            if ok.sum() < 10:
                continue
            xs, ys = xs[ok], ys[ok]
            v = cv2.remap(g, xs.astype(np.float32).reshape(-1, 1),
                          ys.astype(np.float32).reshape(-1, 1),
                          cv2.INTER_LINEAR).ravel()
            d = np.abs(np.diff(v))
            if not len(d):
                continue
            k = int(np.argmax(d))
            pts.append((xs[k], ys[k], d[k]))
        if len(pts) < 30:
            break
        P = np.array(pts, dtype=float)
        P = P[P[:, 2] >= np.percentile(P[:, 2], 40)]
        x, y = P[:, 0], P[:, 1]
        A = np.c_[x, y, np.ones(len(x))]
        b = x ** 2 + y ** 2
        try:
            sol, *_ = np.linalg.lstsq(A, b, rcond=None)
        except np.linalg.LinAlgError:
            break
        cx, cy = sol[0] / 2.0, sol[1] / 2.0
        r = math.sqrt(max(1e-6, sol[2] + cx ** 2 + cy ** 2))
        rmin, rmax = max(10.0, r - 45.0), r + 45.0
    return float(cx), float(cy), float((rmin + rmax) / 2.0)


def detectar_arenas(caminho: str, cfg: Dict, destino_png: str) -> List[Dict]:
    """Acha as placas de Petri (circulos grandes) e os discos foliares (verdes).

    A deteccao do disco usa cor, o que e muito mais confiavel que geometria.
    Sempre confira o PNG gerado antes de rodar o ensaio inteiro.
    """
    quadro, _ = quadro_util(caminho, cfg)
    if quadro is None:
        sys.exit("Nao foi possivel ler nenhum quadro utilizavel.")
    quadro = _preparar(quadro, cfg)
    h, w = quadro.shape[:2]

    # --- discos foliares: verde em HSV, com filtro de forma e de borda -----
    achados = discos_verdes(quadro, maximo=int(cfg.get("max_arenas") or 0))
    discos = [{"x": int(round(d["x"])), "y": int(round(d["y"])),
               "raio": int(round(d["raio"]))} for d in achados]

    # --- placas: ajuste radial partindo do centro de cada disco ------------
    cinza = cv2.cvtColor(quadro, cv2.COLOR_BGR2GRAY)
    arenas: List[Dict] = []
    r0_comum = raio_inicial_da_placa(discos)
    for i, d in enumerate(discos, start=1):
        # Chute inicial pelo espacamento entre arenas, nao por multiplo do disco:
        # a razao placa/disco muda de montagem para montagem.
        r0 = r0_comum or float(d["raio"]) * 3.2
        cx, cy, r = ajustar_circulo_por_bordas(
            cinza, float(d["x"]), float(d["y"]), max(10.0, r0 * 0.7), r0 * 1.15)
        limite = float(d["raio"]) * 1.5
        if (not np.isfinite(r) or r < d["raio"] * 1.8 or r > min(h, w) * 0.45
                or math.hypot(cx - d["x"], cy - d["y"]) > limite):
            cx, cy, r = float(d["x"]), float(d["y"]), float(d["raio"]) * 3.2
        placa = {"x": int(round(cx)), "y": int(round(cy)), "raio": int(round(r))}
        arenas.append({
            "nome": f"placa{i}",
            "tipo": "circulo",
            "x": placa["x"], "y": placa["y"],
            "raio": int(placa["raio"] * 0.94),   # margem para excluir a borda
            "zonas": [{"nome": "disco", "tipo": "circulo",
                       "x": d["x"], "y": d["y"], "raio": d["raio"]}],
        })

    # --- PNG de conferencia ------------------------------------------------
    vis = quadro.copy()
    for a in arenas:
        cv2.circle(vis, (a["x"], a["y"]), a["raio"], (0, 140, 255), 3)
        cv2.putText(vis, a["nome"], (a["x"] - a["raio"], a["y"] - a["raio"] - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 140, 255), 2)
        for z in a["zonas"]:
            cv2.circle(vis, (z["x"], z["y"]), z["raio"], (255, 0, 255), 2)
    cv2.imwrite(destino_png, vis)
    print(f"[arena] {len(arenas)} arena(s) detectada(s). Confira {destino_png}")
    return arenas


# ---------------------------------------------------------------------------
# Fundo (metodo alternativo, para inseto que se move bastante)
# ---------------------------------------------------------------------------

def estimar_fundo(caminho: str, cfg: Dict, n_amostras: Optional[int] = None,
                  verbose: bool = True) -> np.ndarray:
    info = ler_info(caminho)
    n = int(n_amostras or cfg.get("fundo_n_amostras") or 60)
    ini = int(cfg.get("quadro_inicial") or 0)
    fim = int(cfg.get("quadro_final") or (info.n_quadros - 1))
    fim = max(fim, ini + 1)
    indices = np.linspace(ini, fim, num=min(n, max(2, fim - ini)), dtype=int)
    cap = cv2.VideoCapture(caminho)
    amostras = []
    for i in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, q = cap.read()
        if ok:
            q = _preparar(q, cfg)
            amostras.append(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY) if q.ndim == 3 else q)
    cap.release()
    if not amostras:
        sys.exit("Nao foi possivel amostrar quadros para estimar o fundo.")
    pilha = np.stack(amostras)
    if str(cfg.get("fundo_metodo", "percentil")).lower() == "mediana":
        fundo, desc = np.median(pilha, axis=0), "mediana"
    else:
        q = float(cfg.get("fundo_percentil") or 92)
        if not cfg.get("inseto_escuro", True):
            q = 100 - q
        fundo, desc = np.percentile(pilha, q, axis=0), f"percentil {q:.0f}"
    if verbose:
        print(f"[fundo] {desc} de {len(amostras)} quadros amostrados")
    return fundo.astype(np.uint8)


def fundo_estatico(caminho: str, cfg: Dict, n_amostras: int = 120,
                   verbose: bool = True, ini: Optional[int] = None,
                   fim: Optional[int] = None) -> np.ndarray:
    """Mediana temporal da filmagem inteira: a cena que nao muda.

    Serve para separar inseto de sujeira. A mediana de um pixel ao longo de
    duas horas e o valor que aquele pixel tem na maior parte do tempo. Um cisco,
    uma gota de condensacao ou a borda do disco foliar ficam parados, entao
    entram na mediana e o quadro fica identico a ela naquele ponto. Um inseto
    passa por cada pixel uma fracao pequena do tempo, entao nao entra na
    mediana, e o quadro difere dela onde ele esta - inclusive quando ele para
    por alguns minutos.

    E diferente de estimar_fundo, que devolve um percentil alto (a placa vazia,
    clara) para servir de referencia de subtracao. Aqui a mediana e usada como
    mascara de objeto permanente, nao como fundo a subtrair.

    Foi medido em filmagens de validacao: metade das placas nao tinha inseto nenhum
    sendo seguido, so um ponto parado que ocupava a mesma celula de 1 mm em ate
    100% dos quadros e respondia por ate 98% das deteccoes daquela placa.
    """
    info = ler_info(caminho)
    if ini is None:
        ini = int(cfg.get("quadro_inicial") or 0)
    if fim is None:
        fim = int(cfg.get("quadro_final") or (info.n_quadros - 1))
    fim = min(int(fim), int(info.n_quadros - 1)) if info.n_quadros else int(fim)
    fim = max(fim, ini + 1)
    n = max(9, int(n_amostras))
    indices = np.linspace(ini, fim, num=min(n, max(2, fim - ini)), dtype=int)
    cap = cv2.VideoCapture(caminho)
    amostras = []
    for i in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, q = cap.read()
        if not ok:
            continue
        q = _preparar(q, cfg)
        amostras.append(cv2.cvtColor(q, cv2.COLOR_BGR2GRAY) if q.ndim == 3 else q)
    cap.release()
    if not amostras:
        sys.exit("Nao foi possivel amostrar quadros para a mediana temporal.")
    med = np.median(np.stack(amostras), axis=0).astype(np.uint8)
    if verbose:
        print(f"[fundo estatico] mediana de {len(amostras)} quadros entre os "
              f"quadros {ini} e {fim}")
    return med


def cena_inicial(caminho: str, cfg: Dict, info, log=None) -> Optional[np.ndarray]:
    """Mediana dos primeiros cena_inicio_min minutos da filmagem, ou None.

    None quando a chave esta zerada, quando a cena permanente esta desligada,
    ou quando o trecho lido comeca DENTRO desses primeiros minutos (ai as duas
    cenas seriam quase a mesma e nao separariam nada; o motor avisa).
    """
    fala = log or (lambda m: print(m, flush=True))
    m = float(cfg.get("cena_inicio_min") or 0.0)
    if m <= 0 or not cfg.get("usar_fundo_estatico", True):
        return None
    fps = float(info.fps or 30.0)
    fim = int(round(m * 60.0 * fps)) - 1
    ini_trecho = int(cfg.get("quadro_inicial") or 0)
    if ini_trecho <= fim:
        fala(f"[cena inicial] AVISO: o trecho lido comeca no minuto "
             f"{ini_trecho / fps / 60:.1f}, dentro dos primeiros {m:g} min; a cena "
             f"inicial nao separa inseto parado de sujeira. Seguindo sem ela: "
             f"inseto parado o trecho inteiro sai como objeto permanente.")
        return None
    cena = fundo_estatico(caminho, cfg, int(cfg.get("estatico_n_amostras") or 120),
                          verbose=False, ini=0, fim=fim)
    fala(f"[cena inicial] mediana dos primeiros {m:g} min (quadros 0 a {fim}): "
         f"objeto que ja estava la e sujeira; objeto que apareceu depois e ficou "
         f"parado e inseto imovel")
    return cena


def _sigma_robusto(v: np.ndarray) -> float:
    """Desvio padrao resistente a valor extremo, via desvio absoluto mediano."""
    if v.size == 0:
        return 1.0
    med = float(np.median(v))
    mad = float(np.median(np.abs(v - med)))
    return max(1.0, 1.4826 * mad)


# ---------------------------------------------------------------------------
# Deteccao
# ---------------------------------------------------------------------------

def aplicar_escala(cfg: Dict) -> Dict:
    """Converte os parametros dados em milimetros para pixels.

    Motivo: a altura da camera mudou entre as sessoes de gravacao. Nas 31
    filmagens auditadas o mm por pixel foi de 0,28 a 0,46, ou seja, o mesmo
    inseto ocupa 24 px numa filmagem e 64 px em outra. Um limiar de area fixo em
    pixels corta insetos pequenos numa gravacao e aceita sujeira em outra.

    Medido nas 31 filmagens: a area mediana do inseto varia 31,5% quando
    expressa em pixels e apenas 11,6% quando expressa em milimetros quadrados.
    Por isso os limites de tamanho passam a ser declarados em mm e convertidos
    aqui, usando o mm_por_pixel daquela filmagem.

    Sem mm_por_pixel, ou com usar_escala_mm desligado, nada muda.
    """
    mmpx = cfg.get("mm_por_pixel")
    if not mmpx or not cfg.get("usar_escala_mm", True):
        return cfg
    try:
        mmpx = float(mmpx)
    except (TypeError, ValueError):
        return cfg
    if mmpx <= 0:
        return cfg
    c = dict(cfg)
    px2_por_mm2 = 1.0 / (mmpx ** 2)
    if c.get("area_min_mm2") is not None:
        c["area_min_px"] = max(1.0, float(c["area_min_mm2"]) * px2_por_mm2)
    if c.get("area_max_mm2") is not None:
        c["area_max_px"] = float(c["area_max_mm2"]) * px2_por_mm2
    # Peneira grossa ANTES do classificador, quando declarada em mm2. Existe
    # porque a janela alargada (area_min * 0,35 a area_max * 3) deixa entrar
    # objeto que nao tem tamanho de inseto. Ver o bloco em detectar_blobs.
    if c.get("area_clf_min_mm2") is not None:
        c["area_clf_min_px"] = max(1.0, float(c["area_clf_min_mm2"]) * px2_por_mm2)
    if c.get("area_clf_max_mm2") is not None:
        c["area_clf_max_px"] = float(c["area_clf_max_mm2"]) * px2_por_mm2
    if c.get("blackhat_kernel_mm"):
        k = int(round(float(c["blackhat_kernel_mm"]) / mmpx))
        c["blackhat_kernel"] = max(3, k if k % 2 else k + 1)
    if c.get("desloc_min_mm") is not None:
        c["desloc_min_px"] = float(c["desloc_min_mm"]) / mmpx
    if c.get("dist_max_mm"):
        c["dist_max_px"] = float(c["dist_max_mm"]) / mmpx
    return c


# ---------------------------------------------------------------------------
# Classificador de blob (inseto x ruido)
#
# Por que existe: o blackhat com limiar permissivo acha de 19 a 35 candidatos
# por placa onde ha 10 insetos. Cortar pelos maiores nao resolve, porque parte
# do que sobra e cisco grande e parte do que se perde e inseto fraco sobre a
# folha. O classificador julga cada candidato pela forma, pelo contraste
# normalizado da propria regiao e pelo recorte de 9 mm em volta dele.
#
# O modelo e um conjunto de arvores exportado para arrays numpy: roda com numpy
# e OpenCV, sem scikit-learn. As 22 medidas de blob e as 14 do recorte tem de
# ser montadas EXATAMENTE como no extrator de amostras que gerou o treino, e e
# so por isso que este bloco e tao literal.
# ---------------------------------------------------------------------------

LADO_RECORTE = 28

NOMES_MEDIDAS_CLF = [
    'area_mm2', 'comprimento_mm', 'espessura_mm', 'alongamento', 'extensao',
    'solidez', 'circularidade', 'z_contraste', 'contraste_medio_n',
    'desvio_fundo_n', 'blackhat_med_n', 'blackhat_max_n', 'blackhat_p90_n',
    'dif_cena_med_n', 'dif_cena_max_n', 'dentro_do_disco', 'dist_centro_mm',
    'dist_borda_placa_mm', 'dist_borda_disco_mm', 'verde_relativo',
    'area_sobre_kernel', 'nivel_sobre_fundo',
]

_YY_R, _XX_R = np.mgrid[0:LADO_RECORTE, 0:LADO_RECORTE]
_RAD_R = np.sqrt((_YY_R - 13.5) ** 2 + (_XX_R - 13.5) ** 2)
_ANEIS_R = [((_RAD_R >= a) & (_RAD_R < b)) for a, b in
            ((0, 2.5), (2.5, 5), (5, 8), (8, 11), (11, 15))]
_ESQ_R = _XX_R < 13.5
_CIMA_R = _YY_R < 13.5


def recorte_fisico(cinza: np.ndarray, cxb: float, cyb: float, mm_px: float,
                   recorte_mm: float = 9.0, lado: int = LADO_RECORTE) -> np.ndarray:
    """Recorte de tamanho FISICO fixo, reamostrado para lado x lado.

    Fisico, e nao em pixels, para o inseto ter o mesmo tamanho no recorte nos
    dois enquadramentos do acervo (0,29 e 0,46 mm/px). Um recorte de 28 px crus
    conteria meio inseto num e quatro insetos no outro.
    """
    jan = max(int(round(recorte_mm / max(mm_px, 1e-9))), 8)
    m = jan // 2
    h, w = cinza.shape
    x, y = int(round(cxb)), int(round(cyb))
    x0, y0 = max(0, x - m), max(0, y - m)
    x1, y1 = min(w, x0 + jan), min(h, y0 + jan)
    x0, y0 = max(0, x1 - jan), max(0, y1 - jan)
    r = cinza[y0:y1, x0:x1]
    if r.shape != (jan, jan):
        r = cv2.copyMakeBorder(r, 0, jan - r.shape[0], 0, jan - r.shape[1],
                               cv2.BORDER_REPLICATE)
    interp = cv2.INTER_AREA if jan > lado else cv2.INTER_LINEAR
    return cv2.resize(r, (lado, lado), interpolation=interp)


_ANEIS_PL = [m.ravel() for m in _ANEIS_R]
_ESQ_PL = _ESQ_R.ravel()
_CIMA_PL = _CIMA_R.ravel()


def _sobel_pilha(G: np.ndarray):
    """Sobel 3x3 de cada recorte, empilhado.

    O laco em Python continua aqui de proposito. Escrever o Sobel em numpy
    sobre a pilha inteira sai 1,6 vezes mais rapido, mas NAO da o mesmo numero:
    a ordem de soma muda e aparecem diferencas de 4e-06 em float32, que
    atravessam algum limiar de arvore e mudam a probabilidade de um candidato
    em ate 0,04. Em 20.000 candidatos reais nenhuma decisao virou, mas o modelo
    tem de dar exatamente o que deu no treino, e o cv2.Sobel de um recorte de
    28x28 custa 0,005 ms: nao ha o que economizar aqui. O que era caro eram as
    quinze operacoes de numpy em volta, e essas sim sairam do laco.
    """
    n = len(G)
    gx = np.empty_like(G)
    gy = np.empty_like(G)
    for i in range(n):
        cv2.Sobel(G[i], cv2.CV_32F, 1, 0, ksize=3, dst=gx[i])
        cv2.Sobel(G[i], cv2.CV_32F, 0, 1, ksize=3, dst=gy[i])
    return gx, gy


def medidas_do_recorte(R: np.ndarray) -> np.ndarray:
    """14 numeros por recorte 28x28, calculados para a pilha inteira de uma vez.

    Separam BLOB de BORDA: a borda do disco e escura de um lado e clara do
    outro, com gradiente coerente numa direcao; o inseto e escuro no meio e
    claro em volta, simetrico. A coerencia do tensor de estrutura foi a segunda
    caracteristica mais importante do modelo.

    Era um laco em Python sobre os recortes, com quinze operacoes de numpy em
    matrizes de 28x28 cada uma: o custo era quase todo chamada de funcao, nao
    conta. O Sobel continua sendo feito recorte a recorte pelo OpenCV (ver
    _sobel_pilha); o resto saiu do laco.

    RESSALVA HONESTA: nao e identico bit a bit. Somar uma linha de matriz e
    somar um vetor solto dao resultados que diferem na ultima casa do float32
    (ate 3e-05 nas 14 medidas), e uma diferenca dessas as vezes atravessa um
    limiar de arvore. Conferido em 120.000 candidatos reais do acervo: UMA
    decisao mudou (0,0008%), num candidato que o modelo pontuava perto de 0,5,
    ou seja um em que ele proprio esta indeciso. Nenhuma das duas versoes e
    "a certa": diferem por arredondamento. O que importa e usar a mesma daqui
    em diante, e e o que passa a acontecer.
    """
    R = np.asarray(R)
    n = len(R)
    out = np.zeros((n, 14), np.float32)
    if n == 0:
        return out
    G = R.astype(np.float32)
    F = G.reshape(n, -1)
    med = np.median(F, axis=1)[:, None]
    mad = np.maximum(1.4826 * np.median(np.abs(F - med), axis=1), 1.0)[:, None]
    Fn = (F - med) / mad
    perfis = np.stack([Fn[:, m].mean(axis=1) for m in _ANEIS_PL], axis=1)
    out[:, 0:5] = perfis
    out[:, 5] = perfis[:, 0] - perfis[:, 4]
    out[:, 6] = Fn[:, _ANEIS_PL[1]].std(axis=1)
    Gn = np.ascontiguousarray(Fn.reshape(n, LADO_RECORTE, LADO_RECORTE))
    gx, gy = _sobel_pilha(Gn)
    Jxx = (gx * gx).mean(axis=(1, 2))
    Jyy = (gy * gy).mean(axis=(1, 2))
    Jxy = (gx * gy).mean(axis=(1, 2))
    tr = Jxx + Jyy
    disc = np.sqrt(np.maximum(tr * tr / 4 - (Jxx * Jyy - Jxy * Jxy), 0))
    l1 = tr / 2 + disc
    l2 = np.maximum(tr / 2 - disc, 1e-6)
    out[:, 7] = (l1 - l2) / np.maximum(l1 + l2, 1e-6)
    out[:, 8] = np.log1p(tr)
    out[:, 9] = Fn[:, _ESQ_PL].mean(axis=1) - Fn[:, ~_ESQ_PL].mean(axis=1)
    out[:, 10] = Fn[:, _CIMA_PL].mean(axis=1) - Fn[:, ~_CIMA_PL].mean(axis=1)
    out[:, 11] = Fn.min(axis=1)
    out[:, 12] = (Fn < -2).mean(axis=1)
    out[:, 13] = Gn[:, 10:18, 10:18].mean(axis=(1, 2))
    return out


def medidas_do_blob(lab: np.ndarray, i: int, st, ce, cinza: np.ndarray,
                    bgr: Optional[np.ndarray], blackhat: np.ndarray,
                    cena: Optional[np.ndarray], geo: Dict, mm_px: float,
                    kernel_px: float, p_norm: float) -> List[float]:
    """As 22 medidas de blob, na ordem de NOMES_MEDIDAS_CLF.

    p_norm e o percentil 99,5 da resposta do blackhat na REGIAO do candidato
    (dentro ou fora do disco) medido SEM a faixa em volta da borda do disco,
    com piso 4. Tudo que e contraste e dividido por ele: e isso que torna as
    medidas comparaveis entre placas, entre filmagens e entre enquadramentos.
    """
    x0 = int(st[cv2.CC_STAT_LEFT]); y0 = int(st[cv2.CC_STAT_TOP])
    w = int(st[cv2.CC_STAT_WIDTH]); h = int(st[cv2.CC_STAT_HEIGHT])
    a = float(st[cv2.CC_STAT_AREA])
    cxb, cyb = float(ce[0]), float(ce[1])

    sub = (lab[y0:y0 + h, x0:x0 + w] == i)
    g_sub = cinza[y0:y0 + h, x0:x0 + w].astype(np.float32)
    bh_sub = blackhat[y0:y0 + h, x0:x0 + w].astype(np.float32)
    pix = g_sub[sub]
    bh_pix = bh_sub[sub]
    if cena is not None:
        ce_sub = cena[y0:y0 + h, x0:x0 + w].astype(np.float32)
        dif_cena = np.abs(g_sub - ce_sub)[sub]
    else:
        dif_cena = np.zeros(1, np.float32)

    # fundo local: anel de 8 px em volta da caixa, sem o proprio blob
    p = 8
    ya, yb = max(0, y0 - p), min(cinza.shape[0], y0 + h + p)
    xa, xb = max(0, x0 - p), min(cinza.shape[1], x0 + w + p)
    anel = cinza[ya:yb, xa:xb].astype(np.float32)
    mm = (lab[ya:yb, xa:xb] == i)
    fundo = float(np.median(anel[~mm])) if int((~mm).sum()) > 10 else float(np.median(anel))

    cnt, _ = cv2.findContours(sub.astype(np.uint8), cv2.RETR_EXTERNAL,
                              cv2.CHAIN_APPROX_SIMPLE)
    if cnt:
        c0 = max(cnt, key=cv2.contourArea)
        per = cv2.arcLength(c0, True)
        a_hull = max(cv2.contourArea(cv2.convexHull(c0)), 1.0)
        solidez = min(a / a_hull, 1.0)
        circ = min(4 * np.pi * a / max(per * per, 1.0), 1.0)
        if len(c0) >= 5:
            (_, _), (eixo1, eixo2), _ = cv2.fitEllipse(c0)
            comp, esp = max(eixo1, eixo2), max(min(eixo1, eixo2), 1e-3)
        else:
            comp, esp = float(max(w, h)), float(max(min(w, h), 1))
    else:
        solidez, circ, comp, esp = 1.0, 1.0, float(max(w, h)), float(max(min(w, h), 1))

    cx, cy, r = geo.get("cx"), geo.get("cy"), geo.get("r")
    dist_centro = math.hypot(cxb - cx, cyb - cy) if cx is not None else 0.0
    r = float(r) if r else 0.0
    if geo.get("dr"):
        dist_disco = math.hypot(cxb - geo["dx"], cyb - geo["dy"]) - float(geo["dr"])
        dentro = 1.0 if dist_disco < 0 else 0.0
    else:
        dist_disco, dentro = 999.0 / max(mm_px, 1e-9), 0.0

    if bgr is not None and bgr.ndim == 3:
        b_, g_, r_ = [bgr[y0:y0 + h, x0:x0 + w, j].astype(np.float32)[sub].mean()
                      for j in range(3)]
        verde_rel = float(g_ - 0.5 * (b_ + r_))
    else:
        verde_rel = 0.0

    pn = max(float(p_norm), 4.0)
    return [
        a * mm_px ** 2, comp * mm_px, esp * mm_px, float(comp / esp),
        a / max(w * h, 1), solidez, float(circ),
        float(fundo - pix.min()) / pn,                       # z_contraste
        float(fundo - pix.mean()) / pn,
        float(pix.std()) / pn,
        float(bh_pix.mean()) / pn,
        float(bh_pix.max()) / pn,
        float(np.percentile(bh_pix, 90)) / pn,
        float(dif_cena.mean()) / pn,
        float(dif_cena.max()) / pn,
        dentro,
        float(dist_centro * mm_px),
        float((r - dist_centro) * mm_px),
        float(np.clip(dist_disco * mm_px, -40.0, 60.0)),
        verde_rel,
        a / max(np.pi * (kernel_px / 2.0) ** 2, 1.0),
        float(pix.mean()) / max(fundo, 1.0),
    ]


class ClassificadorBlob:
    """Conjunto de arvores exportado para numpy. Nao precisa de scikit-learn.

    As 400 arvores sao percorridas TODAS AO MESMO TEMPO, e nao uma de cada vez.
    Nao e detalhe de estilo: medido num quadro real do acervo, a descida arvore
    por arvore levava 53 ms por placa e respondia por dois tercos do custo da
    deteccao, quase tudo em overhead de chamada do numpy sobre vetores de 100
    elementos. Percorrendo em bloco, sao 14 iteracoes sobre uma matriz
    (candidatos x arvores) em vez de 400 lacos de 14. O resultado e identico,
    bit a bit.
    """

    def __init__(self, caminho: str, corte: float = 0.5):
        M = np.load(caminho)
        self.M = {k: M[k] for k in M.files}
        self.corte = float(corte)
        self.caminho = caminho
        # matrizes (K arvores x N nos), preparadas uma vez
        self._feat = np.ascontiguousarray(self.M['feat'], np.intp)
        self._lim = np.ascontiguousarray(self.M['limiar'], np.float64)
        self._esq = np.ascontiguousarray(self.M['esq'], np.intp)
        self._dir = np.ascontiguousarray(self.M['dir'], np.intp)
        self._folha = np.ascontiguousarray(self.M['folha'], bool)
        self._fe = np.ascontiguousarray(self.M['falta_esq'], bool)
        self._valor = np.ascontiguousarray(self.M['valor'], np.float64)
        self._K = self._feat.shape[0]
        self._ik = np.arange(self._K)[None, :]
        self._base = float(self.M['baseline'][0])

    def pontuar(self, medidas, recortes) -> np.ndarray:
        if len(medidas) == 0:
            return np.zeros(0, np.float64)
        Xf = np.hstack([np.asarray(medidas, np.float32),
                        medidas_do_recorte(np.asarray(recortes))]).astype(np.float32)
        return self.pontuar_medidas(Xf)

    LOTE = 128       # candidatos por bloco na descida em conjunto

    def pontuar_medidas(self, Xf: np.ndarray) -> np.ndarray:
        """Recebe a matriz (n, 36) ja montada.

        Em blocos de LOTE: a descida em conjunto ganha quando o numero de
        candidatos e pequeno, que e o caso do motor (uma placa por vez, algumas
        dezenas de candidatos), e perde quando e grande, porque recalcula todas
        as arvores a cada nivel. Com bloco fixo fica no regime bom sempre.
        """
        n = len(Xf)
        if n == 0:
            return np.zeros(0, np.float64)
        if n > self.LOTE:
            return np.concatenate([self.pontuar_medidas(Xf[i:i + self.LOTE])
                                   for i in range(0, n, self.LOTE)])
        ik = self._ik
        no = np.zeros((n, self._K), np.intp)
        ini = np.arange(n)[:, None]
        for _ in range(64):                     # profundidade maxima, com folga
            ativo = ~self._folha[ik, no]
            if not ativo.any():
                break
            v = Xf[ini, self._feat[ik, no]]
            vai_esq = np.where(np.isnan(v), self._fe[ik, no],
                               v <= self._lim[ik, no])
            prox = np.where(vai_esq, self._esq[ik, no], self._dir[ik, no])
            no = np.where(ativo, prox, no)
        s = self._base + self._valor[ik, no].sum(axis=1)
        return 1.0 / (1.0 + np.exp(-s))


_CLF_CACHE: Dict[str, object] = {}


def caminho_do_classificador(cfg: Dict) -> str:
    """Onde esta o classificador_inseto.npz.

    O config guarda um caminho absoluto (C:\\Users\\<nome>\\...). Em outra
    maquina, com outro nome de usuario ou outra pasta do OneDrive, esse caminho
    nao existe. Antes de desistir, procura um arquivo de mesmo nome ao lado do
    proprio motor: e la que ele e instalado. Sem isto a leitura seguiria em
    silencio com o criterio de area, e o resultado nao seria o do
    classificador.
    """
    aqui = os.path.dirname(os.path.abspath(__file__))
    cam = cfg.get("classificador_npz")
    if not cam:
        return os.path.join(aqui, "classificador_inseto.npz")
    if os.path.exists(cam):
        return cam
    local = os.path.join(aqui, str(cam).replace("\\", "/").split("/")[-1])
    if os.path.exists(local):
        return local
    return cam


def obter_classificador(cfg: Dict, log=None):
    """Carrega o classificador uma vez por caminho. Devolve None se nao der.

    Falhar aqui NAO interrompe a leitura: o motor volta ao criterio antigo (area,
    extensao e n_esperado) e avisa uma vez. Um classificador ausente nao pode
    derrubar uma rodada de 6 horas.
    """
    if not cfg.get("usar_classificador"):
        return None
    caminho = caminho_do_classificador(cfg)
    chave = os.path.abspath(caminho)
    if chave in _CLF_CACHE:
        return _CLF_CACHE[chave]
    fala = log or (lambda m: print(m, flush=True))
    try:
        clf = ClassificadorBlob(caminho, float(cfg.get("classificador_corte") or 0.5))
        fala(f"[deteccao] classificador carregado de {caminho} "
             f"(corte {clf.corte:.2f})")
    except Exception as exc:
        clf = None
        fala(f"[deteccao] AVISO: nao consegui carregar o classificador "
             f"({caminho}): {exc}. Seguindo com o criterio de area.")
    _CLF_CACHE[chave] = clf
    return clf


def detectar_detalhado(recorte: np.ndarray, mascara: np.ndarray, cfg: Dict,
                       fundo_recorte: Optional[np.ndarray] = None,
                       estatico: Optional[np.ndarray] = None,
                       mascara_disco: Optional[np.ndarray] = None,
                       bgr: Optional[np.ndarray] = None,
                       geo: Optional[Dict] = None,
                       mm_px: Optional[float] = None,
                       clf=None,
                       estatico_ini: Optional[np.ndarray] = None,
                       pendentes: Optional[Sequence[Tuple[float, float]]] = None
                       ) -> List[Dict]:
    """Deteccao com tres correcoes para filmagem real, alem do blackhat.

    pendentes (F5, 06/10/2026): posicoes (x, y), no recorte, das trilhas
    ativas que NAO foram vistas no quadro anterior. So tem efeito com
    resgate_perdida_fator ligado.

    1. LIMIAR POR ARENA. O limiar era um numero so para o video inteiro. Numa
       bancada com 12 placas a iluminacao nao e igual em todas, e o resultado
       aparecia como placa em que so metade do circulo tinha deteccao: a metade
       sombreada nao alcancava o limiar. Aqui o limiar sai da propria
       distribuicao de cada arena (mediana + k desvios robustos), entao cada
       placa e julgada pelo proprio contraste. Dentro e fora do disco sao
       medidos separadamente, porque o disco e mais escuro que o papel e um
       inseto em cima dele tem menos contraste.

    2. OBJETO PERMANENTE. Um blob que coincide com a mediana temporal da
       filmagem nao e inseto: e cisco, gota ou a borda do disco. Ele sai
       marcado como fixo em vez de virar trilha. Sem isso, uma placa sem
       nenhum inseto detectado aparecia com 100% de ocupacao do disco, porque o
       contorno do disco estava sendo lido como inseto parado em cima dele.

    3. ACEITACAO POR EVIDENCIA. Com limiar permissivo aparecem mais candidatos
       do que insetos. Em vez de cortar os maiores, ordena por quanto cada um
       difere da cena permanente e aceita ate n_esperado. Assim a deteccao pode
       ser generosa sem encher a placa de falso positivo.

    Devolve [{x, y, area, fixo, evidencia}, ...] em coordenadas do recorte.
    """
    # v6: o dict recebido (cfg da arena) persiste entre quadros; aplicar_escala
    # devolve copia, entao o estado da suavizacao do limiar (B5) fica no original
    cfg_orig = cfg
    cfg = aplicar_escala(cfg)
    metodo = str(cfg.get("metodo_deteccao", "blackhat")).lower()
    escuro = bool(cfg.get("inseto_escuro", True))
    if mm_px is None:
        mm_px = cfg.get("mm_por_pixel")
    kernel_px = float(cfg.get("blackhat_kernel") or 13)

    if metodo == "fundo" and fundo_recorte is not None:
        realce = (cv2.subtract(fundo_recorte, recorte) if escuro
                  else cv2.subtract(recorte, fundo_recorte))
        realce = cv2.GaussianBlur(realce, (5, 5), 0)
    else:
        k = int(cfg.get("blackhat_kernel") or 13)
        k = k if k % 2 else k + 1
        kernel_px = float(k)
        elem = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        op = cv2.MORPH_BLACKHAT if escuro else cv2.MORPH_TOPHAT
        realce = cv2.morphologyEx(recorte, op, elem)

    # "realce & mascara" no lugar de cv2.bitwise_and(realce, realce, mask=...):
    # identico bit a bit e 600 vezes mais rapido. O caminho com o parametro
    # mask do OpenCV custava 2,5 ms por chamada num recorte de placa, quatro
    # vezes por quadro, e sozinho respondia por um quinto da deteccao.
    realce = realce & mascara

    # ---- F2 (06/10/2026): realce proprio de dentro do disco -----------------
    # So existe quando uma das chaves esta ligada; senao realce_disco e o
    # proprio realce e nada muda. Serve APENAS para formar o candidato dentro
    # do disco: as medidas do classificador continuam saindo do realce da
    # placa (o modelo foi treinado nele).
    realce_disco = realce
    clahe_clip = float(cfg.get("disco_clahe_clip") or 0.0)
    k_disco_mm = float(cfg.get("blackhat_kernel_disco_mm") or 0.0)
    if (metodo != "fundo" and mascara_disco is not None
            and (clahe_clip > 0 or k_disco_mm > 0)):
        base_d = recorte
        if clahe_clip > 0:
            bloco_mm = float(cfg.get("disco_clahe_bloco_mm") or 6.0)
            bloco_px = max(8, int(round(bloco_mm / float(mm_px)))) if mm_px else 16
            n_tiles = max(2, int(round(recorte.shape[1] / float(bloco_px))))
            clahe = cv2.createCLAHE(clipLimit=clahe_clip, tileGridSize=(n_tiles, n_tiles))
            base_d = clahe.apply(recorte)
        k_d = int(cfg.get("blackhat_kernel") or 13)
        if k_disco_mm > 0 and mm_px:
            k_d = int(round(k_disco_mm / float(mm_px)))
        k_d = max(3, k_d if k_d % 2 else k_d + 1)
        elem_d = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_d, k_d))
        op_d = cv2.MORPH_BLACKHAT if escuro else cv2.MORPH_TOPHAT
        realce_disco = cv2.morphologyEx(base_d, op_d, elem_d) & mascara

    # ---- F5 (06/10/2026): trilhas nao vistas neste quadro (resgate local) ----
    resgate_fator = float(cfg.get("resgate_perdida_fator") or 0.0)
    resgate_px = 0
    if pendentes and 0.0 < resgate_fator < 1.0 and mm_px:
        resgate_px = max(2, int(round(float(cfg.get("resgate_raio_mm") or 3.0)
                                      / float(mm_px))))

    # ---- limiar -----------------------------------------------------------
    p995 = {0: 6.0, 1: 6.0}          # normalizador de contraste, por regiao
    dentro_disco = None
    if cfg.get("limiar_por_arena", False):
        kk = float(cfg.get("limiar_k") or 3.0)
        padrao = float(cfg.get("limiar") or 25)
        piso = cfg.get("limiar_piso")
        piso = 3.0 if piso is None else float(piso)
        # v6 (B5): media movel exponencial do limiar por regiao, guardada no
        # dict da arena, que sobrevive de um quadro para o outro
        n_suav = int(cfg.get("limiar_suavizar_quadros") or 0)
        estado_lim = cfg_orig.setdefault("_v6_limiar_ema", {}) if n_suav > 0 else None

        def _binariza(aplicar: np.ndarray, medir: Optional[np.ndarray] = None,
                      onde: int = 0) -> np.ndarray:
            """Limiar tirado do contraste da regiao, aplicado na regiao inteira.

            'aplicar' e onde os candidatos podem aparecer; 'medir' e de onde sai
            a estatistica. Os dois eram a mesma coisa, e por isso a borda do
            disco (o contorno mais forte da imagem) entrava na conta e levantava
            o limiar de dentro do disco a ponto de apagar o inseto sobre a folha.
            """
            base = aplicar if medir is None else medir
            # F2: dentro do disco (onde == 1) o candidato e formado no realce
            # proprio do disco, quando ele existe; fora, no realce da placa
            img = realce_disco if onde == 1 else realce
            v = img[base > 0]
            # v6: piso e k proprios de dentro do disco (onde == 1), se dados
            kk_r, piso_r = kk, piso
            if onde == 1:
                if cfg.get("limiar_k_disco") is not None:
                    kk_r = float(cfg.get("limiar_k_disco"))
                if cfg.get("limiar_piso_disco") is not None:
                    piso_r = float(cfg.get("limiar_piso_disco"))
            if v.size < 200:
                v = img[aplicar > 0]
            if v.size < 50:
                lim = padrao
            else:
                v = v.astype(np.float32)
                lim = float(np.median(v)) + kk_r * _sigma_robusto(v)
                # o normalizador do classificador sai sempre do realce da placa
                vp = realce[base > 0] if img is not realce else v
                p995[onde] = float(np.percentile(vp.astype(np.float32), 99.5)) if vp.size else p995[onde]
            lim = max(piso_r, min(250.0, lim))
            if estado_lim is not None:
                ant = estado_lim.get(onde)
                if ant is not None:
                    lim = ant + (lim - ant) / float(n_suav)
                estado_lim[onde] = lim
            _, m = cv2.threshold(img, int(round(lim)), 255, cv2.THRESH_BINARY)
            m = m & aplicar
            if resgate_px > 0:
                # F5: em volta de cada trilha nao vista neste quadro o limiar
                # cai para lim x fator (nunca abaixo de 3), so dentro da janela
                jan = np.zeros_like(aplicar)
                for (px_, py_) in pendentes:
                    cv2.circle(jan, (int(round(px_)), int(round(py_))), resgate_px, 255, -1)
                jan = jan & aplicar
                if np.any(jan):
                    lim_r = max(3.0, lim * resgate_fator)
                    _, mr = cv2.threshold(img, int(round(lim_r)), 255, cv2.THRESH_BINARY)
                    m = m | (mr & jan)
            return m

        if mascara_disco is not None and int(np.count_nonzero(mascara_disco)) > 50:
            # o disco foliar e mais escuro que o papel: um inseto em cima dele
            # tem menos contraste e nao alcanca o limiar medido na placa toda.
            # Medir as duas regioes em separado e o que recupera esse inseto.
            dentro_disco = cv2.bitwise_and(mascara, mascara_disco)
            fora_disco = cv2.subtract(mascara, mascara_disco)
            # faixa de +-anel mm em volta da borda do disco, fora das duas contas
            anel_mm = float(cfg.get("limiar_anel_disco_mm") or 0.0)
            mede_dentro = mede_fora = None
            if anel_mm > 0 and mm_px:
                anel_px = max(1, int(round(anel_mm / float(mm_px))))
                el = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                               (2 * anel_px + 1, 2 * anel_px + 1))
                mede_dentro = cv2.erode(dentro_disco, el)
                mede_fora = cv2.subtract(fora_disco, cv2.dilate(mascara_disco, el))
            mask = cv2.bitwise_or(_binariza(dentro_disco, mede_dentro, 1),
                                  _binariza(fora_disco, mede_fora, 0))
        else:
            mask = _binariza(mascara, None, 0)
            p995[1] = p995[0]
    else:
        limiar = cfg.get("limiar")
        if limiar is None:
            _, mask = cv2.threshold(realce, 0, 255,
                                    cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        else:
            _, mask = cv2.threshold(realce, int(limiar), 255, cv2.THRESH_BINARY)

    k = int(cfg.get("abertura") or 0)
    if k > 0:
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, rotulos, stats, cent = cv2.connectedComponentsWithStats(mask, 8)

    # ---- diferenca para a cena permanente ---------------------------------
    dif = None
    piso = 0.0
    if estatico is not None and cfg.get("usar_fundo_estatico", True):
        dif = cv2.absdiff(recorte, estatico).astype(np.float32)
        v = dif[mascara > 0]
        piso = float(cfg.get("estatico_k") or 2.5) * _sigma_robusto(v)
    # ---- diferenca para a cena INICIAL (sujeira x inseto que parou) ---------
    # A luz da bancada deriva ao longo das horas, entao a cena inicial e casada
    # em brilho com o quadro atual (mediana dentro da mascara) antes de subtrair.
    dif_ini, piso_ini, cena_ref = None, 0.0, estatico
    piso_ini_mapa = None      # v6 (B4a): piso por pixel quando e por regiao
    dif_ini_decisao = None    # v6 (B4b): diferenca usada SO para decidir "imovel"
    if dif is not None and estatico_ini is not None:
        dentro_m = mascara > 0
        k_ini = float(cfg.get("estatico_k") or 2.5)
        rec32 = recorte.astype(np.float32)
        ini32 = estatico_ini.astype(np.float32)
        por_regiao = (bool(cfg.get("cena_inicial_por_regiao", False))
                      and mascara_disco is not None
                      and int(np.count_nonzero(mascara_disco)) > 50)
        if por_regiao:
            # v6 (B4a): casamento de brilho e piso separados dentro e fora do
            # disco. O escalar unico da arena inteira e dominado pelo papel;
            # a folha muda de tom de outro jeito, e todo ponto escuro sobre o
            # disco passava a diferir da cena inicial mais que o piso.
            reg_dentro = cv2.bitwise_and(mascara, mascara_disco) > 0
            reg_fora = np.logical_and(dentro_m, ~reg_dentro)
            ref = np.zeros_like(ini32)
            dif_ini = np.zeros_like(ini32)
            piso_ini_mapa = np.zeros_like(ini32)
            for reg in (reg_dentro, reg_fora):
                if not reg.any():
                    continue
                d_b = float(np.median(rec32[reg])) - float(np.median(ini32[reg]))
                ref_r = np.clip(ini32 + d_b, 0, 255)
                d_r = np.abs(rec32 - ref_r)
                ref[reg] = ref_r[reg]
                dif_ini[reg] = d_r[reg]
                piso_ini_mapa[reg] = k_ini * _sigma_robusto(d_r[reg])
            # fora da mascara: qualquer coisa, nao entra em blob
            ref[~dentro_m] = ini32[~dentro_m]
            piso_ini = float(np.median(piso_ini_mapa[dentro_m])) if dentro_m.any() else 0.0
        else:
            desloc_b = (float(np.median(recorte[dentro_m])) -
                        float(np.median(estatico_ini[dentro_m]))) if dentro_m.any() else 0.0
            ref = np.clip(ini32 + desloc_b, 0, 255)
            dif_ini = np.abs(rec32 - ref)
            piso_ini = k_ini * _sigma_robusto(dif_ini[dentro_m])
        if cfg.get("imovel_dif_com_sinal", False):
            # v6 (B4b): inseto escuro que chegou deixa o pixel mais escuro que
            # a cena inicial (ref - recorte > 0). Marca de folha que ja estava
            # la fica igual ou mais clara e cai para zero. O piso continua
            # saindo da diferenca absoluta.
            dif_ini_decisao = (np.clip(ref - rec32, 0, None) if escuro
                               else np.clip(rec32 - ref, 0, None))
        # o classificador foi treinado com a cena da FILMAGEM INTEIRA, em que um
        # inseto parado por minutos ainda difere da cena. A cena inicial e a que
        # mais se parece com isso; a do trecho zeraria a diferenca de todo
        # inseto parado e o modelo o veria como sujeira.
        cena_ref = ref.astype(np.uint8)

    amin = float(cfg.get("area_min_px") or 0)
    amax = float(cfg.get("area_max_px") or 1e12)
    ext_min = float(cfg.get("extensao_min") or 0.0)
    if clf is not None:
        # Com o classificador ligado, area e extensao deixam de ser o criterio e
        # passam a ser so uma peneira grossa. A janela e alargada de proposito
        # para a MESMA do extrator que gerou o treino: um blob de inseto sobre a
        # folha chega a ter um terco da area que ele tem sobre o papel branco, e
        # se a area o cortasse aqui o classificador nunca chegaria a ve-lo.
        amin = max(amin * 0.35, 4.0)
        amax = amax * 3.0
        ext_min = 0.0
        # Mas a janela alargada tem limite. Medido contra marcacao a mao no
        # Dia 3 (14/09/2026): inseto de verdade mede 22 a 84 px, e a janela
        # alargada ia de 9 a 2006 px, por onde entravam manchas da folha de
        # 416 e 883 px aceitas como inseto. Fechar em 20 a 150 px subiu a
        # precisao de 64% para 78% sem perder nenhum acerto, e cortou os
        # candidatos de 167 para 94 por quadro. So vale quando o config
        # declara area_clf_min_mm2 / area_clf_max_mm2; sem isso, nada muda.
        if cfg.get("area_clf_min_px") is not None:
            amin = max(amin, float(cfg["area_clf_min_px"]))
        if cfg.get("area_clf_max_px") is not None:
            amax = min(amax, float(cfg["area_clf_max_px"]))
    blobs: List[Dict] = []
    for i in range(1, n):
        a = float(stats[i, cv2.CC_STAT_AREA])
        if not (amin <= a <= amax):
            continue
        if ext_min > 0:
            w = float(stats[i, cv2.CC_STAT_WIDTH])
            h = float(stats[i, cv2.CC_STAT_HEIGHT])
            if w * h > 0 and a / (w * h) < ext_min:
                continue
        imovel = False
        if dif is None:
            evid, fixo = float(np.mean(realce[rotulos == i])), False
        else:
            sel = rotulos == i
            evid = float(np.mean(dif[sel]))
            fixo = evid < piso
            if fixo and dif_ini is not None:
                # coincide com a cena do trecho. Ja estava la no inicio da
                # filmagem? Se nao, e alguma coisa que chegou e parou.
                evid_ini = float(np.mean(dif_ini[sel]))
                # v6: a decisao pode usar a diferenca com sinal (B4b) e o piso
                # da regiao do blob (B4a); a evidencia gravada continua a mesma
                dec = (float(np.mean(dif_ini_decisao[sel]))
                       if dif_ini_decisao is not None else evid_ini)
                piso_blob = (float(np.mean(piso_ini_mapa[sel]))
                             if piso_ini_mapa is not None else piso_ini)
                if dec >= piso_blob:
                    fixo, imovel, evid = False, True, evid_ini
        blobs.append({"x": float(cent[i][0]), "y": float(cent[i][1]),
                      "area": a, "fixo": bool(fixo), "imovel": bool(imovel),
                      "evidencia": evid, "_i": i})

    # ---- classificador: inseto ou ruido -----------------------------------
    # So faz sentido no metodo blackhat: o modelo foi treinado sobre a resposta
    # do blackhat normalizada, e a subtracao de fundo tem outra escala.
    recusados: List[Dict] = []
    if clf is not None and metodo == "fundo":
        clf = None
    if clf is not None and blobs and mm_px:
        geo = geo or {}
        rec_mm = float(cfg.get("classificador_recorte_mm") or 9.0)
        medidas, recortes_28 = [], []
        for b in blobs:
            i = b["_i"]
            dentro = 1 if (dentro_disco is not None and
                           dentro_disco[int(b["y"]), int(b["x"])] > 0) else 0
            b["_dentro"] = dentro
            medidas.append(medidas_do_blob(
                rotulos, i, stats[i], cent[i], recorte, bgr, realce, cena_ref,
                geo, float(mm_px), kernel_px, p995[dentro]))
            recortes_28.append(recorte_fisico(recorte, b["x"], b["y"],
                                              float(mm_px), rec_mm))
        try:
            prob = clf.pontuar(np.asarray(medidas, np.float32),
                               np.asarray(recortes_28, np.uint8))
        except Exception:
            prob = np.ones(len(blobs))          # falhou: nao recusa ninguem
        aceita = []
        # F3 (06/10/2026): objeto fixo com cara de inseto vira "imovel"
        corte_fixo = cfg.get("fixo_checa_classificador")
        corte_fixo = float(corte_fixo) if corte_fixo else None
        # F1b (06/10/2026): corte proprio dentro do disco, se dado; o inseto sobre a
        # folha tem menos contraste e o classificador retreinado e mais severo ali
        corte_disco = cfg.get("classificador_corte_disco")
        corte_disco = float(corte_disco) if corte_disco is not None else None
        for b, pr, md in zip(blobs, prob, medidas):
            b["prob"] = float(pr)
            b["_medidas"] = md
            corte_b = corte_disco if (corte_disco is not None and b.get("_dentro")) else clf.corte
            if pr >= corte_b:
                if corte_fixo is not None and b["fixo"] and pr >= corte_fixo:
                    # coincide com a cena do trecho e com a cena inicial, mas
                    # o classificador diz inseto com folga: inseto parado
                    # desde o comeco da filmagem. Entra na trilha marcado.
                    b["fixo"], b["imovel"], b["resgatado_fixo"] = False, True, True
                aceita.append(b)
            else:
                b["recusado"] = True
                recusados.append(b)
        blobs = aceita
    elif clf is None:
        # sem classificador ninguem confirma que o objeto que parou e inseto:
        # continua tratado como objeto permanente, como sempre foi
        for b in blobs:
            if b.get("imovel"):
                b["imovel"], b["fixo"] = False, True

    esperado = cfg.get("n_esperado")
    moveis = [b for b in blobs if not b["fixo"]]
    fixos = [b for b in blobs if b["fixo"]]
    descartados: List[Dict] = []
    if esperado and int(esperado) > 0:
        limite = int(esperado)
        # o corte por evidencia vale para os que podem virar trilha; os fixos
        # ficam registrados a parte, para o controle de qualidade da placa
        if cfg.get("limitar_ao_n", False) or cfg.get("travar_n"):
            # com o classificador, quem diz o quanto um candidato parece inseto
            # e a probabilidade dele, nao a diferenca para a cena (que e baixa
            # por construcao num inseto parado)
            if clf is not None:
                moveis.sort(key=lambda b: (b.get("prob", 0.0), b["evidencia"]),
                            reverse=True)
            else:
                moveis.sort(key=lambda b: b["evidencia"], reverse=True)
            # Os candidatos que sobram do corte NAO sao jogados fora: ficam
            # marcados e chegam ate a tabela por placa. Sem isso a taxa de
            # deteccao vira profecia autorrealizavel: o motor corta em n e
            # depois reporta "n de n", mesmo tendo encontrado o triplo disso.
            # E e justamente o excesso de candidatos que estilhaca a trilha:
            # com mais candidatos que vagas, QUAIS sobrevivem muda a cada
            # quadro, a identidade troca e cada troca abre trilha nova.
            descartados = moveis[limite:]
            moveis = moveis[:limite]
    for b in descartados:
        b["descartado"] = True
    # os recusados pelo classificador voltam junto, marcados: entram na conta de
    # candidatos brutos da placa e nunca viram trilha. Sem isso a taxa de
    # deteccao seria contada depois do filtro e jamais denunciaria um
    # classificador severo demais.
    return moveis + fixos + descartados + recusados


def detectar(recorte: np.ndarray, mascara: np.ndarray, cfg: Dict,
             fundo_recorte: Optional[np.ndarray] = None,
             estatico: Optional[np.ndarray] = None,
             mascara_disco: Optional[np.ndarray] = None
             ) -> List[Tuple[float, float, float]]:
    """Retorna [(x, y, area), ...] em coordenadas do recorte.

    Mantida com a assinatura antiga para quem so quer as posicoes. Objetos
    marcados como permanentes ficam de fora.
    """
    return [(b["x"], b["y"], b["area"])
            for b in detectar_detalhado(recorte, mascara, cfg, fundo_recorte,
                                        estatico, mascara_disco)
            if not b["fixo"] and not b.get("descartado")
            and not b.get("recusado")]


def planejar_blocos(caminho: str, cfg: Dict, seg_por_hora: float = 120.0,
                   seg_por_bloco: float = 10.0, max_blocos: int = 60
                   ) -> List[Tuple[int, int]]:
    """Divide o video em blocos curtos espalhados, para amostragem.

    Por que blocos espalhados e nao um trecho continuo: a precisao estatistica
    chega cedo, mas a representatividade nao. Medido em video real, o percentil
    95 do tremor do centroide ja estava a menos de 2% do valor final com 45 a 60
    segundos de video. Com o mesmo total de 30 segundos, a amostragem espalhada
    errou 1% e a continua errou 7%. E nada disso cobre o que muda ao longo de
    duas horas: iluminacao da sala, condensacao na tampa, insetos intoxicados
    que param de andar. Isso so a distribuicao ao longo do arquivo cobre.

    Padrao: 120 s de video amostrado por hora de gravacao, quebrados em blocos
    de 10 s. Um video de 2 h rende 24 blocos, 4 minutos analisados no total.

    Devolve [(quadro_inicial, quadro_final), ...] em quadros do arquivo.
    """
    info = ler_info(caminho)
    fps = info.fps or 30.0
    ini = int(cfg.get("quadro_inicial") or 0)
    fim = cfg.get("quadro_final")
    fim = int(fim) if fim else int(info.n_quadros - 1)
    fim = max(ini + 1, min(fim, int(info.n_quadros - 1)))
    duracao_s = (fim - ini) / fps
    if duracao_s <= 0:
        return [(ini, fim)]
    # piso: pelo menos 60 s no total e 6 blocos, senao um video curto renderia um
    # bloco so e a amostragem deixaria de ser espalhada
    total_s = min(duracao_s,
                  max(60.0, seg_por_bloco, seg_por_hora * duracao_s / 3600.0))
    n = int(max(1, min(max_blocos, round(total_s / seg_por_bloco))))
    if duracao_s >= 6 * seg_por_bloco:
        n = max(n, 6)
    if n <= 1:
        meio = ini + int((fim - ini) / 2)
        return [(meio, min(fim, meio + int(seg_por_bloco * fps)))]
    quadros_bloco = int(seg_por_bloco * fps)
    inicios = np.linspace(ini, max(ini, fim - quadros_bloco), n).astype(int)
    return [(int(a), int(min(fim, a + quadros_bloco))) for a in inicios]


def quadros_dos_blocos(caminho: str, blocos: List[Tuple[int, int]],
                       por_bloco: int = 3, so_uteis: bool = True
                       ) -> List[np.ndarray]:
    """Alguns quadros em cinza de cada bloco, pulando abertura preta."""
    cap = cv2.VideoCapture(caminho)
    saida = []
    for a, b in blocos:
        for i in np.linspace(a, max(a, b - 1), max(1, por_bloco)).astype(int):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
            ok, q = cap.read()
            if not ok:
                continue
            g = cv2.cvtColor(q, cv2.COLOR_BGR2GRAY)
            if so_uteis and not (30 < float(g.mean()) < 245):
                continue
            saida.append(g)
    cap.release()
    return saida


# ---------------------------------------------------------------------------
# Calibracao automatica da deteccao
# ---------------------------------------------------------------------------

def _otsu_em_log(valores: np.ndarray) -> float:
    """Corte de Otsu sobre o logaritmo dos valores.

    A distribuicao de area dos objetos detectados com limiar frouxo e bimodal:
    de um lado o ruido, do outro o alvo. Em escala linear os dois grupos ficam
    espremidos; em log eles se separam e um corte de Otsu simples resolve.
    """
    v = valores[valores > 0]
    if len(v) < 10:
        return float(np.median(v)) if len(v) else 0.0
    L = np.log(v)
    hist, bordas = np.histogram(L, bins=64)
    total = hist.sum()
    if total == 0:
        return float(np.median(v))
    centros = (bordas[:-1] + bordas[1:]) / 2.0
    peso_a = np.cumsum(hist)
    peso_b = total - peso_a
    soma = np.cumsum(hist * centros)
    soma_total = soma[-1]
    ok = (peso_a > 0) & (peso_b > 0)
    if not ok.any():
        return float(np.median(v))
    media_a = np.zeros_like(centros)
    media_b = np.zeros_like(centros)
    media_a[ok] = soma[ok] / peso_a[ok]
    media_b[ok] = (soma_total - soma[ok]) / peso_b[ok]
    entre = np.zeros_like(centros)
    entre[ok] = peso_a[ok] * peso_b[ok] * (media_a[ok] - media_b[ok]) ** 2
    return float(np.exp(centros[int(np.argmax(entre))]))


def _realce(cinza: np.ndarray, kernel: int, escuro: bool) -> np.ndarray:
    """Realce morfologico do alvo. Caro, por isso e calculado uma vez so."""
    k = kernel if kernel % 2 else kernel + 1
    elem = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    op = cv2.MORPH_BLACKHAT if escuro else cv2.MORPH_TOPHAT
    return cv2.morphologyEx(cinza, op, elem)


def _blobs_crus(cinza: np.ndarray, mascara: Optional[np.ndarray], kernel: int,
                limiar: int, escuro: bool, realce=None
                ) -> List[Tuple[float, float, float, float]]:
    """[(x, y, area, extensao)] sem nenhum filtro de tamanho.

    Se realce ja vier pronto e mascarado, a mascara e ignorada. Isso permite
    passar so o recorte da arena, que e muito mais rapido.
    """
    if realce is None:
        realce = _realce(cinza, kernel, escuro)
        if mascara is not None:
            realce = cv2.bitwise_and(realce, realce, mask=mascara)
    _, mask = cv2.threshold(realce, int(limiar), 255, cv2.THRESH_BINARY)
    n, _, st, cen = cv2.connectedComponentsWithStats(mask, 8)
    saida = []
    for i in range(1, n):
        a = float(st[i, cv2.CC_STAT_AREA])
        w = float(st[i, cv2.CC_STAT_WIDTH])
        h = float(st[i, cv2.CC_STAT_HEIGHT])
        ext = a / (w * h) if w * h > 0 else 0.0
        saida.append((float(cen[i][0]), float(cen[i][1]), a, ext))
    return saida


def _joelho(registro: List[Dict]) -> Dict:
    """Limiar no joelho da curva de contagem, quando nao ha numero declarado.

    Medido nas 31 filmagens: a curva de contagem por limiar NAO tem patamar
    neste ensaio. Ela cai de forma continua, porque o inseto sobre o fundo
    branco some num limiar e o inseto sobre o disco foliar verde some em outro,
    bem mais baixo. Nao existe faixa em que todos estejam dentro e nenhum ruido
    tambem.

    Sem alvo, o melhor que da para fazer e o joelho: o ponto de maior curvatura,
    onde a queda rapida do ruido termina e comeca a perda lenta de alvo. E uma
    aproximacao, e por isso o resultado sai marcado como provisorio. O caminho
    confiavel e declarar quantos individuos ha em cada arena.
    """
    c = np.array([float(np.mean(r["media"])) for r in registro])
    if len(c) < 5:
        return registro[len(registro) // 2]
    suave = np.convolve(c, np.ones(3) / 3.0, mode="same")
    curvatura = np.zeros_like(suave)
    curvatura[1:-1] = suave[:-2] - 2 * suave[1:-1] + suave[2:]
    curvatura[0] = curvatura[-1] = -np.inf
    return registro[int(np.argmax(curvatura))]


def _patamar(registro: List[Dict]) -> Dict:
    """Escolhe o limiar no centro do patamar da curva de contagem.

    Sem o numero de individuos declarado nao ha alvo, e minimizar so a
    instabilidade nao serve: uma deteccao que so ve ruido tambem e estavel.
    Validado nas 31 filmagens, esse criterio ingenuo escolheu de 10 a 40 e
    produziu de 5 a 17 deteccoes por placa, ou seja, errou nas duas pontas.

    A curva de contagem por limiar tem tres partes: cai depressa enquanto o
    ruido esta sendo eliminado, fica quase plana enquanto so os alvos sobrevivem
    e volta a cair quando comeca a perder alvo. O patamar do meio e a resposta.
    Aqui ele e achado como a maior sequencia de limiares em que a contagem varia
    menos de 8% por passo, e devolve-se o centro dessa sequencia.
    """
    contagens = np.array([float(np.mean(r["media"])) for r in registro])
    if len(contagens) < 3:
        return registro[len(registro) // 2]
    variacao = np.abs(np.diff(contagens)) / np.maximum(contagens[:-1], 1e-6)
    plano = variacao < 0.08
    melhor_i, melhor_n, i = 0, 0, 0
    while i < len(plano):
        if plano[i]:
            j = i
            while j < len(plano) and plano[j]:
                j += 1
            if j - i > melhor_n:
                melhor_i, melhor_n = i, j - i
            i = j
        else:
            i += 1
    if melhor_n == 0:
        return min(registro, key=lambda r: r["nota"])
    # o inicio do patamar, nao o centro. Sobre o disco foliar o contraste do
    # inseto cai, entao subir o limiar dentro do patamar custa justamente as
    # deteccoes na zona, que sao a resposta principal do ensaio. Ruido a mais
    # o filtro de forma remove; inseto perdido nao volta.
    return registro[melhor_i]


def calibrar_deteccao(caminho: str, cfg: Dict, n_quadros: int = 12,
                      log=None) -> Dict:
    """Descobre os parametros de deteccao a partir do proprio video.

    Existe para o aplicativo servir a outros insetos sem que ninguem precise
    adivinhar limiar e faixa de area. Nenhum dos programas comparaveis faz isso:
    ToxTrac, AnimalTA e idtracker.ai pedem que o usuario mova as barras e
    confira o resultado a olho.

    Como funciona, em quatro passos:

    1. POLARIDADE. Testa realce de objeto escuro (blackhat) e de objeto claro
       (tophat) e fica com o que produz objetos compactos dentro da arena.
    2. TAMANHO. Com limiar frouxo, junta a area de tudo o que apareceu e separa
       ruido de alvo por Otsu no logaritmo da area. A mediana do grupo maior e o
       tamanho do alvo, e o elemento estruturante passa a ser 1,8 vez o diametro
       equivalente desse alvo.
    3. LIMIAR. Varre o limiar e pontua cada valor. Se o numero de individuos por
       arena foi declarado, a pontuacao e o erro em relacao a ele mais a
       instabilidade ao longo dos quadros. Se nao foi, vale so a instabilidade,
       e escolhe-se o centro do maior patamar estavel.
    4. FAIXA DE AREA E FORMA. Com o limiar escolhido, os percentis da area do
       alvo definem os limites, e o percentil baixo da extensao define o corte
       de forma que separa inseto de risco da parede.

    Devolve um dicionario com os parametros e um relatorio do que foi medido.
    """
    fala = log or (lambda m: print(m, flush=True))
    # amostra o video inteiro, em blocos espalhados: o comeco de uma gravacao de
    # duas horas nao representa o fim dela
    blocos = planejar_blocos(caminho, cfg,
                             seg_por_hora=float(cfg.get("amostra_seg_por_hora") or 120),
                             seg_por_bloco=float(cfg.get("amostra_seg_por_bloco") or 10))
    por_bloco = max(1, int(round(n_quadros / max(1, len(blocos)))))
    quadros = quadros_dos_blocos(caminho, blocos, por_bloco=por_bloco)
    if len(quadros) < 3:
        quadros = quadros_dos_blocos(caminho, blocos, por_bloco=por_bloco + 2)
    if not quadros:
        raise RuntimeError("nenhum quadro utilizavel no video")
    fala(f"[calibra] {len(blocos)} blocos espalhados, {len(quadros)} quadros")

    forma = quadros[0].shape[:2]
    arenas = arenas_efetivas(cfg, forma)
    margem = int(cfg.get("margem_px") or 8)
    mascaras = []
    for a in arenas:
        m = np.zeros(forma, np.uint8)
        g2 = dict(a)
        if g2.get("tipo") == "circulo":
            g2["raio"] = max(5, float(g2["raio"]) - margem)
        desenhar_forma_cv(m, g2, 255, -1)
        mascaras.append(m)
    mascara_toda = np.zeros(forma, np.uint8)
    for m in mascaras:
        mascara_toda = cv2.bitwise_or(mascara_toda, m)

    mmpx = cfg.get("mm_por_pixel")
    mmpx = float(mmpx) if mmpx else None

    # ---- 1. polaridade -----------------------------------------------------
    k0 = max(9, int(round(min(forma) * 0.012)) | 1)
    notas = {}
    for escuro in (True, False):
        compactos = 0
        for g in quadros[:4]:
            for _, _, a, ext in _blobs_crus(g, mascara_toda, k0, 12, escuro):
                if a >= 8 and ext >= 0.45:
                    compactos += 1
        notas[escuro] = compactos
    escuro = notas[True] >= notas[False]
    fala(f"[calibra] alvo {'escuro' if escuro else 'claro'} "
         f"(compactos: escuro {notas[True]}, claro {notas[False]})")

    # ---- 2. tamanho do alvo ------------------------------------------------
    areas = []
    for g in quadros:
        rr = _realce(g, k0, escuro)
        r0 = cv2.bitwise_and(rr, rr, mask=mascara_toda)
        areas += [b[2] for b in _blobs_crus(g, None, k0, 10, escuro, realce=r0)]
    areas = np.array(areas, dtype=float)
    if len(areas) < 20:
        raise RuntimeError("quase nada foi detectado, reveja o enquadramento")
    corte = _otsu_em_log(areas)
    alvo = areas[areas >= corte]
    if len(alvo) < 10:
        alvo = areas[areas >= np.percentile(areas, 75)]
    area_tipica = float(np.median(alvo))
    diam_equiv = 2.0 * math.sqrt(area_tipica / math.pi)
    kernel = max(5, int(round(1.8 * diam_equiv)) | 1)
    fala(f"[calibra] corte ruido/alvo em {corte:.0f} px | alvo tipico "
         f"{area_tipica:.0f} px | elemento estruturante {kernel} px")

    # ---- 3. limiar ---------------------------------------------------------
    declarados = [a.get("n_esperado") for a in arenas]
    tem_declarado = all(d for d in declarados)
    limiares = list(range(6, 46, 2))
    # o realce e a parte cara: calcula uma vez por quadro e reaproveita em todos
    # os limiares da varredura
    realces = [_realce(g, kernel, escuro) for g in quadros]
    # recorta cada arena na sua caixa: analisar 250 mil pixels em vez de 2 milhoes
    caixas = []
    for m in mascaras:
        ys, xs = np.nonzero(m)
        caixas.append((int(xs.min()), int(ys.min()), int(xs.max()) + 1,
                       int(ys.max()) + 1) if len(xs) else (0, 0, m.shape[1], m.shape[0]))
    recortes = [[cv2.bitwise_and(r, r, mask=m)[c[1]:c[3], c[0]:c[2]]
                 for m, c in zip(mascaras, caixas)] for r in realces]
    registro = []
    for lim in limiares:
        contagens = np.zeros((len(quadros), len(arenas)))
        for i, g in enumerate(quadros):
            for j, m in enumerate(mascaras):
                bl = [b for b in _blobs_crus(g, None, kernel, lim, escuro,
                                             realce=recortes[i][j])
                      if b[2] >= 0.35 * area_tipica and b[3] >= 0.30]
                contagens[i, j] = len(bl)
        media = contagens.mean(axis=0)
        dp = contagens.std(axis=0)
        if tem_declarado:
            alvo_n = np.array([float(d) for d in declarados])
            erro = float(np.mean(np.abs(media - alvo_n) / alvo_n))
            inst = float(np.mean(dp / alvo_n))
            nota = erro + 0.5 * inst
        else:
            base = np.maximum(media, 1e-6)
            erro = float("nan")
            inst = float(np.mean(dp / base))
            nota = inst
        registro.append({"limiar": lim, "media": media.copy(), "dp": dp.copy(),
                         "erro": erro, "instabilidade": inst, "nota": nota})
    validos = [r for r in registro if np.all(r["media"] > 0)]
    if not validos:
        raise RuntimeError("nenhum limiar produziu deteccao")
    if tem_declarado:
        # Entre os limiares que acertam o numero declarado, escolhe o MAIS BAIXO.
        # Varios limiares acertam a contagem total, mas o inseto sobre o disco
        # foliar tem menos contraste que sobre o fundo branco: subir o limiar
        # dentro da faixa aceitavel custa justamente as deteccoes na zona, que
        # sao a resposta principal do ensaio.
        melhor_nota = min(r["nota"] for r in validos)
        aceitaveis = [r for r in validos if r["nota"] <= melhor_nota + 0.05]
        melhor = min(aceitaveis, key=lambda r: r["limiar"])
        criterio = "numero declarado de individuos"
    else:
        melhor = _joelho(validos)
        criterio = ("joelho da curva de contagem, sem numero declarado. "
                    "PROVISORIO: confira a olho")
    limiar = int(melhor["limiar"])
    fala(f"[calibra] limiar {limiar} | contagem por arena "
         f"{np.round(melhor['media'],1).tolist()}"
         + (f" | declarado {declarados}" if tem_declarado else ""))

    # ---- 4. faixa de area e corte de forma ---------------------------------
    # ---- diagnostico: o limiar escolhido custa deteccao dentro da zona? -----
    # O inseto sobre o disco foliar tem menos contraste que sobre o fundo branco.
    # Se a proporcao de deteccoes dentro da zona cair muito do limiar mais baixo
    # para o escolhido, a ocupacao da zona sai subestimada, e ela e a resposta
    # principal do ensaio.
    def _prop_na_zona(lim):
        dentro = fora = 0
        for i, g in enumerate(quadros):
            for j, a in enumerate(arenas):
                zs = a.get("zonas") or []
                if not zs:
                    continue
                x0, y0 = caixas[j][0], caixas[j][1]
                for bx, by, ba, bext in _blobs_crus(g, None, kernel, lim, escuro,
                                                    realce=recortes[i][j]):
                    if ba < 0.35 * area_tipica or bext < 0.30:
                        continue
                    px, py = bx + x0, by + y0
                    if any(dentro_da_zona(px, py, z) for z in zs):
                        dentro += 1
                    else:
                        fora += 1
        return dentro / max(1, dentro + fora)

    lim_baixo = int(validos[0]["limiar"])
    try:
        prop_ref = _prop_na_zona(lim_baixo)
        prop_esc = _prop_na_zona(limiar)
        vies_zona = (round(prop_esc / prop_ref, 3) if prop_ref > 0 else None)
    except Exception:
        prop_ref = prop_esc = vies_zona = None

    aceitos, extensoes = [], []
    for i, g in enumerate(quadros):
        for j, m in enumerate(mascaras):
            for _, _, a, ext in _blobs_crus(g, None, kernel, limiar, escuro,
                                            realce=recortes[i][j]):
                if a >= 0.35 * area_tipica and ext >= 0.30:
                    aceitos.append(a)
                    extensoes.append(ext)
    aceitos = np.array(aceitos, float)
    extensoes = np.array(extensoes, float)
    a_min = max(3.0, 0.55 * float(np.percentile(aceitos, 5)))
    a_max = 1.8 * float(np.percentile(aceitos, 97))
    ext_min = float(np.clip(0.75 * np.percentile(extensoes, 5), 0.20, 0.50))

    saida = {
        "inseto_escuro": bool(escuro),
        "limiar": limiar,
        "blackhat_kernel": int(kernel),
        "area_min_px": round(a_min, 1),
        "area_max_px": round(a_max, 1),
        "extensao_min": round(ext_min, 2),
        "abertura": 0,
        "metodo_deteccao": "blackhat",
    }
    if mmpx:
        saida.update({
            "usar_escala_mm": True,
            "area_min_mm2": round(a_min * mmpx ** 2, 2),
            "area_max_mm2": round(a_max * mmpx ** 2, 2),
            "blackhat_kernel_mm": round(kernel * mmpx, 2),
        })
    saida["calibracao"] = {
        "criterio_do_limiar": criterio,
        "quadros_usados": len(quadros),
        "area_tipica_px": round(area_tipica, 1),
        "area_tipica_mm2": round(area_tipica * mmpx ** 2, 2) if mmpx else None,
        "comprimento_tipico_mm": (round(diam_equiv * mmpx, 2) if mmpx else None),
        "corte_ruido_alvo_px": round(corte, 1),
        "contagem_por_arena": [round(float(v), 2) for v in melhor["media"]],
        "desvio_por_arena": [round(float(v), 2) for v in melhor["dp"]],
        "declarado_por_arena": declarados if tem_declarado else None,
        "erro_relativo": (round(melhor["erro"], 3)
                          if melhor["erro"] == melhor["erro"] else None),
        "instabilidade": round(melhor["instabilidade"], 3),
        "prop_na_zona_limiar_baixo": (round(prop_ref, 3)
                                      if prop_ref is not None else None),
        "prop_na_zona_limiar_escolhido": (round(prop_esc, 3)
                                          if prop_esc is not None else None),
        "retencao_na_zona": vies_zona,
        "varredura": [{"limiar": r["limiar"], "nota": round(r["nota"], 3),
                       "media": [round(float(v), 2) for v in r["media"]]}
                      for r in registro],
    }
    return saida


# ---------------------------------------------------------------------------
# Rastreamento
# ---------------------------------------------------------------------------

@dataclass
class Trilha:
    ident: int
    x: float
    y: float
    area: float
    visto_em: int
    perdida: int = 0
    ativa: bool = True


class Rastreador:
    """Associacao humgara quadro a quadro, com memoria de oclusao."""

    def __init__(self, cfg: Dict, n_esperado: Optional[int] = None,
                 prox_id: int = 1):
        self.cfg = cfg
        self.dist_max = float(cfg.get("dist_max_px") or 25)
        self.memoria = int(cfg.get("memoria_quadros") or 10)
        self.n_esperado = n_esperado if n_esperado is not None else cfg.get("n_esperado")
        # v6: teto da tolerancia (B3a) e regra da vaga (B3c); None/True = antigo
        tmf = cfg.get("tol_max_fator")
        self.tol_max = (self.dist_max * float(tmf)) if tmf else None
        self.vaga_conta_perdidas = bool(cfg.get("vaga_conta_perdidas", True))
        self.n_barrados = 0
        self.trilhas: List[Trilha] = []
        # prox_id permite continuar a numeracao depois de um salto de tempo, sem
        # reaproveitar identidade de um trecho anterior
        self._prox_id = int(prox_id)
        self.n_interpolado = 0

    def passo(self, blobs: Sequence[Tuple[float, float, float]], quadro: int
              ) -> List[Tuple[int, float, float, float, str]]:
        ativas = [t for t in self.trilhas if t.ativa]
        saida: List[Tuple[int, float, float, float, str]] = []
        if ativas and blobs:
            custo = np.full((len(ativas), len(blobs)), 1e6)
            for i, t in enumerate(ativas):
                tol = self.dist_max * (1 + 0.5 * t.perdida)
                if self.tol_max is not None:
                    tol = min(tol, self.tol_max)
                for j, (bx, by, _) in enumerate(blobs):
                    dd = math.hypot(t.x - bx, t.y - by)
                    if dd <= tol:
                        custo[i, j] = dd
            li, co = linear_sum_assignment(custo)
            ut, ub = set(), set()
            for i, j in zip(li, co):
                if custo[i, j] >= 1e6:
                    continue
                t, (bx, by, ba) = ativas[i], blobs[j]
                t.x, t.y, t.area, t.visto_em, t.perdida = bx, by, ba, quadro, 0
                ut.add(i); ub.add(j)
                saida.append((t.ident, bx, by, ba, "ok"))
            pendentes = [t for i, t in enumerate(ativas) if i not in ut]
            novos = [b for j, b in enumerate(blobs) if j not in ub]
        else:
            pendentes, novos = list(ativas), list(blobs)

        for t in pendentes:
            t.perdida += 1
            if t.perdida > self.memoria:
                t.ativa = False
            else:
                self.n_interpolado += 1
                saida.append((t.ident, t.x, t.y, t.area, "perdido"))

        for (bx, by, ba) in novos:
            if self.n_esperado:
                if self.vaga_conta_perdidas:
                    ocupadas = len([t for t in self.trilhas if t.ativa])
                else:
                    # v6 (B3c): so quem foi visto NESTE quadro ocupa vaga
                    ocupadas = len([t for t in self.trilhas if t.ativa and t.perdida == 0])
                if ocupadas >= int(self.n_esperado):
                    # contabiliza o blob aceito que ficou sem vaga (antes sumia)
                    self.n_barrados += len(novos) - novos.index((bx, by, ba))
                    break
            t = Trilha(self._prox_id, bx, by, ba, quadro)
            self._prox_id += 1
            self.trilhas.append(t)
            saida.append((t.ident, bx, by, ba, "novo"))

        saida.sort(key=lambda r: r[0])
        return saida


def rastrear(caminho: str, cfg: Dict, saida_csv: str, processos: int = 1,
             progresso=None, log=None, estatico=None, fundo=None,
             estatico_ini=None) -> str:
    """progresso: funcao opcional chamada como progresso(feitos, total).
    log: funcao opcional que recebe cada mensagem de texto.
    estatico: cena permanente ja calculada. Quem rastreia MUITOS trechos curtos do
    mesmo video (medir_ruido, por exemplo) deve calcular uma vez sobre a filmagem
    inteira e passar aqui. Deixar cada trecho calcular a sua tem dois problemas:
    custa 120 buscas no arquivo por trecho, e a mediana temporal de 10 segundos
    nao separa inseto de sujeira, porque em 10 segundos o inseto quase nao anda e
    entra na propria mediana."""
    fala = log or (lambda m: print(m, flush=True))
    cfg = aplicar_escala(cfg)
    if processos and processos > 1:
        return rastrear_paralelo(caminho, cfg, saida_csv, processos)
    info = ler_info(caminho)
    passo = resolver_passo(cfg, info.fps)
    esc = float(cfg.get("escala") or 1.0)
    forma = (int(info.altura * esc), int(info.largura * esc))
    arenas = arenas_efetivas(cfg, forma)

    fundo_total = None
    if fundo is not None:
        fundo_total = fundo
    elif str(cfg.get("metodo_deteccao", "blackhat")).lower() == "fundo":
        fundo_total = estimar_fundo(caminho, cfg)

    estatico_total = None
    if estatico is not None:
        estatico_total = estatico
    elif cfg.get("usar_fundo_estatico", True):
        estatico_total = fundo_estatico(
            caminho, cfg, int(cfg.get("estatico_n_amostras") or 120),
            verbose=False)
        fala(f"[rastrear] cena permanente estimada por mediana temporal de "
             f"{int(cfg.get('estatico_n_amostras') or 120)} quadros")
    estatico_ini_total = None
    if estatico_total is not None:
        if isinstance(estatico_ini, np.ndarray):
            estatico_ini_total = estatico_ini
        elif estatico_ini is None:
            estatico_ini_total = cena_inicial(caminho, cfg, info, log=fala)

    contexto = []
    for a in arenas:
        x, y, w, hh = _bbox(a)
        x, y = max(0, x), max(0, y)
        w, hh = min(w, forma[1] - x), min(hh, forma[0] - y)
        masc = _mascara_arena(a, (hh, w), (x, y), cfg)
        cfg_arena = dict(cfg)
        cfg_arena["n_esperado"] = a.get("n_esperado", cfg.get("n_esperado"))
        # mascara do disco dentro do recorte, para o limiar por regiao
        masc_disco = _mascara_disco_regiao(a, (hh, w), (x, y), cfg)
        contexto.append({
            "arena": a,
            "caixa": (x, y, w, hh),
            "mascara": masc,
            "disco": masc_disco,
            "geo": _geometria_no_recorte(a, (x, y)),
            "cfg": cfg_arena,
            "rast": Rastreador(cfg, cfg_arena["n_esperado"]),
            "fundo": (fundo_total[y:y + hh, x:x + w] if fundo_total is not None else None),
            "estatico": (estatico_total[y:y + hh, x:x + w]
                         if estatico_total is not None else None),
            "estatico_ini": (estatico_ini_total[y:y + hh, x:x + w]
                             if estatico_ini_total is not None else None),
        })

    clf = obter_classificador(cfg, log=fala)
    if clf is not None and not cfg.get("mm_por_pixel"):
        fala("[deteccao] AVISO: classificador ligado sem mm_por_pixel. As "
             "medidas dele sao em milimetros; sem escala ele nao roda. "
             "Seguindo com o criterio de area.")
        clf = None
    if clf is not None and int(cfg.get("abertura") or 0) != 3:
        # o treino do classificador saiu de blobs com abertura 3x3. Com outra
        # abertura o blob muda de forma e de area, e as medidas deixam de ser as
        # que o modelo viu.
        fala(f"[deteccao] AVISO: abertura {cfg.get('abertura')} com o "
             f"classificador ligado. O modelo foi treinado com abertura 3; "
             f"area, extensao e circularidade sairao diferentes.")
    # o classificador usa a cor do blob (verde relativo) para separar inseto de
    # fragmento da folha, entao com ele ligado o quadro chega colorido
    precisa_cor = clf is not None

    janelas = janelas_de_leitura(cfg, info.fps, info.n_quadros)
    quadros_lidos = sum(b - a + 1 for a, b in janelas)
    n_efetivo = max(1, quadros_lidos // passo)
    aviso = ""
    if len(janelas) > 1:
        minutos = quadros_lidos / (info.fps or 30) / 60.0
        aviso = (f" | leitura intermitente: {len(janelas)} trechos, "
                 f"{minutos:.0f} min processados")
    fala(f"[rastrear] {len(arenas)} arena(s) | 1 quadro a cada {passo} "
         f"({passo / (info.fps or 30):.2f} s) | {n_efetivo} quadros efetivos{aviso}")

    os.makedirs(os.path.dirname(os.path.abspath(saida_csv)), exist_ok=True)
    n_linhas = 0
    bloco_atual = 1
    with open(saida_csv, "w", newline="", encoding="utf-8") as fh:
        w_csv = csv.writer(fh)
        w_csv.writerow(["quadro", "tempo_s", "arena", "id", "x_px", "y_px",
                        "area_px", "status", "bloco", "fixo"])
        for k, (idx, imagem, bloco) in enumerate(
                iterar_quadros(caminho, cfg, cinza=not precisa_cor, com_bloco=True)):
            if precisa_cor and imagem.ndim == 3:
                cor, cinza = imagem, cv2.cvtColor(imagem, cv2.COLOR_BGR2GRAY)
            else:
                cor, cinza = None, imagem
            if bloco != bloco_atual:
                # depois de minutos sem observar, nao da para saber qual inseto e
                # qual: cada trecho recomeca a identidade
                for ctx in contexto:
                    ctx["rast"] = Rastreador(cfg, ctx["cfg"]["n_esperado"],
                                             prox_id=ctx["rast"]._prox_id)
                bloco_atual = bloco
            t_s = idx / info.fps if info.fps else float(idx)
            for ctx in contexto:
                x, y, w, hh = ctx["caixa"]
                recorte = cinza[y:y + hh, x:x + w]
                # F5: trilhas ativas que nao foram vistas no quadro anterior
                pend = ([(t.x, t.y) for t in ctx["rast"].trilhas
                         if t.ativa and t.perdida >= 1]
                        if cfg.get("resgate_perdida_fator") else None)
                achados = detectar_detalhado(
                    recorte, ctx["mascara"], ctx["cfg"], ctx["fundo"],
                    ctx["estatico"], ctx["disco"],
                    bgr=(cor[y:y + hh, x:x + w] if cor is not None else None),
                    geo=ctx["geo"], mm_px=cfg.get("mm_por_pixel"), clf=clf,
                    estatico_ini=ctx.get("estatico_ini"), pendentes=pend)
                moveis = [(b["x"], b["y"], b["area"]) for b in achados
                          if not b["fixo"] and not b.get("descartado")
                          and not b.get("recusado")]
                # inseto imovel entra na trilha como qualquer deteccao; a marca
                # vai na coluna "fixo" = 2 da linha que o rastreador devolver
                # com a mesma posicao
                pos_imoveis = set((round(b["x"], 2), round(b["y"], 2)) for b in achados
                                  if b.get("imovel") and not b.get("descartado")
                                  and not b.get("recusado"))
                if pos_imoveis:
                    ctx["n_imoveis"] = ctx.get("n_imoveis", 0) + len(pos_imoveis)
                for b in achados:
                    if b.get("recusado"):
                        # candidato que o classificador julgou ruido: entra com
                        # id -1 so para a contagem de candidatos brutos
                        ctx["n_recusados"] = ctx.get("n_recusados", 0) + 1
                        w_csv.writerow([idx, round(t_s, 3), ctx["arena"]["nome"], -1,
                                        round(b["x"] + x, 2), round(b["y"] + y, 2),
                                        round(b["area"], 1), "recusado", bloco, 0])
                        n_linhas += 1
                        continue
                    if b.get("descartado"):
                        # candidato que passou nos filtros mas nao coube no
                        # n_esperado: entra com id -1 para a contagem de
                        # candidatos brutos, e nunca vira trilha
                        ctx["n_descartados"] = ctx.get("n_descartados", 0) + 1
                        w_csv.writerow([idx, round(t_s, 3), ctx["arena"]["nome"], -1,
                                        round(b["x"] + x, 2), round(b["y"] + y, 2),
                                        round(b["area"], 1), "descartado", bloco, 0])
                        n_linhas += 1
                        continue
                    if not b["fixo"]:
                        continue
                    # objeto permanente: fica registrado, com id 0, para o
                    # controle de qualidade da placa, e nao entra em trilha
                    ctx["n_fixos"] = ctx.get("n_fixos", 0) + 1
                    w_csv.writerow([idx, round(t_s, 3), ctx["arena"]["nome"], 0,
                                    round(b["x"] + x, 2), round(b["y"] + y, 2),
                                    round(b["area"], 1), "fixo", bloco, 1])
                    n_linhas += 1
                for ident, bx, by, area, status in ctx["rast"].passo(moveis, idx):
                    marca = 2 if (round(bx, 2), round(by, 2)) in pos_imoveis else 0
                    w_csv.writerow([idx, round(t_s, 3), ctx["arena"]["nome"], ident,
                                    round(bx + x, 2), round(by + y, 2),
                                    round(area, 1), status, bloco, marca])
                    n_linhas += 1
            if k and k % 200 == 0:
                if progresso:
                    progresso(k, n_efetivo)
                if k % 1000 == 0:
                    fala(f"[rastrear] {k}/{n_efetivo} quadros "
                         f"({100*k/n_efetivo:.1f}%), {n_linhas} deteccoes")
    if progresso:
        progresso(n_efetivo, n_efetivo)
    fala(f"[rastrear] concluido: {n_linhas} linhas em {saida_csv}")
    for ctx in contexto:
        r = ctx["rast"]
        fixos = ctx.get("n_fixos", 0)
        desc = ctx.get("n_descartados", 0)
        extra = (f", {fixos} deteccoes de objeto permanente descartadas"
                 if fixos else "")
        if desc:
            extra += f", {desc} candidatos cortados pelo n_esperado"
        rec = ctx.get("n_recusados", 0)
        if rec:
            extra += f", {rec} recusados pelo classificador"
        imv = ctx.get("n_imoveis", 0)
        if imv:
            extra += f", {imv} deteccoes de inseto imovel (parado, mas nao estava la no inicio)"
        if getattr(r, "n_barrados", 0):
            extra += f", {r.n_barrados} deteccoes aceitas barradas por falta de vaga (trilha perdida ocupando)"
        fala(f"[rastrear] {ctx['arena']['nome']}: {r._prox_id - 1} IDs, "
             f"{r.n_interpolado} deteccoes interpoladas{extra}")
    return saida_csv


# ---------------------------------------------------------------------------
# Rastreamento em paralelo, por segmentos de tempo
# ---------------------------------------------------------------------------

def _tarefa_segmento(args) -> str:
    caminho, cfg_seg, destino, estatico, fundo, estatico_ini = args
    rastrear(caminho, cfg_seg, destino, processos=1,
             estatico=estatico, fundo=fundo,
             estatico_ini=(estatico_ini if estatico_ini is not None else False))
    return destino


def _costurar(partes: List[str], destino: str, cfg: Dict) -> str:
    """Junta os CSVs dos segmentos, renumerando as IDs para que um mesmo inseto
    mantenha a mesma identidade ao atravessar a emenda entre segmentos.

    A costura casa a ultima posicao conhecida de cada ID do segmento anterior
    com a primeira posicao de cada ID do segmento seguinte, dentro de um raio
    generoso. Como no ensaio de disco foliar os insetos andam pouco, a emenda e
    praticamente exata; ainda assim, confira a coluna prop_interpolado.
    """
    import pandas as pd

    raio = float(cfg.get("dist_max_px") or 25) * 4
    canon: Dict[Tuple[str, int], int] = {}
    ultimos: Dict[str, List[Tuple[int, float, float]]] = {}
    prox_id = 1
    saidas = []

    for k, parte in enumerate(partes):
        df = pd.read_csv(parte)
        if df.empty:
            continue
        # objeto permanente nao tem identidade: entra com id 0 e assim fica
        # id 0 (objeto permanente) e id -1 (candidato cortado pelo n_esperado)
        # nao tem identidade para costurar: atravessam a emenda como estao
        fixos = df[df["id"] <= 0]
        df = df[df["id"] > 0]
        if df.empty:
            if not fixos.empty:
                saidas.append(fixos)
            continue
        mapa: Dict[Tuple[str, int], int] = {}
        novos_ultimos: Dict[str, List[Tuple[int, float, float]]] = {}
        for arena, g in df.groupby("arena"):
            primeiros = (g.sort_values("quadro").groupby("id")
                         .first()[["x_px", "y_px"]].reset_index())
            anteriores = ultimos.get(arena, []) if k > 0 else []
            usados = set()
            if anteriores and len(primeiros):
                custo = np.full((len(anteriores), len(primeiros)), 1e6)
                for i, (_, ax, ay) in enumerate(anteriores):
                    for j, linha in primeiros.iterrows():
                        d = math.hypot(ax - linha["x_px"], ay - linha["y_px"])
                        if d <= raio:
                            custo[i, j] = d
                li, co = linear_sum_assignment(custo)
                for i, j in zip(li, co):
                    if custo[i, j] >= 1e6:
                        continue
                    id_ant = anteriores[i][0]
                    mapa[(arena, int(primeiros.loc[j, "id"]))] = id_ant
                    usados.add(j)
            for j, linha in primeiros.iterrows():
                if j in usados:
                    continue
                mapa[(arena, int(linha["id"]))] = prox_id
                prox_id += 1
            fim = (g.sort_values("quadro").groupby("id")
                   .last()[["x_px", "y_px"]].reset_index())
            novos_ultimos[arena] = [
                (mapa[(arena, int(r["id"]))], float(r["x_px"]), float(r["y_px"]))
                for _, r in fim.iterrows()]
        df["id"] = [mapa[(a, int(i))] for a, i in zip(df["arena"], df["id"])]
        ultimos = novos_ultimos
        canon.update(mapa)
        saidas.append(df)
        if not fixos.empty:
            saidas.append(fixos)

    if not saidas:
        sys.exit("Nenhum segmento produziu deteccoes.")
    total = pd.concat(saidas, ignore_index=True).sort_values(["quadro", "arena", "id"])
    total.to_csv(destino, index=False)
    for parte in partes:
        try:
            os.remove(parte)
        except OSError:
            pass
    print(f"[rastrear] {len(partes)} segmentos costurados em {destino} "
          f"({len(total)} linhas, {prox_id - 1} IDs)")
    return destino


def rastrear_paralelo(caminho: str, cfg: Dict, saida_csv: str, processos: int) -> str:
    """Divide o video em blocos de tempo contiguos e processa em paralelo.

    Ganho real em maquinas com muitos nucleos: cada processo decodifica um
    trecho diferente do arquivo. Use no maximo (nucleos - 1) processos.

    A cena permanente (e o fundo, quando o metodo e "fundo") sao calculados UMA
    vez aqui, sobre a filmagem inteira, e passados prontos para os processos.
    Deixar cada segmento calcular a sua tinha dois defeitos: gastava 120 buscas
    no arquivo por processo, e dava uma mascara de objeto permanente DIFERENTE
    em cada bloco do mesmo video. O segundo e o grave: a mediana temporal de um
    intervalo curto nao separa inseto de sujeira, porque o inseto parado entra
    na propria mediana e vira "fixo". Quanto mais processos, mais curto o bloco,
    pior o efeito.
    """
    from multiprocessing import Pool

    info = ler_info(caminho)
    passo = resolver_passo(cfg, info.fps)
    ini = int(cfg.get("quadro_inicial") or 0)
    fim = int(cfg.get("quadro_final") if cfg.get("quadro_final") is not None
              else info.n_quadros - 1)
    total = max(1, fim - ini + 1)
    processos = max(1, min(int(processos), 32))
    tamanho = math.ceil(total / processos)

    # calculadas uma vez, sobre a filmagem inteira, com o cfg original
    estatico = None
    if cfg.get("usar_fundo_estatico", True):
        estatico = fundo_estatico(
            caminho, cfg, int(cfg.get("estatico_n_amostras") or 120),
            verbose=False)
        print(f"[rastrear] cena permanente estimada UMA vez sobre a filmagem "
              f"inteira ({int(cfg.get('estatico_n_amostras') or 120)} quadros) "
              f"e compartilhada pelos processos", flush=True)
    fundo = None
    if str(cfg.get("metodo_deteccao", "blackhat")).lower() == "fundo":
        fundo = estimar_fundo(caminho, cfg)
    estatico_ini = cena_inicial(caminho, cfg, info) if estatico is not None else None

    tarefas, partes = [], []
    base = os.path.splitext(saida_csv)[0]
    for k in range(processos):
        s_ini = ini + k * tamanho
        if s_ini > fim:
            break
        # alinha o inicio do segmento a grade global de amostragem
        s_ini = ini + math.ceil((s_ini - ini) / passo) * passo
        s_fim = min(fim, ini + (k + 1) * tamanho - 1)
        if s_ini > s_fim:
            continue
        cfg_seg = dict(cfg)
        cfg_seg["quadro_inicial"] = s_ini
        cfg_seg["quadro_final"] = s_fim
        parte = f"{base}_parte{k:02d}.csv"
        partes.append(parte)
        tarefas.append((caminho, cfg_seg, parte, estatico, fundo, estatico_ini))

    print(f"[rastrear] {len(tarefas)} segmentos em paralelo "
          f"({tamanho} quadros cada, 1 quadro a cada {passo})")
    with Pool(processes=len(tarefas)) as pool:
        pool.map(_tarefa_segmento, tarefas)
    return _costurar(partes, saida_csv, cfg)


# ---------------------------------------------------------------------------
# Metricas
# ---------------------------------------------------------------------------

def so_deteccoes(df):
    """Deixa passar so o que e deteccao de inseto.

    Tira duas coisas: a posicao mantida por memoria de oclusao, que nao foi
    observada, e o objeto permanente, que foi observado mas nao e inseto.
    """
    if df is None or not len(df):
        return df
    if "status" not in df.columns:
        return df
    return df[~df["status"].isin(("perdido", "fixo", "descartado", "recusado"))]


def sem_fixos(df):
    """Tira o objeto permanente, e mantem a posicao mantida por oclusao.

    Serve para as contas que precisam da trilha continua de cada individuo: ali
    a linha "perdido" tem funcao, porque preenche o intervalo em que o inseto
    passou por baixo de alguma coisa. Ja o objeto permanente nao e individuo
    nenhum, e sem esta limpeza ele apareceria na tabela por individuo como um
    inseto de visibilidade zero.
    """
    if df is None or not len(df):
        return df
    if "status" in df.columns:
        df = df[~df["status"].isin(("fixo", "descartado", "recusado"))]
    if "id" in df.columns:
        df = df[df["id"] > 0]          # 0 = objeto permanente, -1 = candidato cortado
    return df


def _mediana_movel(v: np.ndarray, janela: int) -> np.ndarray:
    if janela < 3 or len(v) < janela:
        return v
    if janela % 2 == 0:
        janela += 1
    m = janela // 2
    ext = np.pad(v, (m, m), mode="edge")
    return np.array([np.median(ext[i:i + janela]) for i in range(len(v))])


def area_da_zona_px(z: Dict) -> float:
    tipo = z.get("tipo", "retangulo")
    if tipo == "circulo":
        return math.pi * float(z["raio"]) ** 2
    if tipo == "anel":
        return math.pi * (float(z["raio"]) ** 2 - float(z.get("raio_interno", 0)) ** 2)
    if tipo == "poligono":
        pts = np.array(z["pontos"], dtype=np.float32)
        return float(abs(cv2.contourArea(pts)))
    return float(z.get("largura", 0)) * float(z.get("altura", 0))


def celulas_validas_da_arena(a: Dict, grade: int):
    """Conjunto das celulas da grade cujo centro cai dentro da arena.

    Devolve tambem a origem e o tamanho da celula. So estas celulas contam na
    taxa de exploracao: sem isso, uma deteccao que cai numa celula de canto,
    fora do circulo, faz a taxa passar de 100%.
    """
    x, y, w, h = _bbox(a)
    lx, ly = w / grade, h / grade
    validas = set()
    for i in range(grade):
        for j in range(grade):
            cx = x + (i + 0.5) * lx
            cy = y + (j + 0.5) * ly
            if a.get("tipo") == "circulo":
                if math.hypot(cx - a["x"], cy - a["y"]) <= a["raio"]:
                    validas.add((i, j))
            else:
                validas.add((i, j))
    return validas, float(x), float(y), lx, ly


def calcular_metricas(csv_traj: Optional[str], cfg: Dict, fps: float,
                      t_ini: Optional[float] = None,
                      t_fim: Optional[float] = None,
                      df=None) -> Tuple[List[Dict], List[Dict]]:
    """Metricas por individuo. Aceita recorte de tempo em segundos.

    t_ini e t_fim recortam a janela analisada, o que permite gerar resultados
    por hora e acumulados sem reprocessar o video.
    """
    import pandas as pd

    if df is None:
        df = pd.read_csv(csv_traj)
    if df.empty:
        sys.exit("trajetorias.csv vazio: reveja limiar, area_min_px e blackhat_kernel.")
    df = sem_fixos(df)
    if df.empty:
        sys.exit("so havia objeto permanente no trajetorias.csv: nenhum inseto "
                 "foi rastreado. Reveja a deteccao na aba 3.")
    if t_ini is not None:
        df = df[df["tempo_s"] >= float(t_ini)]
    if t_fim is not None:
        df = df[df["tempo_s"] < float(t_fim)]
    if df.empty:
        return [], []
    if "arena" not in df.columns:
        df["arena"] = "arena"
    cfg = aplicar_escala(cfg)
    mmpx = cfg.get("mm_por_pixel")
    fator = float(mmpx) if mmpx else 1.0
    unid = "mm" if mmpx else "px"
    passo = resolver_passo(cfg, fps)
    dt = passo / fps if fps else 1.0
    v_imovel = float(cfg.get("vel_imovel") or 0.5)
    t_kd = float(cfg.get("tempo_knockdown_s") or 600.0)
    desloc_min = float(cfg.get("desloc_min_px") or 0.0) * fator
    zonas_por_arena = {a.get("nome", "arena"): (a.get("zonas") or [])
                       for a in (cfg.get("arenas") or [])}
    arena_por_nome = {a.get("nome", "arena"): a for a in (cfg.get("arenas") or [])}
    t_congelado = float(cfg.get("tempo_congelado_s") or 30.0)
    grade = max(2, int(cfg.get("grade_exploracao") or 7))
    n_amostras_video = int(df["quadro"].nunique())
    dt_amostra = dt

    resumo, series = [], []
    for (arena, ident), g in df.groupby(["arena", "id"]):
        g = g.sort_values("quadro")
        jan = int(cfg.get("suavizacao") or 0)
        x = _mediana_movel(g["x_px"].to_numpy(float), jan) * fator
        y = _mediana_movel(g["y_px"].to_numpy(float), jan) * fator
        t = g["tempo_s"].to_numpy(float)
        if len(x) < 3:
            continue
        dx, dy = np.diff(x), np.diff(y)
        passos = np.hypot(dx, dy)
        # deslocamentos abaixo do limiar sao tremor do centroide, nao caminhada
        passos_lim = np.where(passos >= desloc_min, passos, 0.0)
        dts = np.diff(t)
        dts[dts <= 0] = dt
        vel = passos_lim / dts

        dist_total = float(passos_lim.sum())
        dur = float(t[-1] - t[0]) or dt
        vel_media = dist_total / dur
        movendo = vel >= v_imovel
        vel_media_mov = float(vel[movendo].mean()) if movendo.any() else 0.0
        desloc = math.hypot(x[-1] - x[0], y[-1] - y[0])
        retilinearidade = desloc / dist_total if dist_total else np.nan

        moveu = passos_lim > 0
        ang = np.arctan2(dy, dx)[moveu]
        if len(ang) > 2:
            r_vet = float(np.hypot(np.cos(ang).mean(), np.sin(ang).mean()))
            passo_medio = float(passos_lim[moveu].mean())
            sinuosidade = (2 * ((passo_medio * ((1 + r_vet) / (1 - r_vet))) ** -0.5)
                           if r_vet < 1 and passo_medio > 0 else np.nan)
            virada = np.diff(ang)
            virada = (virada + np.pi) % (2 * np.pi) - np.pi
            ang_medio = float(np.degrees(np.abs(virada).mean()))
        else:
            sinuosidade, ang_medio = np.nan, np.nan

        imovel = ~movendo
        prop_imovel = float(imovel.mean())
        t_kd_obs, acum = np.nan, 0.0
        for flag, pt, tempo in zip(imovel, dts, t[1:]):
            acum = acum + pt if flag else 0.0
            if acum >= t_kd:
                t_kd_obs = float(tempo - acum)
                break

        # ---- aceleracao ------------------------------------------------
        if len(vel) > 2:
            acel = np.diff(vel) / dts[1:]
            acel_media = float(np.abs(acel).mean())
        else:
            acel_media = np.nan

        # ---- visibilidade (padrao ToxTrac) -----------------------------
        visiveis = (int((~g["status"].isin(("perdido", "fixo"))).sum())
                    if "status" in g else len(g))
        invisiveis = max(0, n_amostras_video - visiveis)
        primeiro = int(g["quadro"].min())
        ultimo = int(g["quadro"].max())

        # ---- eventos de imobilidade continua ---------------------------
        eventos, acumulado = [], 0.0
        for flag, pt in zip(imovel, dts):
            if flag:
                acumulado += pt
            else:
                if acumulado >= t_congelado:
                    eventos.append(acumulado)
                acumulado = 0.0
        if acumulado >= t_congelado:
            eventos.append(acumulado)

        # ---- exploracao por grade --------------------------------------
        a_geom = arena_por_nome.get(arena)
        if a_geom:
            validas, gx0, gy0, glx, gly = celulas_validas_da_arena(a_geom, grade)
            n_cel = len(validas)
            visitadas = set()
            for px, py in zip(x / fator, y / fator):
                ci = int((px - gx0) // glx) if glx > 0 else 0
                cj = int((py - gy0) // gly) if gly > 0 else 0
                if (ci, cj) in validas:
                    visitadas.add((ci, cj))
            n_exploradas = len(visitadas)
            taxa_expl = min(100.0, 100.0 * n_exploradas / max(1, n_cel))
        else:
            n_cel, n_exploradas, taxa_expl = np.nan, np.nan, np.nan

        linha = {
            "arena": arena,
            "id": int(ident),
            "n_registros": int(len(g)),
            "prop_interpolado": round(float((g["status"] == "perdido").mean()), 4),
            "tempo_analisado_s": round(dur, 1),
            f"distancia_total_{unid}": round(dist_total, 2),
            f"velocidade_media_{unid}_s": round(vel_media, 4),
            f"velocidade_media_em_movimento_{unid}_s": round(vel_media_mov, 4),
            f"velocidade_maxima_{unid}_s": round(float(vel.max()) if len(vel) else 0, 4),
            f"velocidade_p99_{unid}_s": round(
                float(np.percentile(vel, 99)) if len(vel) else 0, 4),
            "retilinearidade_0a1": round(float(retilinearidade), 4) if np.isfinite(retilinearidade) else np.nan,
            "sinuosidade": round(float(sinuosidade), 4) if np.isfinite(sinuosidade) else np.nan,
            "angulo_virada_medio_graus": round(ang_medio, 2) if np.isfinite(ang_medio) else np.nan,
            "prop_tempo_parado": round(prop_imovel, 4),
            "tempo_parado_s": round(float(dts[imovel].sum()), 1),
            "tempo_ate_imobilizacao_s": round(t_kd_obs, 1) if np.isfinite(t_kd_obs) else np.nan,
            # ---- bloco no padrao do painel do ToxTrac -------------------
            f"aceleracao_media_{unid}_s2": (round(acel_media, 4)
                                            if np.isfinite(acel_media) else np.nan),
            "taxa_mobilidade_pct": round(100.0 * float(movendo.mean()), 2),
            "quadros_visiveis": visiveis,
            "tempo_visivel_s": round(visiveis * dt_amostra, 1),
            "quadros_invisiveis": invisiveis,
            "tempo_invisivel_s": round(invisiveis * dt_amostra, 1),
            "taxa_visibilidade_pct": round(100.0 * visiveis / max(1, n_amostras_video), 2),
            "taxa_invisibilidade_pct": round(
                100.0 - 100.0 * visiveis / max(1, n_amostras_video), 2),
            "primeiro_quadro_visivel": primeiro,
            "ultimo_quadro_visivel": ultimo,
            "areas_exploradas": n_exploradas,
            "areas_totais": n_cel,
            "taxa_exploracao_pct": (round(taxa_expl, 2)
                                    if np.isfinite(taxa_expl) else np.nan),
            "eventos_imobilidade": len(eventos),
            "tempo_total_imovel_eventos_s": round(float(sum(eventos)), 1),
            "tempo_medio_evento_imovel_s": (round(float(np.mean(eventos)), 1)
                                            if eventos else 0.0),
        }

        for z in zonas_por_arena.get(arena, []):
            nome = z.get("nome", "zona")
            dentro = np.array([dentro_da_zona(px / fator, py / fator, z)
                               for px, py in zip(x, y)])
            tempo_zona = float(dentro[1:].astype(float) @ dts)
            tempo_fora = max(0.0, dur - tempo_zona)
            n_dentro = int(dentro.sum())
            linha[f"area_{nome}_{unid}2"] = round(area_da_zona_px(z) * fator ** 2, 2)
            linha[f"tempo_em_{nome}_s"] = round(tempo_zona, 1)
            linha[f"tempo_em_{nome}_min"] = round(tempo_zona / 60, 2)
            linha[f"prop_tempo_em_{nome}"] = round(tempo_zona / dur, 4)
            linha[f"taxa_dentro_{nome}_pct"] = round(100.0 * tempo_zona / dur, 2)
            linha[f"tempo_fora_{nome}_s"] = round(tempo_fora, 1)
            linha[f"taxa_fora_{nome}_pct"] = round(100.0 * tempo_fora / dur, 2)
            linha[f"quadros_dentro_{nome}"] = n_dentro
            linha[f"quadros_fora_{nome}"] = int(len(dentro) - n_dentro)
            linha[f"entradas_em_{nome}"] = int(np.sum((~dentro[:-1]) & dentro[1:]))
            linha[f"saidas_de_{nome}"] = int(np.sum(dentro[:-1] & (~dentro[1:])))
            lat = float(t[int(np.argmax(dentro))] - t[0]) if dentro.any() else np.nan
            linha[f"latencia_1a_entrada_{nome}_s"] = round(lat, 1) if np.isfinite(lat) else np.nan
            dist_dentro = float(passos_lim[dentro[1:]].sum())
            linha[f"distancia_dentro_de_{nome}_{unid}"] = round(dist_dentro, 2)

        resumo.append(linha)
        for ti, xi, yi, vi in zip(t[1:], x[1:], y[1:], vel):
            series.append({"arena": arena, "id": int(ident),
                           "tempo_s": round(float(ti), 2),
                           f"x_{unid}": round(float(xi), 2),
                           f"y_{unid}": round(float(yi), 2),
                           f"velocidade_{unid}_s": round(float(vi), 4)})
    return resumo, series


# Nomes do ToxTrac, para a planilha sair na mesma nomenclatura usada na
# literatura de rastreamento de insetos. A ordem e a mesma da saida dele.
# (rotulo do ToxTrac, coluna interna, formato)
#   formato: "" = como esta, "ms" = converter segundos para m:s
COLUNAS_TOXTRAC: List[Tuple[str, str, str]] = [
    ("Av. Speed (mm/s)",          "velocidade_media_{u}_s",             ""),
    ("Mob. Av. Speed (mm/s)",     "velocidade_media_em_movimento_{u}_s", ""),
    ("Av. Accel (mm/s^2)",        "aceleracao_media_{u}_s2",            ""),
    ("Mobility Rate (%)",         "taxa_mobilidade_pct",                ""),
    ("Visible Frames",            "quadros_visiveis",                   ""),
    ("Visible Time (m:s)",        "tempo_visivel_s",                    "ms"),
    ("Invisible Frames",          "quadros_invisiveis",                 ""),
    ("Invisible Time (m:s)",      "tempo_invisivel_s",                  "ms"),
    ("First Visible Frame",       "primeiro_quadro_visivel",            ""),
    ("Last Visible Frame",        "ultimo_quadro_visivel",              ""),
    ("Visibility Rate (%)",       "taxa_visibilidade_pct",              ""),
    ("Invisibility Rate (%)",     "taxa_invisibilidade_pct",            ""),
    ("Explored Areas",            "areas_exploradas",                   ""),
    ("Number of Areas",           "areas_totais",                       ""),
    ("Exploration Rate (%)",      "taxa_exploracao_pct",                ""),
    ("Total Distance (mm)",       "distancia_total_{u}",                ""),
    ("Transitions In",            "entradas_em_{z}",                    ""),
    ("Transitions Out",           "saidas_de_{z}",                      ""),
    ("Frozen Events",             "eventos_imobilidade",                ""),
    ("Tot. Time Frozen (m:s)",    "tempo_total_imovel_eventos_s",       "ms"),
    ("Avg. Time Frozen (m:s)",    "tempo_medio_evento_imovel_s",        "ms"),
]


def tabela_toxtrac(resumo: List[Dict], cfg: Dict, zona: Optional[str] = None):
    """As mesmas metricas, com os rotulos e a ordem do ToxTrac.

    Nao calcula nada novo: e a tabela de sempre renomeada. Serve para comparar
    com a literatura, que quase toda reporta nessa nomenclatura, e para o
    revisor reconhecer as colunas sem tradutor.

    Transitions In e Transitions Out sao contadas na zona indicada; sem zona
    indicada, usa a primeira zona encontrada (no ensaio de disco foliar, o
    disco).
    """
    import pandas as pd

    if not resumo:
        return pd.DataFrame()
    u = "mm" if cfg.get("mm_por_pixel") else "px"
    if zona is None:
        for L in resumo:
            for k in L:
                if k.startswith("entradas_em_"):
                    zona = k[len("entradas_em_"):]
                    break
            if zona:
                break
    zona = zona or "disco"

    linhas = []
    for L in resumo:
        linha = {"Video": L.get("video", ""), "Arena": L.get("arena", ""),
                 "ID": L.get("id", ""), "Window": L.get("janela", "total")}
        for rotulo, chave, fmt in COLUNAS_TOXTRAC:
            v = L.get(chave.format(u=u, z=zona))
            linha[rotulo] = _mmss(v) if (fmt == "ms" and v is not None) else v
        linhas.append(linha)
    df = pd.DataFrame(linhas)
    # o rotulo traz "mm" fixo; se a filmagem nao tem escala, avisa no cabecalho
    if u == "px":
        df = df.rename(columns={c: c.replace("mm", "px") for c in df.columns
                                if "mm" in c})
    return df


def exportar_excel(resumo: List[Dict], series: List[Dict], destino: str,
                   nome_video: str, cfg: Dict) -> str:
    import pandas as pd
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    dfr = pd.DataFrame(resumo)
    if dfr.empty:
        sys.exit("Nenhuma trilha valida para exportar.")
    dfs = pd.DataFrame(series)

    blocos = [dfr]
    for arena, g in dfr.groupby("arena"):
        m = g.select_dtypes("number").mean(numeric_only=True).round(4).to_dict()
        m.update({"arena": arena, "id": "MEDIA"})
        blocos.append(pd.DataFrame([m]))
    geral = dfr.select_dtypes("number").mean(numeric_only=True).round(4).to_dict()
    geral.update({"arena": "TODAS", "id": "MEDIA GERAL"})
    blocos.append(pd.DataFrame([geral]))
    final = pd.concat(blocos, ignore_index=True)[dfr.columns]

    with pd.ExcelWriter(destino, engine="openpyxl") as wr:
        final.to_excel(wr, sheet_name="analise", index=False, startrow=2)
        try:
            tox = tabela_toxtrac(resumo, cfg)
            if not tox.empty:
                tox.to_excel(wr, sheet_name="ToxTrac", index=False)
        except Exception as exc:
            print(f"[aviso] aba ToxTrac nao saiu: {exc}")
        if not dfs.empty:
            limite = 1000000
            dfs.head(limite).to_excel(wr, sheet_name="serie_temporal", index=False)
        ws = wr.sheets["analise"]
        unid = "mm" if cfg.get("mm_por_pixel") else "px"
        ws["A1"] = f"Analise comportamental: {nome_video}"
        ws["A1"].font = Font(bold=True, size=12)
        ws["A2"] = (f"Unidade: {unid} | parado abaixo de {cfg.get('vel_imovel')} {unid}/s | "
                    f"deslocamento minimo considerado: {cfg.get('desloc_min_px')} px | "
                    f"1 quadro a cada {cfg.get('intervalo_s') or cfg.get('passo')} "
                    f"{'s' if cfg.get('intervalo_s') else 'quadros'}")
        verde = PatternFill("solid", fgColor="C6E0B4")
        cinza = PatternFill("solid", fgColor="D9D9D9")
        amarelo = PatternFill("solid", fgColor="FFF2CC")
        b = Side(style="thin")
        borda = Border(top=b, bottom=b, left=b, right=b)
        ncol = len(final.columns)
        for j in range(1, ncol + 1):
            c = ws.cell(row=3, column=j)
            c.fill, c.font = verde, Font(bold=True)
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = borda
        for i in range(4, 4 + len(final)):
            eh_media = str(ws.cell(row=i, column=2).value).startswith("MEDIA")
            for j in range(1, ncol + 1):
                c = ws.cell(row=i, column=j)
                c.border = borda
                c.alignment = Alignment(horizontal="center")
                if eh_media:
                    c.fill, c.font = amarelo, Font(bold=True)
                elif i % 2 == 1:
                    c.fill = cinza
        for j in range(1, ncol + 1):
            ws.column_dimensions[get_column_letter(j)].width = 16
        ws.freeze_panes = "C4"
    print(f"[metricas] planilha gravada em {destino}")
    return destino


# ---------------------------------------------------------------------------
# Video de conferencia
# ---------------------------------------------------------------------------

def video_conferencia(caminho: str, csv_traj: str, cfg: Dict, destino: str,
                      segundos: float = 30.0) -> str:
    import pandas as pd
    info = ler_info(caminho)
    df = sem_fixos(pd.read_csv(csv_traj))
    if "arena" not in df.columns:
        df["arena"] = "arena"
    inicio = int(cfg.get("quadro_inicial") or 0)
    limite = int(inicio + segundos * (info.fps or 30))
    df = df[df["quadro"] <= limite]
    por_quadro = {q: g[["arena", "id", "x_px", "y_px"]].values
                  for q, g in df.groupby("quadro")}
    cores = [(0, 0, 255), (0, 200, 0), (255, 0, 0), (0, 200, 255), (255, 0, 255),
             (255, 200, 0), (128, 0, 255), (0, 128, 128), (200, 200, 0), (100, 100, 255)]
    escritor, rastro = None, {}
    arenas = cfg.get("arenas") or []
    for idx, img in iterar_quadros(caminho, cfg, cinza=False):
        if idx > limite:
            break
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        vis = img.copy()
        for a in arenas:
            desenhar_forma_cv(vis, a, (0, 140, 255), 2)
            for z in (a.get("zonas") or []):
                desenhar_forma_cv(vis, z, (255, 0, 255), 2)
        for arena, ident, x, y in por_quadro.get(idx, []):
            chave = (arena, int(ident))
            cor = cores[int(ident) % len(cores)]
            rastro.setdefault(chave, []).append((int(float(x)), int(float(y))))
            pts = rastro[chave][-200:]
            for p, q in zip(pts, pts[1:]):
                cv2.line(vis, p, q, cor, 1)
            cv2.circle(vis, (int(float(x)), int(float(y))), 9, cor, 2)
            cv2.putText(vis, str(int(ident)), (int(float(x)) + 10, int(float(y)) - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, cor, 1)
        if escritor is None:
            hh, ww = vis.shape[:2]
            escritor = cv2.VideoWriter(destino, cv2.VideoWriter_fourcc(*"mp4v"),
                                       max(1.0, (info.fps or 30) / resolver_passo(cfg, info.fps)),
                                       (ww, hh))
        escritor.write(vis)
    if escritor:
        escritor.release()
    print(f"[conferir] video anotado em {destino}")
    return destino


# ---------------------------------------------------------------------------
# Mapa de calor
# ---------------------------------------------------------------------------

def mapa_calor(caminho: str, csv_traj: str, cfg: Dict, destino: str,
               sigma: float = 9.0, transparencia: float = 0.55) -> str:
    """Mapa de calor de ocupacao, sobreposto ao quadro do video.

    Cada arena e normalizada pelo proprio maximo, de modo que placas com
    numeros diferentes de insetos continuem comparaveis entre si.
    """
    import pandas as pd

    cap = cv2.VideoCapture(caminho)
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(cfg.get("quadro_inicial") or 0))
    ok, base = cap.read()
    cap.release()
    if not ok:
        raise RuntimeError("Nao foi possivel ler o quadro base para o mapa de calor.")
    base = _preparar(base, cfg)
    if base.ndim == 2:
        base = cv2.cvtColor(base, cv2.COLOR_GRAY2BGR)
    h, w = base.shape[:2]

    df = pd.read_csv(csv_traj)
    if df.empty:
        raise RuntimeError("trajetorias.csv vazio.")
    if "arena" not in df.columns:
        df["arena"] = "arena"
    df = so_deteccoes(df)

    acumulado = np.zeros((h, w), np.float32)
    xs = df["x_px"].to_numpy(int).clip(0, w - 1)
    ys = df["y_px"].to_numpy(int).clip(0, h - 1)
    np.add.at(acumulado, (ys, xs), 1.0)
    k = int(max(3, sigma * 4) // 2 * 2 + 1)
    acumulado = cv2.GaussianBlur(acumulado, (k, k), sigma)

    arenas = arenas_efetivas(cfg, (h, w))
    normalizado = np.zeros((h, w), np.float32)
    mascara_total = np.zeros((h, w), np.uint8)
    for a in arenas:
        x, y, aw, ah = _bbox(a)
        x, y = max(0, x), max(0, y)
        aw, ah = min(aw, w - x), min(ah, h - y)
        if aw <= 0 or ah <= 0:
            continue
        m = _mascara(a, (ah, aw), (x, y))
        regiao = acumulado[y:y + ah, x:x + aw]
        pico = float(regiao[m > 0].max()) if (m > 0).any() else 0.0
        if pico > 0:
            normalizado[y:y + ah, x:x + aw] = np.where(m > 0, regiao / pico,
                                                       normalizado[y:y + ah, x:x + aw])
        mascara_total[y:y + ah, x:x + aw] = np.maximum(
            mascara_total[y:y + ah, x:x + aw], m)

    cores = cv2.applyColorMap((normalizado * 255).astype(np.uint8), cv2.COLORMAP_JET)
    saida = base.copy()
    onde = mascara_total > 0
    saida[onde] = cv2.addWeighted(base, 1 - transparencia,
                                  cores, transparencia, 0)[onde]
    for a in arenas:
        desenhar_forma_cv(saida, a, (255, 255, 255), 2)
        for z in (a.get("zonas") or []):
            desenhar_forma_cv(saida, z, (255, 255, 255), 1)
        cv2.putText(saida, str(a.get("nome", "")), canto_do_rotulo(a),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)
    cv2.imwrite(destino, saida)
    print(f"[mapa] mapa de calor gravado em {destino}")
    return destino


# ---------------------------------------------------------------------------
# Tabela simples e consolidacao de varios videos
# ---------------------------------------------------------------------------

COLUNAS_SIMPLES_BASE = [
    "video", "arena", "n_insetos", "tempo_analisado_s",
    "distancia_total", "velocidade_media", "prop_tempo_parado",
]


def tabela_simples(resumo: List[Dict], destino: Optional[str] = None):
    """Uma linha por arena (tratamento), com a media dos individuos.

    E a tabela que vai direto para a analise estatistica: cada arena de cada
    video e uma unidade experimental.
    """
    import pandas as pd

    df = pd.DataFrame(resumo)
    if df.empty:
        return df
    if "video" not in df.columns:
        df["video"] = ""
    chaves = ["video", "arena"] + (["janela"] if "janela" in df.columns else [])
    numericas = df.select_dtypes("number").columns.tolist()
    agrupado = df.groupby(chaves, as_index=False)[numericas].mean()
    contagem = df.groupby(chaves, as_index=False)["id"].count()
    contagem = contagem.rename(columns={"id": "n_insetos"})
    tab = agrupado.merge(contagem, on=chaves)
    if "janela" in tab.columns:
        import re as _re

        def _chave(v):
            v = str(v)
            if v == "total":
                return (0, 0, 0)
            n = _re.search(r"(\d+)", v)
            k = int(n.group(1)) if n else 0
            return (1, k, 1 if v.startswith("ate") else 0)

        tab["_o"] = tab["janela"].map(_chave)
        tab = tab.sort_values(["video", "arena", "_o"]).drop(columns="_o")
    # ordena as colunas: identificacao, contagem, depois o resto
    frente = chaves + ["n_insetos"]
    resto = [c for c in tab.columns if c not in frente and c != "id"]
    tab = tab[frente + resto].round(4)
    if destino:
        os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)
        if destino.lower().endswith(".csv"):
            tab.to_csv(destino, index=False, sep=";", decimal=",")
        else:
            tab.to_excel(destino, index=False)
        print(f"[tabela] tabela simples gravada em {destino}")
    return tab


# ---------------------------------------------------------------------------
# Metricas por placa (unidade experimental), sem depender de identidade
# ---------------------------------------------------------------------------

def metricas_placa(csv_traj: Optional[str], cfg: Dict, fps: float,
                   t_ini: Optional[float] = None,
                   t_fim: Optional[float] = None,
                   df=None) -> List[Dict]:
    """Uma linha por placa, calculada sobre as deteccoes, nao sobre as trilhas.

    Existe porque a unidade experimental do ensaio e a placa, e porque toda
    metrica que e "media dos individuos" depende de o numero de identidades
    estar certo: se o rastreador fragmenta uma trilha em cem pedacos, a media
    por individuo cai cem vezes, mesmo com a deteccao correta.

    Aqui nada disso acontece. As metricas de ocupacao (tempo no disco) saem da
    contagem de insetos detectados dentro e fora da zona a cada quadro, no
    estilo de amostragem por varredura. As metricas de deslocamento saem do
    pareamento entre dois quadros consecutivos apenas, que e robusto mesmo
    quando a identidade nao se sustenta ao longo de uma hora.

    A normalizacao usa o numero de insetos declarado na placa (n_esperado). Se
    ele nao estiver preenchido, usa a media de insetos detectados por quadro.
    """
    import pandas as pd
    from scipy.optimize import linear_sum_assignment

    if df is None:
        df = pd.read_csv(csv_traj)
    if df.empty:
        return []
    if t_ini is not None:
        df = df[df["tempo_s"] >= float(t_ini)]
    if t_fim is not None:
        df = df[df["tempo_s"] < float(t_fim)]
    if df.empty:
        return []
    if "arena" not in df.columns:
        df["arena"] = "arena"
    # objetos permanentes: contados por placa, nunca somados as metricas
    if "status" in df.columns:
        fx = df[df["status"] == "fixo"]
        # conta OBJETOS distintos, nao deteccoes: "2 objetos permanentes" diz
        # alguma coisa, "156 deteccoes de objeto permanente" nao diz
        fixos_por_arena = {}
        if len(fx) and "arena" in fx.columns:
            passo_mm = 2.0
            mmpx0 = cfg.get("mm_por_pixel")
            lado0 = (passo_mm / float(mmpx0)) if mmpx0 else passo_mm
            for nm, gg in fx.groupby("arena"):
                fixos_por_arena[nm] = len(set(zip(
                    np.floor(gg["x_px"].to_numpy(float) / lado0).astype(int),
                    np.floor(gg["y_px"].to_numpy(float) / lado0).astype(int))))
    else:
        fixos_por_arena = {}
    # candidatos que passaram nos filtros de area e extensao mas nao couberam no
    # n_esperado. Contados ANTES de so_deteccoes, que e onde eles saem.
    descartados_por_arena = {}
    recusados_por_arena = {}
    if "status" in df.columns:
        dsc = df[df["status"] == "descartado"]
        if len(dsc) and "arena" in dsc.columns:
            descartados_por_arena = dsc.groupby("arena").size().to_dict()
        rcs = df[df["status"] == "recusado"]
        if len(rcs) and "arena" in rcs.columns:
            recusados_por_arena = rcs.groupby("arena").size().to_dict()
    if "status" in df.columns:          # posicao mantida por oclusao nao e deteccao
        df = so_deteccoes(df)
    if df.empty:
        return []

    cfg = aplicar_escala(cfg)
    mmpx = cfg.get("mm_por_pixel")
    fator = float(mmpx) if mmpx else 1.0
    unid = "mm" if mmpx else "px"
    passo = resolver_passo(cfg, fps)
    dt = passo / fps if fps else 1.0
    quadros = np.sort(df["quadro"].unique())
    n_amostras = int(len(quadros))
    duracao_s = n_amostras * dt
    dist_max = float(cfg.get("dist_max_px") or 25.0)
    desloc_min = float(cfg.get("desloc_min_px") or 0.0)
    v_imovel = float(cfg.get("vel_imovel") or 0.5)
    grade = max(2, int(cfg.get("grade_exploracao") or 7))
    arenas_cfg = {a.get("nome", "arena"): a for a in (cfg.get("arenas") or [])}

    saida: List[Dict] = []
    for arena, g in df.groupby("arena"):
        a_geom = arenas_cfg.get(arena, {})
        zonas = a_geom.get("zonas") or []
        n_decl = a_geom.get("n_esperado")
        try:
            n_decl = float(n_decl) if n_decl else 0.0
        except (TypeError, ValueError):
            n_decl = 0.0

        n_det = int(len(g))
        det_por_quadro = n_det / max(1, n_amostras)
        blocos_lidos = int(g["bloco"].nunique()) if "bloco" in g.columns else 1
        base = n_decl if n_decl > 0 else max(det_por_quadro, 1e-9)
        # inseto imovel: coincide com a cena do trecho mas nao existia na cena
        # inicial (coluna fixo = 2). Conta como inseto visto; aqui sai separado.
        n_imv = int((pd.to_numeric(g["fixo"], errors="coerce") == 2).sum()) \
            if "fixo" in g.columns else 0
        imv_por_quadro = n_imv / max(1, n_amostras)

        linha: Dict = {
            "arena": arena,
            "insetos_declarados": int(n_decl) if n_decl else np.nan,
            "amostras_analisadas": n_amostras,
            "tempo_analisado_min": round(duracao_s / 60.0, 2),
            "trechos_lidos": blocos_lidos,
            "deteccoes_totais": n_det,
            "insetos_detectados_por_quadro": round(det_por_quadro, 3),
            "insetos_moveis_por_quadro": round(det_por_quadro - imv_por_quadro, 3),
            "insetos_imoveis_por_quadro": round(imv_por_quadro, 3),
            "insetos_nao_vistos_por_quadro": (round(max(0.0, n_decl - det_por_quadro), 3)
                                             if n_decl > 0 else np.nan),
            "taxa_deteccao_pct": (round(100.0 * det_por_quadro / n_decl, 1)
                                  if n_decl > 0 else np.nan),
        }

        # ---- candidatos ANTES do corte por limitar_ao_n ---------------------
        # A taxa de deteccao acima e contada DEPOIS do corte: com limitar_ao_n
        # ligado ela nunca passa de 100%, mesmo que o detector tenha encontrado
        # o triplo do declarado. Sem estas duas colunas nao da para distinguir
        # sub-deteccao de super-deteccao, que sao causas opostas do mesmo
        # sintoma (trilha estilhacada) e pedem correcoes contrarias.
        n_desc = float(descartados_por_arena.get(arena, 0))
        n_rec = float(recusados_por_arena.get(arena, 0))
        brutos_por_quadro = (n_det + n_desc + n_rec) / max(1, n_amostras)
        linha["candidatos_brutos_por_quadro"] = round(brutos_por_quadro, 3)
        linha["razao_candidatos_declarado"] = (
            round(brutos_por_quadro / n_decl, 3) if n_decl > 0 else np.nan)
        # quanto do bruto o classificador recusou. Perto de zero com muitos
        # candidatos brutos significa classificador desligado ou permissivo
        # demais; perto de 1 significa que ele esta comendo inseto.
        linha["recusados_por_quadro"] = round(n_rec / max(1, n_amostras), 3)
        linha["frac_recusada_pelo_classificador"] = (
            round(n_rec / max(n_det + n_desc + n_rec, 1), 3) if n_rec else np.nan)

        # ---- ocupacao das zonas, por contagem (amostragem por varredura) ----
        px = g["x_px"].to_numpy(float)
        py = g["y_px"].to_numpy(float)

        # ---- distancias continuas -------------------------------------------
        # Alternativa continua ao dentro/fora binario: um inseto a 2 mm da borda
        # do disco e um inseto do outro lado da placa contam igual num indice de
        # ocupacao, e nao deveriam.
        try:
            cxa, cya = centro_da_forma(a_geom) if a_geom else (np.nan, np.nan)
        except (KeyError, TypeError, ValueError):
            cxa, cya = np.nan, np.nan
        if np.isfinite(cxa):
            d_centro = np.hypot(px - cxa, py - cya)
            linha[f"dist_media_ao_centro_da_arena_{unid}"] = round(
                float(d_centro.mean()) * fator, 2)
            if a_geom.get("tipo") == "circulo" and a_geom.get("raio"):
                raio = float(a_geom["raio"])
                d_parede = np.clip(raio - d_centro, 0, None)
                linha[f"dist_media_a_parede_{unid}"] = round(
                    float(d_parede.mean()) * fator, 2)
                # tigmotaxia: faixa externa com 10% do raio
                linha["pct_tempo_junto_a_parede"] = round(
                    100.0 * float((d_parede <= 0.10 * raio).mean()), 2)
        for z in zonas:
            nome = z.get("nome", "zona")
            dentro = np.array([dentro_da_zona(a, b, z) for a, b in zip(px, py)],
                              dtype=bool)
            n_dentro = int(dentro.sum())
            prop = n_dentro / max(1, n_det)
            med_dentro = n_dentro / max(1, n_amostras)
            area_z = area_da_zona_px(z)
            area_a = area_da_zona_px(a_geom) if a_geom else np.nan
            fracao_area = (area_z / area_a) if area_a else np.nan
            linha[f"insetos_em_{nome}_media"] = round(med_dentro, 3)
            linha[f"prop_insetos_em_{nome}"] = round(prop, 4)
            linha[f"pct_insetos_em_{nome}"] = round(100.0 * prop, 2)
            linha[f"tempo_por_inseto_em_{nome}_min"] = round(
                prop * duracao_s / 60.0, 2)
            linha[f"indice_preferencia_{nome}"] = (
                round(prop / fracao_area, 3)
                if fracao_area and fracao_area > 0 else np.nan)
            try:
                czx, czy = centro_da_forma(z)
            except (KeyError, TypeError, ValueError):
                czx, czy = np.nan, np.nan
            if np.isfinite(czx):
                dz = np.hypot(px - czx, py - czy)
                linha[f"dist_media_ao_centro_do_{nome}_{unid}"] = round(
                    float(dz.mean()) * fator, 2)
                if z.get("tipo") == "circulo" and z.get("raio"):
                    borda = np.abs(dz - float(z["raio"]))
                    linha[f"dist_media_a_borda_do_{nome}_{unid}"] = round(
                        float(borda.mean()) * fator, 2)
            linha[f"area_{nome}_{unid}2"] = round(area_z * fator ** 2, 1)

        # ---- deslocamento por pareamento de um passo ------------------------
        por_quadro = {int(k): v[["x_px", "y_px"]].to_numpy(float)
                      for k, v in g.groupby("quadro")}
        # Intervalo entre os dois quadros comparados. Quadro a quadro (n_int=1)
        # cada passo carrega o erro de posicao inteiro, e como erro sempre SOMA
        # comprimento e nunca cancela, a distancia cresce com a taxa de leitura
        # em vez de crescer com o movimento: medido no Dia 3 (14/09/2026), a
        # velocidade cai de 5,72 mm/s em 0,067 s para 0,43 mm/s em 2 s, sem
        # estabilizar. Com intervalo_passo_s declarado, o passo e medido nesse
        # intervalo. Sem a chave, n_int=1 e nada muda.
        n_int = max(1, int(round(float(cfg.get("intervalo_passo_s") or 0.0)
                                 * (1.0 / dt if dt else 1.0))))
        dt_passo = dt * n_int
        passos: List[float] = []
        # janelas que NAO se sobrepoem: com passo deslizante cada intervalo
        # entraria n_int vezes na soma e a distancia total sairia multiplicada.
        for k0, k1 in zip(quadros[0:-n_int:n_int], quadros[n_int::n_int]):
            # com leitura intermitente, entre um trecho e o seguinte ha um salto
            # de minutos. Parear as duas pontas desse salto inventaria um
            # deslocamento que ninguem observou.
            if int(k1) - int(k0) != passo * n_int:
                continue
            A = por_quadro.get(int(k0))
            B = por_quadro.get(int(k1))
            if A is None or B is None or not len(A) or not len(B):
                continue
            C = np.hypot(A[:, 0][:, None] - B[None, :, 0],
                         A[:, 1][:, None] - B[None, :, 1])
            li, co = linear_sum_assignment(C)
            for i, j in zip(li, co):
                d = float(C[i, j])
                if d <= dist_max:
                    passos.append(d)
        pa = np.array(passos, dtype=float)
        if len(pa):
            pa_lim = np.where(pa >= desloc_min, pa, 0.0) * fator
            vel = pa_lim / dt_passo
            dist_total = float(pa_lim.sum())
            linha[f"distancia_por_inseto_{unid}"] = round(dist_total / base, 1)
            # a distancia e cumulativa: so e comparavel entre leituras de mesma
            # duracao observada. Com leitura intermitente isso muda de video para
            # video, entao vai tambem a versao por minuto observado, que e
            # comparavel sempre.
            linha[f"distancia_por_inseto_{unid}_por_min"] = round(
                dist_total / base / max(duracao_s / 60.0, 1e-9), 2)
            linha[f"velocidade_media_{unid}_s"] = round(
                dist_total / base / max(duracao_s, dt), 4)
            movendo = vel >= v_imovel
            linha[f"velocidade_media_em_movimento_{unid}_s"] = (
                round(float(vel[movendo].mean()), 3) if movendo.any() else 0.0)
            linha[f"velocidade_maxima_{unid}_s"] = round(float(vel.max()), 3)
            # O maximo e dominado por um unico passo e, com o pareamento
            # limitado a dist_max, satura exatamente nesse teto: em 20 placas do
            # mesmo ensaio ele deu 152,1 mm/s com amplitude de 0,04% entre elas,
            # 65x a velocidade media. Isso nao e o animal, e o parametro. O p99
            # nao se deixa dominar por um salto, e prop_passos_no_teto diz
            # quantos passos encostaram no limite, que e o sinal de que a
            # trilha esta pulando de um inseto para outro.
            linha[f"velocidade_p99_{unid}_s"] = round(float(np.percentile(vel, 99)), 3)
            linha["prop_passos_no_teto"] = round(
                float(np.mean(pa >= 0.95 * dist_max)), 4)
            linha["taxa_mobilidade_pct"] = round(100.0 * float(movendo.mean()), 2)
            linha["prop_tempo_parado"] = round(1.0 - float(movendo.mean()), 4)
            # Medida de atividade que nao depende de somar comprimento: com o
            # inseto parado a maior parte do tempo, distancia e velocidade
            # media sao dominadas pelo erro de posicao, enquanto um limiar
            # bem acima desse erro (0,2 a 0,3 mm) nunca e cruzado por ele.
            lim_mov = float(cfg.get("limiar_movimento_mm") or 1.0)
            if mmpx:
                linha["prop_intervalos_moveis"] = round(
                    float(np.mean(pa * fator >= lim_mov)), 4)
                linha["limiar_movimento_mm"] = lim_mov
                linha["intervalo_do_passo_s"] = round(dt_passo, 3)
            linha["passos_pareados"] = int(len(pa))
        else:
            for c in (f"distancia_por_inseto_{unid}", f"velocidade_media_{unid}_s",
                      f"velocidade_media_em_movimento_{unid}_s",
                      f"velocidade_maxima_{unid}_s", f"velocidade_p99_{unid}_s",
                      "prop_passos_no_teto", "taxa_mobilidade_pct",
                      "prop_tempo_parado"):
                linha[c] = np.nan
            linha["passos_pareados"] = 0

        # ---- qualidade do rastreamento daquela placa -----------------------
        # Sem isto, uma placa em que o software so viu um cisco parado entra na
        # analise com aparencia de dado: ela rende "100% de ocupacao do disco" e
        # uma mobilidade alta, porque as poucas deteccoes pulam de um objeto
        # para outro. Medido em filmagens de validacao: placas rastreadas de
        # verdade tocaram mais de mil celulas de 2 mm em 105 min; placas com
        # cisco tocaram entre 4 e 79.
        cel_mm = 2.0
        lado = cel_mm / fator if fator else cel_mm
        toc = set(zip(np.floor(px / lado).astype(int),
                      np.floor(py / lado).astype(int)))
        linha["celulas_visitadas"] = len(toc)
        linha["objetos_fixos"] = int(fixos_por_arena.get(arena, 0))
        # fracao da placa que as deteccoes de fato percorreram. E preferivel a
        # contagem crua de celulas porque nao depende da duracao da leitura nem
        # do tamanho da placa: serve igual para 20 min e para 2 h, para placa de
        # 60 mm e de 150 mm.
        area_arena = area_da_zona_px(a_geom) if a_geom else 0.0
        pct_area = (100.0 * len(toc) * (lado ** 2) / area_arena
                    if area_arena > 0 else np.nan)
        linha["area_percorrida_pct"] = (round(float(pct_area), 2)
                                        if pct_area == pct_area else np.nan)
        minimo = float(cfg.get("area_percorrida_min_pct") or 5.0)
        linha["rastreamento"] = ("util" if (pct_area == pct_area
                                            and pct_area >= minimo)
                                 else "descartar")

        # ---- exploracao da placa (uniao das celulas visitadas) --------------
        if a_geom:
            validas, gx0, gy0, glx, gly = celulas_validas_da_arena(a_geom, grade)
            visitadas = set()
            for a_, b_ in zip(px, py):
                ci = int((a_ - gx0) // glx) if glx > 0 else 0
                cj = int((b_ - gy0) // gly) if gly > 0 else 0
                if (ci, cj) in validas:
                    visitadas.add((ci, cj))
            linha["areas_exploradas"] = len(visitadas)
            linha["areas_totais"] = len(validas)
            linha["taxa_exploracao_pct"] = round(
                min(100.0, 100.0 * len(visitadas) / max(1, len(validas))), 2)
        saida.append(linha)
    return saida


def metricas_placa_por_janela(csv_traj: str, cfg: Dict, fps: float) -> List[Dict]:
    """Igual a metricas_placa, com as mesmas janelas de metricas_por_janela."""
    import pandas as pd

    df = pd.read_csv(csv_traj)
    if df.empty:
        return []
    t0 = float(df["tempo_s"].min())
    t1 = float(df["tempo_s"].max())
    duracao = t1 - t0

    linhas = metricas_placa(None, cfg, fps, df=df.copy())
    for r in linhas:
        r["janela"] = "total"

    for nome, ini, fim in janelas_do_config(cfg, t0, t1):
        parcial = metricas_placa(None, cfg, fps, ini, fim, df=df.copy())
        for r in parcial:
            r["janela"] = nome
        linhas.extend(parcial)
    return linhas


def tabela_placa(linhas: List[Dict], destino_csv: Optional[str] = None):
    """Organiza as linhas por placa numa tabela pronta para a analise."""
    import pandas as pd

    t = pd.DataFrame(linhas)
    if t.empty:
        return t
    frente = [c for c in ("video", "arena", "janela", "insetos_declarados",
                          "insetos_detectados_por_quadro", "taxa_deteccao_pct",
                          "candidatos_brutos_por_quadro",
                          "razao_candidatos_declarado",
                          "tempo_analisado_min") if c in t.columns]
    resto = [c for c in t.columns if c not in frente]
    t = t[frente + resto]
    ordem = ["total"] + sorted([j for j in t.get("janela", pd.Series(dtype=str))
                                .unique() if j != "total"],
                               key=lambda v: (len(str(v)), str(v))) \
        if "janela" in t.columns else None
    if ordem:
        t["janela"] = pd.Categorical(t["janela"], categories=ordem, ordered=True)
        t = t.sort_values([c for c in ("video", "arena", "janela")
                           if c in t.columns])
        t["janela"] = t["janela"].astype(str)
    if destino_csv:
        t.to_csv(destino_csv, index=False, encoding="utf-8-sig")
        print(f"[tabela] tabela por placa gravada em {destino_csv}")
    return t


def curva_tempo(csv_traj: Optional[str], cfg: Dict, fps: float,
                passo_min: Optional[float] = None, df=None,
                nome_video: str = "") -> List[Dict]:
    """Evolucao da resposta ao longo da leitura, uma linha por placa e janela.

    Cada janela e recalculada do zero com metricas_placa, entao a curva usa
    exatamente a mesma definicao de ocupacao e de mobilidade da aba POR_PLACA.
    Serve para analise de medidas repetidas e para enxergar a resposta se
    desenvolvendo, que num ensaio com mais de uma dose costuma ser a parte mais
    informativa do vídeo.
    """
    import pandas as pd

    if df is None:
        df = pd.read_csv(csv_traj)
    if df.empty:
        return []
    passo_s = float(passo_min or cfg.get("janela_curva_min") or 5.0) * 60.0
    if passo_s <= 0:
        return []
    t0 = float(df["tempo_s"].min())
    t1 = float(df["tempo_s"].max())
    linhas: List[Dict] = []
    k = 0
    while t0 + k * passo_s < t1:
        ini = t0 + k * passo_s
        fim = min(t1 + 1e-6, ini + passo_s)
        parcial = metricas_placa(None, cfg, fps, ini, fim, df=df.copy())
        for r in parcial:
            r["video"] = nome_video
            r["minuto_inicio"] = round((ini - t0) / 60.0, 2)
            r["minuto_fim"] = round((fim - t0) / 60.0, 2)
            r["minuto_meio"] = round(((ini + fim) / 2 - t0) / 60.0, 2)
        linhas.extend(parcial)
        k += 1
    return linhas


def tabela_curva(linhas: List[Dict], destino_csv: Optional[str] = None):
    """Organiza a curva no tempo, com as colunas de tempo na frente."""
    import pandas as pd

    t = pd.DataFrame(linhas)
    if t.empty:
        return t
    frente = [c for c in ("video", "arena", "minuto_inicio", "minuto_fim",
                          "minuto_meio") if c in t.columns]
    t = t[frente + [c for c in t.columns if c not in frente]]
    t = t.sort_values([c for c in ("video", "arena", "minuto_inicio")
                       if c in t.columns])
    if destino_csv:
        t.to_csv(destino_csv, index=False, encoding="utf-8-sig")
        print(f"[curva] curva no tempo gravada em {destino_csv}")
    return t


def grafico_curva(linhas: List[Dict], destino_png: str, cfg: Dict) -> Optional[str]:
    """Dois paineis: ocupacao da zona e mobilidade, uma linha por placa."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise RuntimeError(
            "O grafico da curva precisa da biblioteca matplotlib, que nao esta "
            "instalada. Rode o INSTALAR_PRIMEIRA_VEZ.bat de novo, ou no prompt: "
            "pip install matplotlib"
        ) from exc
    import pandas as pd

    t = tabela_curva(linhas)
    if t.empty:
        return None
    termo_z = cfg.get("termo_zona") or "disco"
    col_zona = next((c for c in t.columns if c.startswith("pct_insetos_em_")), None)
    fig, eixos = plt.subplots(2, 1, figsize=(9, 7), sharex=True)
    for chave, g in t.groupby([c for c in ("video", "arena") if c in t.columns]):
        rot = " | ".join(str(v) for v in (chave if isinstance(chave, tuple)
                                          else (chave,)))
        if col_zona:
            eixos[0].plot(g["minuto_meio"], g[col_zona], marker="o", label=rot)
        if "taxa_mobilidade_pct" in g:
            eixos[1].plot(g["minuto_meio"], g["taxa_mobilidade_pct"],
                          marker="o", label=rot)
    eixos[0].set_ylabel(f"insetos sobre o {termo_z} (%)")
    eixos[0].set_title("Evolucao da resposta ao longo da leitura")
    eixos[1].set_ylabel("taxa de mobilidade (%)")
    eixos[1].set_xlabel("minuto da leitura")
    for e in eixos:
        e.grid(alpha=0.3)
    eixos[0].legend(fontsize=7, ncol=2)
    fig.tight_layout()
    fig.savefig(destino_png, dpi=150)
    plt.close(fig)
    print(f"[curva] grafico gravado em {destino_png}")
    return destino_png


# ---------------------------------------------------------------------------
# Mapas de calor no padrao de publicacao
# ---------------------------------------------------------------------------

PADRAO_MAPA = dict(
    celula_mm=1.0,          # lado da celula da grade
    suavizacao_mm=2.5,      # desvio do filtro gaussiano
    dpi=600,                # resolucao do PNG
    rampa="Blues",          # matiz unico, claro para escuro
    percentil_escala=99.5,  # topo da escala de cor, comum a todos os paineis
    barra_mm=20.0,          # comprimento da barra de escala
)


def _grade_da_placa(a: Dict, mmpx: float, celula_mm: float):
    """Grade em milimetros centrada no disco, cobrindo a placa inteira."""
    raio_mm = float(a["raio"]) * mmpx
    z = (a.get("zonas") or [{}])[0]
    if z.get("x") is not None:
        cx, cy = float(z["x"]), float(z["y"])
    else:
        cx, cy = float(a["x"]), float(a["y"])
    # a placa pode estar deslocada em relacao ao disco
    desloc = math.hypot(float(a["x"]) - cx, float(a["y"]) - cy) * mmpx
    alcance = raio_mm + desloc + celula_mm
    n = int(2 * alcance / celula_mm) + 1
    eixo = (np.arange(n) - (n - 1) / 2.0) * celula_mm
    return eixo, cx, cy, raio_mm, desloc


def mapa_densidade(df, a: Dict, cfg: Dict, eixo=None):
    """Densidade de ocupacao de uma placa, em % das deteccoes por mm2.

    Coordenadas em milimetros com origem no centro do disco foliar, que e a
    referencia biologica do ensaio e o que permite tirar a media entre placas.
    A normalizacao por deteccao, e nao por tempo, torna o mapa comparavel entre
    placas com numeros diferentes de individuos e entre janelas de duracoes
    diferentes.
    """
    from scipy.ndimage import gaussian_filter

    mmpx = float(cfg.get("mm_por_pixel") or 0) or 1.0
    celula = float(cfg.get("mapa_celula_mm") or PADRAO_MAPA["celula_mm"])
    sigma_mm = float(cfg.get("mapa_suavizacao_mm") or PADRAO_MAPA["suavizacao_mm"])
    if eixo is None:
        eixo, cx, cy, raio_mm, _ = _grade_da_placa(a, mmpx, celula)
    else:
        _, cx, cy, raio_mm, _ = _grade_da_placa(a, mmpx, celula)

    g = df[df["arena"] == a.get("nome")]
    if "status" in g.columns:
        g = so_deteccoes(g)
    if g.empty:
        return np.zeros((len(eixo), len(eixo))), eixo, raio_mm, 0

    x = (g["x_px"].to_numpy(float) - cx) * mmpx
    y = (g["y_px"].to_numpy(float) - cy) * mmpx
    bordas = np.append(eixo - celula / 2.0, eixo[-1] + celula / 2.0)
    H, _, _ = np.histogram2d(y, x, bins=[bordas, bordas])
    n = H.sum()
    if n > 0:
        H = 100.0 * H / n / (celula ** 2)      # % das deteccoes por mm2
    H = gaussian_filter(H, sigma=max(0.5, sigma_mm / celula), mode="constant")
    XX, YY = np.meshgrid(eixo, eixo)
    fora = np.hypot(XX - (float(a["x"]) - cx) * mmpx,
                    YY - (float(a["y"]) - cy) * mmpx) > raio_mm
    H[fora] = np.nan
    return H, eixo, raio_mm, int(n)


def figura_mapas(mapas: List[Dict], destino_base: str, cfg: Dict,
                 titulo: str = "") -> List[str]:
    """Painel com um mapa por placa mais a media das placas.

    Padrao de publicacao: rampa de matiz unico do claro ao escuro, mesma escala
    de cor em todos os paineis da figura, contorno da placa e do disco, barra de
    escala em milimetros, sem moldura nem grade. Sai em PNG de alta resolucao e
    em PDF vetorial, mais a matriz de cada painel em CSV.
    """
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Circle
    except ImportError as exc:
        # Antes isso devolvia lista vazia em silencio, e a rodada terminava sem
        # mapa nenhum sem dizer por que. Falta de biblioteca precisa aparecer.
        raise RuntimeError(
            "O mapa de calor precisa da biblioteca matplotlib, que nao esta "
            "instalada. Rode o INSTALAR_PRIMEIRA_VEZ.bat de novo, ou no prompt: "
            "pip install matplotlib"
        ) from exc

    if not mapas:
        return []
    dpi = int(cfg.get("mapa_dpi") or PADRAO_MAPA["dpi"])
    rampa = cfg.get("mapa_rampa") or PADRAO_MAPA["rampa"]
    pct = float(cfg.get("mapa_percentil_escala") or PADRAO_MAPA["percentil_escala"])
    barra = float(cfg.get("mapa_barra_mm") or PADRAO_MAPA["barra_mm"])

    todos = np.concatenate([m["H"][np.isfinite(m["H"])].ravel() for m in mapas
                            if np.isfinite(m["H"]).any()] or [np.array([0.0])])
    vmax = float(np.percentile(todos, pct)) if todos.size else 1.0
    vmax = vmax if vmax > 0 else 1.0

    # Disposicao dos paineis: por padrao, a mesma da bancada. Com 12 arenas em
    # 3 linhas de 4, uma fila unica de 13 paineis daria uma figura de quase um
    # metro de largura e ninguem acharia a placa que quer olhar.
    grade = [m.get("pos") for m in mapas]
    if all(p is not None for p in grade) and grade:
        n_lin = max(p[0] for p in grade) + 1
        n_col = max(p[1] for p in grade) + 1
    else:
        n_lin, n_col = 1, len(mapas)
        grade = [(0, k) for k in range(len(mapas))]

    fig, eixos_grade = plt.subplots(
        n_lin, n_col, figsize=(2.5 * n_col + 1.4, 2.7 * n_lin + 0.6), dpi=dpi,
        squeeze=False)
    usados = []
    for (lin, col), m in zip(grade, mapas):
        m["_ax"] = eixos_grade[lin][col]
        usados.append(m["_ax"])
    for lin in range(n_lin):
        for col in range(n_col):
            if eixos_grade[lin][col] not in usados:
                eixos_grade[lin][col].axis("off")
    eixos = usados
    im = None
    for m in mapas:
        ax = m["_ax"]
        e = m["eixo"]
        # desenha sem os buracos da mascara e deixa o recorte pelo circulo fazer
        # o contorno: a mascara em celulas de 1 mm serrilha a borda da figura
        im = ax.imshow(np.nan_to_num(m["H"]), origin="lower", cmap=rampa,
                       vmin=0, vmax=vmax, extent=[e[0], e[-1], e[0], e[-1]],
                       interpolation="bilinear")
        # recorta pelo circulo da placa em vez de apagar celula por celula: a
        # mascara em celulas de 1 mm deixa a borda serrilhada na figura final
        contorno = Circle((m.get("dx", 0.0), m.get("dy", 0.0)), m["raio_mm"],
                          transform=ax.transData, fill=False, lw=0.9,
                          ec="#333333")
        im.set_clip_path(contorno)
        ax.add_patch(contorno)
        if m.get("raio_disco_mm"):
            ax.add_patch(Circle((0, 0), m["raio_disco_mm"], fill=False, lw=0.9,
                                ls=(0, (4, 2)), ec="#333333"))
        if len(mapas) > 1:
            ax.set_title(m["nome"], fontsize=9, color="#222222", pad=4)
        ax.set_xticks([])
        ax.set_yticks([])
        for lado in ax.spines.values():
            lado.set_visible(False)
        ax.set_aspect("equal")
    # barra de escala abaixo do primeiro painel, fora do circulo da placa
    e = mapas[0]["eixo"]
    largura = e[-1] - e[0]
    folga = 0.16 * largura
    for ax in eixos:
        ax.set_ylim(e[0] - folga, e[-1])
    x0 = e[0] + 0.04 * largura
    y0 = e[0] - 0.10 * largura
    eixos[0].plot([x0, x0 + barra], [y0, y0], lw=2.4, color="#222222",
                  solid_capstyle="butt", clip_on=False)
    eixos[0].text(x0 + barra / 2.0, y0 + 0.015 * largura, f"{barra:g} mm",
                  ha="center", va="bottom", fontsize=8, color="#222222",
                  clip_on=False)
    cb = fig.colorbar(im, ax=eixos, fraction=0.025, pad=0.02)
    cb.set_label("ocupação (% das detecções por mm²)", fontsize=8)
    cb.ax.tick_params(labelsize=7)
    cb.outline.set_visible(False)
    if titulo:
        fig.suptitle(titulo, fontsize=10, color="#222222")
    png = f"{destino_base}.png"
    fig.savefig(png, dpi=dpi, bbox_inches="tight", facecolor="white")
    pdf = f"{destino_base}.pdf"
    fig.savefig(pdf, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    for m in mapas:
        m.pop("_ax", None)
        nome = "".join(c if c.isalnum() or c in "-_" else "_" for c in m["nome"])
        np.savetxt(f"{destino_base}_{nome}.csv", np.nan_to_num(m["H"]),
                   delimiter=",", fmt="%.6g")
    print(f"[mapa] {png}")
    return [png, pdf]


def conferir_bibliotecas() -> Dict[str, bool]:
    """Quais bibliotecas opcionais estao presentes.

    Usada pelo aplicativo no arranque: mapa de calor e curva dependem do
    matplotlib, e sem esse aviso a rodada terminava sem mapa nenhum e sem
    explicacao.
    """
    saida = {}
    for nome in ("cv2", "numpy", "scipy", "pandas", "openpyxl", "yaml",
                 "matplotlib"):
        try:
            __import__(nome)
            saida[nome] = True
        except ImportError:
            saida[nome] = False
    return saida


def mapas_de_calor(csv_traj: str, cfg: Dict, fps: float, pasta: str,
                   nome_video: str = "", por_janela: bool = True) -> List[str]:
    """Mapas de calor por placa e a media das placas, por janela de tempo.

    Um arquivo por janela, cada um com os paineis das placas mais o painel
    "media das placas", que e a media aritmetica das densidades ja alinhadas
    pelo centro do disco.
    """
    import pandas as pd

    df = so_deteccoes(pd.read_csv(csv_traj))
    if df is None or df.empty:
        return []
    os.makedirs(pasta, exist_ok=True)
    mmpx = float(cfg.get("mm_por_pixel") or 0) or 1.0
    celula = float(cfg.get("mapa_celula_mm") or PADRAO_MAPA["celula_mm"])
    arenas = [a for a in (cfg.get("arenas") or [])]
    if not arenas:
        return []

    # grade comum a todas as placas, para poder tirar a media. A folga de 8%
    # evita que a placa mais deslocada em relacao ao proprio disco saia com o
    # circulo cortado em quadrado na borda da figura.
    alcance = 1.08 * max(_grade_da_placa(a, mmpx, celula)[0][-1] for a in arenas)
    n = int(2 * alcance / celula) + 1
    eixo = (np.arange(n) - (n - 1) / 2.0) * celula

    t0, t1 = float(df["tempo_s"].min()), float(df["tempo_s"].max())
    faixas = [("leitura inteira", t0, t1 + 1e-6)]
    if por_janela:
        faixas += janelas_do_config(cfg, t0, t1)

    saidas = []
    for rotulo, ini, fim in faixas:
        d = df[(df["tempo_s"] >= ini) & (df["tempo_s"] < fim)]
        if d.empty:
            continue
        mapas, pilha = [], []
        posicoes = _posicoes_na_bancada(arenas)
        for k, a in enumerate(arenas):
            H, _, raio_mm, n_det = mapa_densidade(d, a, cfg, eixo=eixo)
            z = (a.get("zonas") or [{}])[0]
            zx, zy = z.get("x"), z.get("y")
            dx = ((float(a["x"]) - float(zx)) * mmpx) if zx is not None else 0.0
            dy = ((float(a["y"]) - float(zy)) * mmpx) if zy is not None else 0.0
            mapas.append({"nome": a.get("nome", "arena"), "H": H, "eixo": eixo,
                          "raio_mm": raio_mm, "dx": dx, "dy": dy,
                          "raio_disco_mm": (float(z["raio"]) * mmpx
                                            if z.get("raio") else None),
                          "n": n_det, "pos": posicoes[k]})
            pilha.append(H)
        rot = "".join(c if c.isalnum() or c in "-_" else "_" for c in rotulo)
        base = os.path.join(pasta, f"mapa_{nome_video or 'video'}_{rot}")
        titulo = f"{nome_video} | {rotulo}" if nome_video else rotulo
        saidas += figura_mapas(mapas, base, cfg, titulo=titulo)

        # A media das placas sai em arquivo proprio, e nao como mais um painel.
        # Com 12 arenas ela ficaria do tamanho de uma unha no meio da grade, e e
        # justamente ela que costuma ir para a figura do artigo.
        if pilha:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                media = np.nanmean(np.dstack(pilha), axis=2)
            raio_medio = float(np.mean([m["raio_mm"] for m in mapas]))
            raios_disco = [m["raio_disco_mm"] for m in mapas if m["raio_disco_mm"]]
            mapa_medio = {"nome": f"média de {len(mapas)} arenas", "H": media,
                          "eixo": eixo, "raio_mm": raio_medio,
                          "dx": 0.0, "dy": 0.0,
                          "raio_disco_mm": (float(np.mean(raios_disco))
                                            if raios_disco else None),
                          "n": sum(m["n"] for m in mapas), "pos": (0, 0)}
            saidas += figura_mapas([mapa_medio], base + "_media", cfg,
                                   titulo=f"{titulo} | média das arenas")
    return saidas


def _posicoes_na_bancada(arenas: List[Dict]) -> List[Tuple[int, int]]:
    """(linha, coluna) de cada arena, na mesma disposicao da bancada.

    Assim a figura sai com a cara do experimento: a placa de cima a esquerda
    aparece em cima a esquerda. Com doze arenas em tres linhas de quatro, isso e
    a diferenca entre uma figura legivel e uma fila de treze paineis com quase um
    metro de largura.
    """
    if not arenas:
        return []
    centros = []
    for a in arenas:
        try:
            centros.append(centro_da_forma(a))
        except (KeyError, TypeError, ValueError):
            centros.append((0.0, 0.0))
    alturas = [c[1] for c in centros]
    raios = [float(a.get("raio") or 0) for a in arenas]
    tolerancia = (float(np.median([r for r in raios if r]) if any(raios) else 0)
                  or (max(alturas) - min(alturas)) / max(1, len(arenas))) * 1.2
    ordem = sorted(range(len(arenas)), key=lambda i: centros[i][1])
    linhas, atual = [], [ordem[0]]
    for i in ordem[1:]:
        if centros[i][1] - centros[atual[-1]][1] > tolerancia:
            linhas.append(atual)
            atual = [i]
        else:
            atual.append(i)
    linhas.append(atual)
    posicoes = [(0, 0)] * len(arenas)
    for li, linha in enumerate(linhas):
        for ci, i in enumerate(sorted(linha, key=lambda k: centros[k][0])):
            posicoes[i] = (li, ci)
    return posicoes


def parecer_aceitacao(pla, tab, cfg: Dict):
    """Veredito da rodada, calculado sobre as proprias tabelas de saida.

    Existe porque o veredito nao pode depender de alguem lembrar de rodar um
    script separado depois. Cada linha e um criterio com origem declarada; o
    conjunto responde a pergunta que interessa antes de olhar qualquer p:
    esta leitura pode ser comparada com outra?
    """
    import pandas as pd

    def med(df, col):
        if df is None or not len(df) or col not in df.columns:
            return float("nan")
        v = pd.to_numeric(df[col], errors="coerce").dropna()
        return float(v.mean()) if len(v) else float("nan")

    p = pla[pla.get("janela", "total") == "total"] if (
        pla is not None and len(pla) and "janela" in pla.columns) else pla
    t = tab[tab.get("janela", "total") == "total"] if (
        tab is not None and len(tab) and "janela" in tab.columns) else tab

    trilhas = med(t, "n_insetos") / max(med(p, "insetos_declarados"), 1e-9)
    pareamento = float("nan")
    if p is not None and len(p) and {"passos_pareados", "amostras_analisadas",
                                     "insetos_declarados"} <= set(p.columns):
        den = (pd.to_numeric(p["amostras_analisadas"], errors="coerce")
               * pd.to_numeric(p["insetos_declarados"], errors="coerce"))
        pareamento = float(100.0 * (pd.to_numeric(p["passos_pareados"],
                                                  errors="coerce") / den).mean())

    # Saturacao do teto: nao basta a amplitude ser pequena entre placas: placas
    # parecidas podem dar velocidades maximas parecidas de forma legitima. O que
    # denuncia o teto e a amplitude quase nula JUNTO com um maximo muito acima
    # da velocidade media. Num ensaio real deu 0,04% de amplitude e 65x a media.
    vmax_amp = vmax_razao = float("nan")
    col_vmax = next((c for c in (p.columns if p is not None else [])
                     if c.startswith("velocidade_maxima_")), None)
    col_vmed = next((c for c in (p.columns if p is not None else [])
                     if c.startswith("velocidade_media_")
                     and "movimento" not in c), None)
    if col_vmax and p is not None and len(p) > 1:
        v = pd.to_numeric(p[col_vmax], errors="coerce").dropna()
        if len(v) > 1 and v.mean():
            vmax_amp = float(100.0 * (v.max() - v.min()) / v.mean())
            if col_vmed:
                vm = pd.to_numeric(p[col_vmed], errors="coerce").dropna()
                if len(vm) and vm.mean():
                    vmax_razao = float(v.mean() / vm.mean())
    def _cfg_float(chave):
        try:
            return float(cfg.get(chave, CONFIG_PADRAO[chave]))
        except (TypeError, ValueError):
            return float(CONFIG_PADRAO[chave])
    c_vra = _cfg_float("parecer_velocidade_razao_max")
    c_vam = _cfg_float("parecer_velocidade_amplitude_pct")
    m_vel = (c_vra != CONFIG_PADRAO["parecer_velocidade_razao_max"]
             or c_vam != CONFIG_PADRAO["parecer_velocidade_amplitude_pct"])
    satura = (vmax_amp == vmax_amp and vmax_razao == vmax_razao
              and vmax_amp < c_vam and vmax_razao > c_vra)

    def corte(chave):
        padrao = CONFIG_PADRAO[chave]
        try:
            v = float(cfg.get(chave, padrao))
        except (TypeError, ValueError):
            v = float(padrao)
        return v, v != float(padrao)

    def txt_corte(v):
        return ("%g" % v).replace(".", ",")

    def origem_de(texto, mudou):
        extra = str(cfg.get("parecer_origem") or "").strip()
        return "%s; %s" % (extra, texto) if (mudou and extra) else texto

    c_tri, m_tri = corte("parecer_trilhas_max")
    c_can, m_can = corte("parecer_candidatos_max")
    c_tet, m_tet = corte("parecer_teto_max_pct")
    c_vis, m_vis = corte("parecer_visibilidade_min_pct")
    c_par, m_par = corte("parecer_pareamento_min_pct")
    c_det, m_det = corte("parecer_deteccao_min_pct")

    itens = [
        ("trilhas por inseto declarado", trilhas, "<= " + txt_corte(c_tri), trilhas <= c_tri,
         origem_de("padrao MOTChallenge (MT >= 80%, ML < 20%)", m_tri)),
        ("candidatos por inseto declarado", med(p, "razao_candidatos_declarado"),
         "<= " + txt_corte(c_can), med(p, "razao_candidatos_declarado") <= c_can,
         origem_de("acima disso a identidade troca a cada quadro", m_can)),
        ("passos no teto de dist_max (%)", 100 * med(p, "prop_passos_no_teto"),
         "<= %s%%" % txt_corte(c_tet), 100 * med(p, "prop_passos_no_teto") <= c_tet,
         origem_de("salto no limite = trilha pulando de inseto", m_tet)),
        ("velocidade maxima / media (com amplitude < %s%% entre placas)" % txt_corte(c_vam),
         vmax_razao if satura else vmax_razao, "<= %sx" % txt_corte(c_vra), not satura,
         origem_de("amplitude quase nula entre placas com maximo muito acima da media "
                   "significa que o valor e o teto do dist_max, nao o animal", m_vel)),
        ("taxa de visibilidade por trilha (%)", med(t, "taxa_visibilidade_pct"),
         ">= %s%%" % txt_corte(c_vis), med(t, "taxa_visibilidade_pct") >= c_vis,
         origem_de("convencao", m_vis)),
        ("taxa de pareamento (%)", pareamento, ">= %s%%" % txt_corte(c_par), pareamento >= c_par,
         origem_de("deslocamento nao pareado nao entra na distancia", m_par)),
        ("taxa de deteccao (%)", med(p, "taxa_deteccao_pct"), ">= %s%%" % txt_corte(c_det),
         med(p, "taxa_deteccao_pct") >= c_det,
         origem_de("so vale com limitar_ao_n desligado; com ele ligado veja a linha de candidatos",
                   m_det)),
    ]

    linhas, reprovou = [], []
    print("\n" + "=" * 78)
    print("ACEITACAO DA RODADA")
    print("=" * 78)
    for nome, valor, criterio, ok, origem in itens:
        if valor != valor:                       # NaN: criterio nao aplicavel
            veredito = "-"
        else:
            veredito = "OK" if ok else "REPROVA"
            if not ok:
                reprovou.append(nome)
        txt = "-" if valor != valor else f"{valor:.2f}"
        print(f"  {nome:<48}{txt:>9}  {criterio:<8}{veredito}")
        linhas.append({"item": nome, "valor": None if valor != valor else round(valor, 3),
                       "criterio": criterio, "veredito": veredito, "origem": origem})
    print("-" * 78)
    if reprovou:
        print(f"  REPROVADO em {len(reprovou)} item(ns). Esta leitura ainda nao esta")
        print("  comparavel com outra. Rode a sonda_deteccao.py num trecho de calibracao")
        print("  antes de mexer no limiar: a contagem de trilhas sobe tanto na")
        print("  sub-deteccao quanto na super-deteccao, e elas pedem correcoes opostas.")
    else:
        print("  APROVADO em todos os criterios aplicaveis.")
    print("=" * 78 + "\n")
    return pd.DataFrame(linhas)


def exportar_consolidado(resumo_total: List[Dict], destino: str, cfg: Dict,
                         placas: Optional[List[Dict]] = None,
                         curva: Optional[List[Dict]] = None,
                         configs_da_rodada: Optional[Dict[str, Dict]] = None) -> str:
    """Planilha final com todos os videos da rodada.

    Abas, nesta ordem:
      COMPARABILIDADE  se os videos da rodada usam o mesmo criterio de medida,
                       ou seja, se podem ser comparados entre si.
      POR_PLACA        uma linha por placa, calculada sobre as deteccoes.
                       E a aba para levar para a analise estatistica.
      ToxTrac          as metricas por individuo com os rotulos e a ordem do
                       ToxTrac, para comparar com a literatura.
      tabela_simples   uma linha por placa, media dos individuos rastreados.
      por_individuo    uma linha por trilha.
    """
    import pandas as pd
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    ind = pd.DataFrame(resumo_total)
    if ind.empty:
        raise RuntimeError("Nada para consolidar.")
    tab = tabela_simples(resumo_total)
    pla = tabela_placa(placas or [])
    try:
        tox = tabela_toxtrac(resumo_total, cfg)
    except Exception:
        tox = pd.DataFrame()
    comp = pd.DataFrame(configs_da_rodada and
                        conferir_comparabilidade(configs_da_rodada) or [])
    try:
        aceit = parecer_aceitacao(pla, tab, cfg)
    except Exception as e:                       # o parecer nunca derruba a rodada
        print(f"[aviso] nao consegui montar o parecer de aceitacao: {e}")
        aceit = pd.DataFrame()
    with pd.ExcelWriter(destino, engine="openpyxl") as wr:
        if not aceit.empty:
            aceit.to_excel(wr, sheet_name="ACEITACAO", index=False)
        if not comp.empty:
            comp.to_excel(wr, sheet_name="COMPARABILIDADE", index=False)
        if not tox.empty:
            tox.to_excel(wr, sheet_name="ToxTrac", index=False)
        if not pla.empty:
            pla.to_excel(wr, sheet_name="POR_PLACA", index=False, startrow=3)
            wp = wr.sheets["POR_PLACA"]
            wp["A1"] = ("Resultado por placa (unidade experimental) - "
                        "calculado sobre as deteccoes, sem depender de identidade")
            wp["A1"].font = Font(bold=True, size=12)
            wp["A2"] = ("Tempo na zona vem da contagem de insetos dentro e fora a "
                        "cada quadro. Deslocamento vem do pareamento entre quadros "
                        "consecutivos. Normalizado pelo numero de insetos declarado "
                        "na placa.")
            wp["A2"].font = Font(italic=True, size=9)
            verde2 = PatternFill("solid", fgColor="C6E0B4")
            b2 = Side(style="thin")
            borda2 = Border(top=b2, bottom=b2, left=b2, right=b2)
            for j in range(1, len(pla.columns) + 1):
                c = wp.cell(row=4, column=j)
                c.fill, c.font = verde2, Font(bold=True)
                c.alignment = Alignment(horizontal="center", vertical="center",
                                        wrap_text=True)
                c.border = borda2
                wp.column_dimensions[get_column_letter(j)].width = 17
            for i in range(5, 5 + len(pla)):
                for j in range(1, len(pla.columns) + 1):
                    c = wp.cell(row=i, column=j)
                    c.border = borda2
                    c.alignment = Alignment(horizontal="center")
            wp.freeze_panes = "D5"
        cur = tabela_curva(curva or [])
        if not cur.empty:
            cur.to_excel(wr, sheet_name="CURVA_TEMPO", index=False, startrow=2)
            wc = wr.sheets["CURVA_TEMPO"]
            wc["A1"] = "Evolucao da resposta ao longo da leitura, por placa"
            wc["A1"].font = Font(bold=True, size=12)
            wc["A2"] = ("Mesma definicao da aba POR_PLACA, recalculada em cada "
                        "janela de tempo. Pronta para analise de medidas repetidas.")
            wc["A2"].font = Font(italic=True, size=9)
            for j in range(1, len(cur.columns) + 1):
                c = wc.cell(row=3, column=j)
                c.fill = PatternFill("solid", fgColor="C6E0B4")
                c.font = Font(bold=True)
                c.alignment = Alignment(horizontal="center", wrap_text=True)
                wc.column_dimensions[get_column_letter(j)].width = 16
            wc.freeze_panes = "D4"
        tab.to_excel(wr, sheet_name="tabela_simples", index=False, startrow=2)
        ind.to_excel(wr, sheet_name="por_individuo", index=False)
        ws = wr.sheets["tabela_simples"]
        unid = "mm" if cfg.get("mm_por_pixel") else "px"
        ws["A1"] = "Tabela por arena (unidade experimental) - media dos individuos"
        ws["A1"].font = Font(bold=True, size=12)
        ws["A2"] = f"Unidade de distancia: {unid}"
        verde = PatternFill("solid", fgColor="C6E0B4")
        cinza = PatternFill("solid", fgColor="D9D9D9")
        b = Side(style="thin")
        borda = Border(top=b, bottom=b, left=b, right=b)
        ncol = len(tab.columns)
        for j in range(1, ncol + 1):
            c = ws.cell(row=3, column=j)
            c.fill, c.font = verde, Font(bold=True)
            c.alignment = Alignment(horizontal="center", vertical="center",
                                    wrap_text=True)
            c.border = borda
        for i in range(4, 4 + len(tab)):
            for j in range(1, ncol + 1):
                c = ws.cell(row=i, column=j)
                c.border = borda
                c.alignment = Alignment(horizontal="center")
                if i % 2 == 1:
                    c.fill = cinza
        for j in range(1, ncol + 1):
            ws.column_dimensions[get_column_letter(j)].width = 17
        ws.freeze_panes = "C4"
    print(f"[consolidado] planilha gravada em {destino}")
    return destino


# ---------------------------------------------------------------------------
# Medida do ruido de centroide (calibracao dos criterios de movimento)
# ---------------------------------------------------------------------------

def _vale_entre_modos(valores: np.ndarray, bins: int = 40) -> Optional[float]:
    """Vale entre os dois modos da distribuicao, em escala logaritmica.

    O deslocamento entre amostras nao tem uma distribuicao unica: tem duas.
    Um modo baixo, que e o tremor do centroide de um inseto parado, e um modo
    alto, que e caminhada de verdade. Medido em video real: o modo do tremor fica
    perto de 0,12 px e o da caminhada perto de 10 px, com um vale claro entre
    eles.

    Escolher o corte por percentil e errado e o erro e grave: neste mesmo video o
    percentil 95 foi 14,2 px, que e caminhada franca. Usar isso como corte
    apagaria quase todo o deslocamento real. O corte certo e o fundo do vale, que
    aqui deu 1,3 px e nao depende do intervalo de amostragem.
    """
    v = np.asarray(valores, dtype=float)
    v = v[v > 0]
    if len(v) < 100:
        return None
    L = np.log10(v)
    h, b = np.histogram(L, bins=bins)
    centros = (b[:-1] + b[1:]) / 2.0
    suave = np.convolve(h, np.ones(3) / 3.0, mode="same")
    ordem = np.argsort(suave)[::-1]
    i1 = int(ordem[0])
    i2 = None
    for i in ordem[1:]:
        if abs(centros[i] - centros[i1]) > 0.5:   # meia decada de separacao
            i2 = int(i)
            break
    if i2 is None:
        return None
    a, c = sorted((i1, i2))
    j = a + int(np.argmin(suave[a:c + 1]))
    return float(10 ** centros[j])


def medir_ruido(caminho: str, cfg: Dict, n_amostras: int = 200,
                log=None) -> Dict:
    """Mede a distribuicao dos deslocamentos entre amostras consecutivas.

    Todo centroide treme alguns decimos de pixel mesmo com o inseto parado, por
    causa de ruido do sensor, compressao do video e mudanca de iluminacao. Esse
    tremor vira "distancia percorrida" se nao for filtrado. A funcao roda um
    trecho curto do video com os parametros de deteccao atuais e devolve os
    percentis do deslocamento, que sao a base para escolher o deslocamento
    minimo real.

    A leitura correta: a maioria esmagadora dos passos de um inseto parado esta
    abaixo do percentil 95. Usar esse percentil como corte descarta o tremor e
    preserva o deslocamento verdadeiro, que e bem maior.
    """
    import tempfile
    import pandas as pd

    fala = log or (lambda m: print(m, flush=True))
    info = ler_info(caminho)
    passo = resolver_passo(cfg, info.fps)
    blocos = planejar_blocos(
        caminho, cfg,
        seg_por_hora=float(cfg.get("amostra_seg_por_hora") or 120),
        seg_por_bloco=float(cfg.get("amostra_seg_por_bloco") or 10))
    fala(f"[ruido] {len(blocos)} blocos espalhados pelo video")

    # A cena permanente e da FILMAGEM INTEIRA, calculada uma vez so. Se cada bloco
    # calculasse a sua, seriam 120 buscas no arquivo vezes o numero de blocos, e o
    # resultado seria pior: a mediana de um bloco de 10 segundos absorve o proprio
    # inseto, que nesse ensaio quase nao anda nesse intervalo, e ele sairia
    # marcado como objeto permanente.
    estatico_comum = None
    if cfg.get("usar_fundo_estatico", True):
        cfg_todo = dict(cfg)
        cfg_todo.pop("quadro_inicial", None)
        cfg_todo.pop("quadro_final", None)
        fala("[ruido] estimando a cena permanente sobre a filmagem inteira "
             "(uma vez, nao por bloco)")
        estatico_comum = fundo_estatico(
            caminho, cfg_todo, int(cfg.get("estatico_n_amostras") or 120),
            verbose=False)
    estatico_ini_comum = (cena_inicial(caminho, cfg, info, log=lambda m: None)
                          if estatico_comum is not None else None)

    quadros_dos_pedacos = []
    with tempfile.TemporaryDirectory() as pasta:
        for k, (a, b) in enumerate(blocos, start=1):
            fala(f"[ruido] bloco {k}/{len(blocos)} "
                 f"(minuto {a/(info.fps or 30)/60:.1f})")
            cfg_bloco = dict(cfg)
            cfg_bloco["quadro_inicial"], cfg_bloco["quadro_final"] = int(a), int(b)
            destino = os.path.join(pasta, f"ruido_{k}.csv")
            try:
                rastrear(caminho, cfg_bloco, destino, processos=1,
                         log=lambda m: None, estatico=estatico_comum,
                         estatico_ini=(estatico_ini_comum
                                       if estatico_ini_comum is not None else False))
                d = pd.read_csv(destino)
            except Exception as exc:
                fala(f"[ruido]   bloco {k} falhou: {exc}")
                continue
            if not d.empty:
                d["bloco"] = k
                quadros_dos_pedacos.append(d)
    if not quadros_dos_pedacos:
        raise RuntimeError("Nenhuma deteccao nos trechos medidos.")
    df = pd.concat(quadros_dos_pedacos, ignore_index=True)
    if "status" in df.columns:
        df = so_deteccoes(df)

    passos = []
    for _, g in df.groupby(["bloco", "arena", "id"]):
        g = g.sort_values("quadro")
        if len(g) < 2:
            continue
        # so passos entre amostras realmente consecutivas
        dq = np.diff(g["quadro"].to_numpy(int))
        dx = np.diff(g["x_px"].to_numpy(float))
        dy = np.diff(g["y_px"].to_numpy(float))
        p = np.hypot(dx, dy)
        passos.append(p[dq == passo] if passo else p)
    if not passos:
        raise RuntimeError("Trilhas curtas demais para medir o ruido.")
    passos = np.concatenate(passos)
    passos = passos[np.isfinite(passos)]

    dt = passo / (info.fps or 30)
    mmpx = float(cfg.get("mm_por_pixel") or 0)
    pct = {q: float(np.percentile(passos, q)) for q in (50, 75, 90, 95, 99)}
    vale = _vale_entre_modos(passos)
    if vale:
        sugerido = max(0.5, round(vale * 2) / 2)
        criterio = "vale entre o tremor e a caminhada"
    else:
        # sem dois modos separados, quase tudo e tremor: o alvo nao andou no
        # trecho medido. Um percentil alto ai e seguro, porque nao ha caminhada
        # para apagar.
        sugerido = max(0.5, round(pct[95] * 2) / 2)
        criterio = ("percentil 95, porque nao apareceram dois modos: "
                    "provavelmente o alvo quase nao andou no trecho medido")
    resultado = {
        "n_passos": int(len(passos)),
        "intervalo_s": dt,
        "mm_por_pixel": mmpx or None,
        "percentis_px": pct,
        "media_px": float(passos.mean()),
        "vale_px": round(vale, 2) if vale else None,
        "criterio": criterio,
        "prop_abaixo_do_corte": round(float((passos < sugerido).mean()), 3),
        "desloc_min_sugerido_px": sugerido,
        "vel_corte_sugerida": (sugerido * mmpx / dt) if mmpx else (sugerido / dt),
        "unidade": "mm/s" if mmpx else "px/s",
    }
    fala(f"[ruido] {len(passos)} passos: mediana {pct[50]:.2f} px, "
         f"p95 {pct[95]:.2f} px | corte sugerido {sugerido} px ({criterio})")
    return resultado


def texto_ruido(r: Dict) -> str:
    u = r["unidade"]
    mmpx = r.get("mm_por_pixel")
    linhas = [
        f'Passos medidos: {r["n_passos"]}',
        f'Intervalo entre amostras: {r["intervalo_s"]:.2f} s',
        (f'Escala: 1 px = {mmpx:.4f} mm' if mmpx else 'Sem calibracao: tudo em pixels'),
        "",
        "Distribuicao do deslocamento entre amostras:",
    ]
    for q, v in r["percentis_px"].items():
        mm = f'  ({v*mmpx:.3f} mm)' if mmpx else ""
        linhas.append(f'   percentil {q:>2}: {v:6.2f} px{mm}')
    vale = r.get("vale_px")
    linhas += [
        "",
        (f'Vale entre o tremor e a caminhada: {vale:.2f} px' if vale else
         'Nao apareceram dois modos separados na distribuicao'),
        f'Sugestao de deslocamento minimo: {r["desloc_min_sugerido_px"]:.1f} px',
        f'   criterio: {r.get("criterio", "")}',
        f'   abaixo do corte fica {100*r.get("prop_abaixo_do_corte", 0):.0f}% dos passos',
        f'Sugestao de velocidade de corte: '
        f'{r["vel_corte_sugerida"]:.3f} {u}',
        "",
        "Por que nao o percentil 95: a distribuicao tem dois modos, o tremor do",
        "centroide de um inseto parado e a caminhada de verdade. Um percentil alto",
        "cai dentro da caminhada e apagaria o deslocamento real. O corte certo e o",
        "fundo do vale entre os dois modos.",
        "",
        "Abaixo do deslocamento minimo o passo e tratado como tremor e nao entra",
        "na distancia percorrida. A velocidade de corte separa parado de andando",
        "e nao deve ficar abaixo do equivalente ao deslocamento minimo, senao nao",
        "existe nenhuma velocidade possivel entre zero e ela.",
    ]
    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# Resultados por janela de tempo (por hora e acumulado)
# ---------------------------------------------------------------------------

def _texto_para_janelas(texto: str) -> List[Tuple[float, float]]:
    """Le "0-15, 15-30, 30-60" ou "0:00-15:00" e devolve pares em minutos."""
    saida = []
    for parte in str(texto).replace(";", ",").split(","):
        parte = parte.strip()
        if not parte:
            continue
        if "-" not in parte:
            continue
        a, b = parte.split("-", 1)

        def _min(t):
            t = t.strip().replace(",", ".")
            # numero puro e minuto; com dois pontos e mm:ss ou h:mm:ss
            return (texto_para_segundos(t) / 60.0) if ":" in t else float(t)

        try:
            ia, ib = _min(a), _min(b)
        except Exception:
            continue
        if ib > ia:
            saida.append((ia, ib))
    return saida


def janelas_do_config(cfg: Dict, t0: float, t1: float) -> List[Tuple[str, float, float]]:
    """Lista de (nome, inicio_s, fim_s) para quebrar a analise no tempo.

    Tres modos, nesta ordem de prioridade:

    1. "janelas_personalizadas": faixas escritas por voce, em minutos, no
       formato "0-15, 15-30, 30-60". Serve para acompanhar um periodo critico
       com mais detalhe e o resto com menos, o que uma janela de tamanho fixo
       nao permite.
    2. "janela_min": janelas iguais desse tamanho, mais os acumulados.
    3. nada: so a leitura inteira.

    O tempo e sempre contado a partir do inicio do trecho analisado, nao do
    inicio do arquivo.
    """
    duracao = max(0.0, t1 - t0)
    personalizadas = cfg.get("janelas_personalizadas")
    if personalizadas:
        faixas = (_texto_para_janelas(personalizadas)
                  if isinstance(personalizadas, str) else
                  [(float(a), float(b)) for a, b in personalizadas])
        saida = []
        for a, b in faixas:
            ini, fim = t0 + a * 60.0, min(t1 + 1e-6, t0 + b * 60.0)
            if fim > ini:
                saida.append((f"{a:g}-{b:g} min", ini, fim))
        if saida:
            return saida

    janela_s = float(cfg.get("janela_min") or 0) * 60.0
    minimo_s = float(cfg.get("janelar_acima_de_min") or 0) * 60.0
    if janela_s <= 0 or duracao < max(janela_s, minimo_s):
        return []
    n = int(duracao // janela_s)
    if duracao - n * janela_s >= 0.5 * janela_s:
        n += 1
    if n <= 1:
        return []
    hora = abs(janela_s - 3600.0) < 1
    saida = []
    for k in range(n):
        ini = t0 + k * janela_s
        fim = min(t1 + 1e-6, ini + janela_s)
        saida.append((f"hora {k+1}" if hora else f"janela {k+1}", ini, fim))
    return saida


def metricas_por_janela(csv_traj: str, cfg: Dict, fps: float
                        ) -> Tuple[List[Dict], List[Dict]]:
    """Metricas do trecho inteiro mais, em video longo, por janela e acumulado.

    Devolve o mesmo formato de calcular_metricas, com uma coluna "janela":
      "total"            o trecho analisado inteiro
      "hora 1", "hora 2" cada janela isolada
      "ate 1h", "ate 2h" do inicio ate o fim daquela janela (acumulado)
    A janela padrao e de 60 minutos e so entra em acao quando o trecho tem ao
    menos esse tempo. Serve para ver a evolucao da resposta ao longo da
    exposicao, sem reprocessar o video.
    """
    import pandas as pd

    df = pd.read_csv(csv_traj)
    if df.empty:
        sys.exit("trajetorias.csv vazio.")
    t0 = float(df["tempo_s"].min())
    t1 = float(df["tempo_s"].max())
    duracao = t1 - t0

    resumo, series = calcular_metricas(None, cfg, fps, df=df.copy())
    for r in resumo:
        r["janela"] = "total"

    faixas = janelas_do_config(cfg, t0, t1)
    if not faixas:
        return resumo, series
    janela_s = float(cfg.get("janela_min") or 0) * 60.0
    rotulo_unidade = "h" if abs(janela_s - 3600.0) < 1 else "janela"
    acumular = not cfg.get("janelas_personalizadas")
    n_janelas = len(faixas)
    for k, (nome, ini, fim) in enumerate(faixas):
        parcial, _ = calcular_metricas(None, cfg, fps, ini, fim, df=df.copy())
        for r in parcial:
            r["janela"] = nome
        resumo.extend(parcial)
        if acumular and k < n_janelas - 1:   # o ultimo acumulado e igual ao total
            acum, _ = calcular_metricas(None, cfg, fps, t0, fim, df=df.copy())
            nome_ac = (f"ate {k+1}h" if rotulo_unidade == "h"
                       else f"ate a janela {k+1}")
            for r in acum:
                r["janela"] = nome_ac
            resumo.extend(acum)
    print(f"[janelas] {n_janelas} janela(s) de {janela_s/60:.0f} min mais os "
          f"acumulados")
    return resumo, series


# ---------------------------------------------------------------------------
# Resumo em formato de painel (leitura rapida, no estilo do ToxTrac)
# ---------------------------------------------------------------------------

def _mmss(seg) -> str:
    try:
        seg = float(seg)
    except (TypeError, ValueError):
        return "-"
    if seg != seg:
        return "-"
    m, s = divmod(max(0.0, seg), 60)
    return f"{int(m)}:{s:04.1f}"


def _pct(v) -> str:
    try:
        return f"{float(v):.2f}%"
    except (TypeError, ValueError):
        return "-"


def _num(v, casas=2) -> str:
    try:
        v = float(v)
        if v != v:
            return "-"
        return f"{v:.{casas}f}".replace(".", ",")
    except (TypeError, ValueError):
        return "-" if v is None else str(v)


def _leitura_s(L: Dict) -> float:
    """Duracao real da leitura, em segundos.

    E o tempo visivel somado ao tempo sem deteccao: juntos cobrem todas as
    amostras da janela analisada, independentemente de o inseto ter sido
    detectado ou nao.
    """
    try:
        v = float(L.get("tempo_visivel_s") or 0.0)
        i = float(L.get("tempo_invisivel_s") or 0.0)
        t = v + i
        if t <= 0:
            t = float(L.get("tempo_analisado_s") or 0.0)
        return t
    except (TypeError, ValueError):
        return 0.0


def painel_placa(linha: Dict, unid: str = "mm") -> List[Tuple[str, str]]:
    """Painel da placa como unidade experimental.

    Nao ha nenhuma media de individuos aqui: a ocupacao vem da contagem de
    insetos detectados a cada quadro e o deslocamento vem do pareamento entre
    quadros consecutivos.
    """
    L = linha
    itens: List[Tuple[str, str]] = [
        ("IDENTIFICACAO DA LEITURA", ""),
        ("", ""),
        ("Janela analisada", str(L.get("janela") or "total")),
        ("Tempo de leitura (min)", _num(L.get("tempo_analisado_min"), 1)),
        ("Trechos lidos", _num(L.get("trechos_lidos"), 0)),
        ("Amostras analisadas", _num(L.get("amostras_analisadas"), 0)),
        ("", ""),
        ("QUALIDADE DA DETECCAO", ""),
        ("", ""),
        ("Insetos declarados na placa", _num(L.get("insetos_declarados"), 0)),
        ("Insetos detectados por quadro",
         _num(L.get("insetos_detectados_por_quadro"), 2)),
        ("Taxa de deteccao (%)", _pct(L.get("taxa_deteccao_pct"))),
        ("Deteccoes totais", _num(L.get("deteccoes_totais"), 0)),
        ("", ""),
        ("DESLOCAMENTO (media por inseto)", ""),
        ("", ""),
        (f"Distancia por inseto ({unid})",
         _num(L.get(f"distancia_por_inseto_{unid}"), 1)),
        (f"Distancia por inseto ({unid}/min observado)",
         _num(L.get(f"distancia_por_inseto_{unid}_por_min"), 2)),
        (f"Velocidade media ({unid}/s)", _num(L.get(f"velocidade_media_{unid}_s"), 4)),
        (f"Velocidade media em movimento ({unid}/s)",
         _num(L.get(f"velocidade_media_em_movimento_{unid}_s"), 3)),
        (f"Velocidade maxima ({unid}/s)", _num(L.get(f"velocidade_maxima_{unid}_s"), 3)),
        ("Taxa de mobilidade (%)", _pct(L.get("taxa_mobilidade_pct"))),
        ("Proporcao do tempo parado (%)",
         _pct(100.0 * float(L.get("prop_tempo_parado") or 0))),
        ("Passos pareados", _num(L.get("passos_pareados"), 0)),
        ("", ""),
        ("POSICAO NA PLACA", ""),
        ("", ""),
        (f"Distancia media ao centro da placa ({unid})",
         _num(L.get(f"dist_media_ao_centro_da_arena_{unid}"), 1)),
        (f"Distancia media a parede ({unid})",
         _num(L.get(f"dist_media_a_parede_{unid}"), 1)),
        ("Tempo junto a parede (%)", _pct(L.get("pct_tempo_junto_a_parede"))),
        ("", ""),
        ("EXPLORACAO DA PLACA", ""),
        ("", ""),
        ("Areas exploradas", _num(L.get("areas_exploradas"), 0)),
        ("Numero de areas da grade", _num(L.get("areas_totais"), 0)),
        ("Taxa de exploracao (%)", _pct(L.get("taxa_exploracao_pct"))),
    ]
    zonas = sorted({c[len("prop_insetos_em_"):] for c in L
                    if c.startswith("prop_insetos_em_")})
    for z in zonas:
        itens += [
            ("", ""),
            (f"ZONA: {z.upper()}", ""),
            ("", ""),
            (f"Area da zona ({unid}2)", _num(L.get(f"area_{z}_{unid}2"), 1)),
            ("Insetos na zona (media por quadro)",
             _num(L.get(f"insetos_em_{z}_media"), 2)),
            ("Insetos na zona (% dos detectados)",
             _pct(L.get(f"pct_insetos_em_{z}"))),
            ("Tempo por inseto na zona (min)",
             _num(L.get(f"tempo_por_inseto_em_{z}_min"), 2)),
            ("Indice de preferencia (1 = ao acaso)",
             _num(L.get(f"indice_preferencia_{z}"), 2)),
            (f"Distancia media ao centro da zona ({unid})",
             _num(L.get(f"dist_media_ao_centro_do_{z}_{unid}"), 1)),
            (f"Distancia media a borda da zona ({unid})",
             _num(L.get(f"dist_media_a_borda_do_{z}_{unid}"), 1)),
        ]
    return itens


def painel_arena(linha: Dict, unid: str = "mm") -> List[Tuple[str, str]]:
    """Bloco de estatisticas de uma arena, pronto para leitura.

    Formato inspirado no painel do ToxTrac, com os nomes em portugues e as
    metricas que este pipeline calcula de fato.
    """
    L = linha
    if "insetos_detectados_por_quadro" in L:
        return painel_placa(L, unid)
    leitura_s = _leitura_s(L)
    itens: List[Tuple[str, str]] = [
        ("IDENTIFICACAO DA LEITURA", ""),
        ("", ""),
        ("Janela analisada", str(L.get("janela") or "total")),
        ("Tempo de leitura (min)",
         _num(leitura_s / 60.0, 1) if leitura_s else ""),
        ("Tempo de leitura (m:s)", _mmss(leitura_s) if leitura_s else ""),
        ("Trajetorias (IDs) na arena", _num(L.get("n_insetos"), 0)),
        ("", ""),
        ("ESTATISTICAS DE RASTREAMENTO", ""),
        ("", ""),
        (f"Velocidade media ({unid}/s)", _num(L.get(f"velocidade_media_{unid}_s"), 3)),
        (f"Velocidade media em movimento ({unid}/s)",
         _num(L.get(f"velocidade_media_em_movimento_{unid}_s"), 3)),
        (f"Velocidade maxima ({unid}/s)", _num(L.get(f"velocidade_maxima_{unid}_s"), 3)),
        (f"Aceleracao media ({unid}/s2)", _num(L.get(f"aceleracao_media_{unid}_s2"), 3)),
        ("Taxa de mobilidade (%)", _pct(L.get("taxa_mobilidade_pct"))),
        (f"Distancia total ({unid})", _num(L.get(f"distancia_total_{unid}"), 1)),
        ("Retilinearidade (0 a 1)", _num(L.get("retilinearidade_0a1"), 3)),
        ("Sinuosidade", _num(L.get("sinuosidade"), 3)),
        ("Angulo de virada medio (graus)", _num(L.get("angulo_virada_medio_graus"), 1)),
        ("", ""),
        ("Amostras com inseto visivel", _num(L.get("quadros_visiveis"), 0)),
        ("Tempo visivel (m:s)", _mmss(L.get("tempo_visivel_s"))),
        ("Amostras sem deteccao", _num(L.get("quadros_invisiveis"), 0)),
        ("Tempo sem deteccao (m:s)", _mmss(L.get("tempo_invisivel_s"))),
        ("Taxa de visibilidade (%)", _pct(L.get("taxa_visibilidade_pct"))),
        ("Primeiro quadro visivel", _num(L.get("primeiro_quadro_visivel"), 0)),
        ("Ultimo quadro visivel", _num(L.get("ultimo_quadro_visivel"), 0)),
        ("", ""),
        ("Areas exploradas", _num(L.get("areas_exploradas"), 0)),
        ("Numero de areas da grade", _num(L.get("areas_totais"), 0)),
        ("Taxa de exploracao (%)", _pct(L.get("taxa_exploracao_pct"))),
        ("", ""),
        ("Eventos de imobilidade", _num(L.get("eventos_imobilidade"), 0)),
        ("Tempo total imovel nos eventos (m:s)",
         _mmss(L.get("tempo_total_imovel_eventos_s"))),
        ("Tempo medio por evento (m:s)", _mmss(L.get("tempo_medio_evento_imovel_s"))),
        ("Proporcao do tempo parado (%)",
         _pct(100.0 * float(L.get("prop_tempo_parado") or 0))),
    ]
    # blocos de zona
    zonas = sorted({c[len("tempo_em_"):-2] for c in L
                    if c.startswith("tempo_em_") and c.endswith("_s")})
    for z in zonas:
        itens += [
            ("", ""),
            (f"ZONA: {z.upper()}", ""),
            ("", ""),
            (f"Area da zona ({unid}2)", _num(L.get(f"area_{z}_{unid}2"), 1)),
            ("Amostras dentro", _num(L.get(f"quadros_dentro_{z}"), 0)),
            ("Tempo dentro (m:s)", _mmss(L.get(f"tempo_em_{z}_s"))),
            ("Taxa dentro (%)", _pct(L.get(f"taxa_dentro_{z}_pct"))),
            ("Amostras fora", _num(L.get(f"quadros_fora_{z}"), 0)),
            ("Tempo fora (m:s)", _mmss(L.get(f"tempo_fora_{z}_s"))),
            ("Taxa fora (%)", _pct(L.get(f"taxa_fora_{z}_pct"))),
            ("Entradas na zona", _num(L.get(f"entradas_em_{z}"), 0)),
            ("Saidas da zona", _num(L.get(f"saidas_de_{z}"), 0)),
            ("Latencia da 1a entrada (m:s)",
             _mmss(L.get(f"latencia_1a_entrada_{z}_s"))),
            (f"Distancia dentro da zona ({unid})",
             _num(L.get(f"distancia_dentro_de_{z}_{unid}"), 1)),
        ]
    return itens


def texto_painel(linha: Dict, titulo: str = "", unid: str = "mm") -> str:
    linhas = []
    if titulo:
        linhas += [titulo, "=" * max(30, len(titulo)), ""]
    for rot, val in painel_arena(linha, unid):
        if not rot and not val:
            linhas.append("")
        elif not val:
            linhas.append(rot)
            linhas.append("-" * len(rot))
        else:
            linhas.append(f"{rot:.<46}{val:>14}")
    return "\n".join(linhas)


def exportar_painel(resumo: List[Dict], destino: str, cfg: Dict,
                    placas: Optional[List[Dict]] = None) -> str:
    """Escreve uma aba 'RESUMO' com um painel por placa, lado a lado.

    Se as linhas por placa forem passadas, o painel e montado a partir delas,
    que e a leitura correta quando a unidade experimental e a placa.
    """
    import pandas as pd
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    unid = "mm" if cfg.get("mm_por_pixel") else "px"
    tab = tabela_placa(placas) if placas else tabela_simples(resumo)
    if tab.empty:
        raise RuntimeError("Nada para resumir.")
    modo = "a" if os.path.exists(destino) else "w"
    argumentos = dict(engine="openpyxl", mode=modo)
    if modo == "a":
        argumentos["if_sheet_exists"] = "replace"
    with pd.ExcelWriter(destino, **argumentos) as wr:
        vazio = pd.DataFrame()
        vazio.to_excel(wr, sheet_name="RESUMO")
        ws = wr.sheets["RESUMO"]
        col = 1
        for _, linha in tab.iterrows():
            dados = linha.to_dict()
            titulo = f'{dados.get("video", "")} | {dados.get("arena", "")}'
            ws.cell(row=1, column=col, value=titulo).font = Font(bold=True, size=12)
            ws.cell(row=1, column=col).fill = PatternFill("solid", fgColor="D6E4F0")
            leitura_s = (float(dados.get("tempo_analisado_min") or 0) * 60.0
                         if "tempo_analisado_min" in dados else _leitura_s(dados))
            sub = (f'janela: {dados.get("janela") or "total"}  |  '
                   f'tempo de leitura: {leitura_s / 60.0:.1f} min '
                   f'({_mmss(leitura_s)})')
            ws.cell(row=2, column=col, value=sub).font = Font(italic=True, size=10,
                                                              color="1F3864")
            ws.cell(row=2, column=col).fill = PatternFill("solid", fgColor="EAF1F8")
            for i, (rot, val) in enumerate(painel_arena(dados, unid), start=4):
                c1 = ws.cell(row=i, column=col, value=rot)
                c2 = ws.cell(row=i, column=col + 1, value=val)
                if rot and not val:
                    c1.font = Font(bold=True, color="1F3864")
                c2.alignment = Alignment(horizontal="right")
            ws.column_dimensions[get_column_letter(col)].width = 40
            ws.column_dimensions[get_column_letter(col + 1)].width = 14
            col += 3
    print(f"[painel] resumo por arena gravado em {destino}")
    return destino


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        description="Analise de comportamento de insetos em videos ja gravados.")
    p.add_argument("comando", choices=["info", "arena", "fundo", "rastrear",
                                       "metricas", "conferir", "tudo", "quadros",
                                       "trecho"])
    p.add_argument("video", nargs="?")
    p.add_argument("-c", "--config")
    p.add_argument("-o", "--saida", default="saida")
    p.add_argument("--traj")
    p.add_argument("--segundos", type=float, default=30.0)
    p.add_argument("--n", type=int, default=10,
                   help="quantos quadros exportar no comando quadros")
    p.add_argument("--inicio-min", type=float, default=0.0,
                   help="minuto inicial do comando trecho")
    p.add_argument("--duracao-min", type=float, default=10.0,
                   help="duracao em minutos do comando trecho")
    p.add_argument("-j", "--processos", type=int, default=1,
                   help="numero de processos paralelos no rastreamento")
    p.add_argument("--calibrar", nargs="?", const=3, type=int, default=None,
                   metavar="N",
                   help="modo calibracao: le N janelas (padrao 3) de "
                        "--janela-min minutos, igualmente espacadas do comeco ao "
                        "fim da filmagem, em vez do arquivo inteiro")
    p.add_argument("--janela-min", dest="janela_min", type=float, default=10.0,
                   help="duracao de cada janela do modo calibracao, em minutos")
    p.add_argument("--threads", type=int, default=None, metavar="N",
                   help="quantos nucleos este processo pode usar. Importa quando "
                        "varias filmagens rodam ao mesmo tempo: sem isso, cada "
                        "processo tenta usar a maquina inteira para decodificar "
                        "video e os processos disputam entre si, ficando mais "
                        "lentos do que se cada um tivesse a sua fatia")
    p.add_argument("--de", dest="de_min", type=float, default=None, metavar="MIN",
                   help="trecho fixo de leitura: minuto da filmagem em que a "
                        "analise comeca (ex.: 60 = depois da primeira hora). "
                        "Convertido em quadros pela taxa real do arquivo, entao "
                        "o mesmo numero vale para filmagens de 24, 30 ou 60 fps")
    p.add_argument("--ate", dest="ate_min", type=float, default=None, metavar="MIN",
                   help="trecho fixo de leitura: minuto da filmagem em que a "
                        "analise termina (ex.: 300 = ate completar 5 h). Se a "
                        "filmagem for mais curta, le ate o fim e avisa")
    p.add_argument("--a-cada", dest="a_cada_min", type=float, default=None,
                   metavar="MIN",
                   help="leitura por amostras: tamanho do ciclo, em minutos. "
                        "Com --ler, o motor le os primeiros --ler minutos de "
                        "cada ciclo de --a-cada minutos, dentro do trecho "
                        "(ex.: --a-cada 60 --ler 10 = 10 min de cada hora). "
                        "Entre uma amostra e a seguinte o arquivo e saltado, "
                        "nenhum deslocamento atravessa o salto e a identidade "
                        "dos individuos recomeca")
    p.add_argument("--ler", dest="ler_min", type=float, default=None, metavar="MIN",
                   help="leitura por amostras: minutos lidos em cada ciclo de "
                        "--a-cada")
    p.add_argument("--amostra-no", dest="amostra_no", choices=("meio", "inicio"),
                   default="meio",
                   help="onde a amostra cai dentro de cada ciclo: no MEIO "
                        "(padrao; evita a agitacao logo depois do manuseio) ou "
                        "no inicio")
    p.add_argument("--cena-inicio", dest="cena_inicio", type=float, default=None,
                   metavar="MIN",
                   help="minutos iniciais da filmagem usados como cena inicial "
                        "(separa sujeira de inseto que parou); 0 desliga. Padrao: "
                        "o do config (10)")
    p.add_argument("--sem-mapas", dest="sem_mapas", action="store_true",
                   help="nao gerar os mapas de calor no fim de metricas/tudo")
    p.add_argument("--mapas-por-janela", dest="mapas_por_janela", action="store_true",
                   help="alem do mapa da leitura inteira, um mapa por janela de "
                        "tempo do config (janela_min)")
    a = p.parse_args(argv)

    if a.threads and a.threads > 0:
        try:
            cv2.setNumThreads(int(a.threads))
        except Exception:
            pass
        for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                    "NUMEXPR_NUM_THREADS"):
            os.environ.setdefault(var, str(int(a.threads)))

    cfg = carregar_config(a.config)
    if (a.comando in ("rastrear", "metricas", "tudo", "conferir", "quadros", "trecho")
            and cfg.get("escala_automatica") and not cfg.get("mm_por_pixel")):
        sys.exit("[escala] escala_automatica esta ligada, mas o config nao tem arenas "
                 "marcadas para medir a escala. Rode o comando arena antes de ler.")
    if a.cena_inicio is not None:
        cfg["cena_inicio_min"] = float(a.cena_inicio)
    if a.a_cada_min is not None or a.ler_min is not None:
        if a.a_cada_min is None or a.ler_min is None:
            sys.exit("[amostragem] --a-cada e --ler andam juntos")
        ciclo, ler = float(a.a_cada_min), float(a.ler_min)
        if ciclo <= 0 or ler <= 0:
            sys.exit("[amostragem] --a-cada e --ler tem de ser maiores que zero")
        if ler > ciclo:
            sys.exit(f"[amostragem] nao da para ler {ler:g} min a cada {ciclo:g} min")
        if ler >= ciclo:
            cfg["ler_min"], cfg["pular_min"] = 0.0, 0.0
            print("[amostragem] ler o ciclo inteiro: leitura continua")
        else:
            cfg["ler_min"], cfg["pular_min"] = ler, ciclo - ler
            desloc = (ciclo - ler) / 2.0 if a.amostra_no == "meio" else 0.0
            cfg["amostra_deslocamento_min"] = desloc
            print(f"[amostragem] a cada {ciclo:g} min le {ler:g} (pula {ciclo - ler:g}), "
                  f"amostra no {a.amostra_no} do ciclo: a primeira comeca "
                  f"{desloc:g} min depois do inicio do trecho")
    if a.calibrar:
        cfg["janelas_calibracao"] = int(a.calibrar)
        cfg["janela_calibracao_min"] = float(a.janela_min)
        print(f"[calibracao] {a.calibrar} janela(s) de {a.janela_min:g} min, "
              f"espacadas do comeco ao fim da filmagem")
    if (a.de_min is not None or a.ate_min is not None) and a.video:
        # Trecho fixo em minutos. Vira quadro_inicial/quadro_final AQUI, uma
        # vez so, para todo o resto do programa (cena permanente, rastreio,
        # metricas por janela, paralelismo) enxergar o mesmo trecho.
        info_t = ler_info(a.video)
        fps_t = float(info_t.fps or 30.0)
        ultimo = max(0, int(info_t.n_quadros) - 1)
        q_de = int(round(float(a.de_min or 0.0) * 60.0 * fps_t))
        q_ate = (int(round(float(a.ate_min) * 60.0 * fps_t)) - 1
                 if a.ate_min is not None else ultimo)
        if q_de > ultimo:
            sys.exit(f"[trecho] a filmagem tem {info_t.duracao_s/60:.1f} min e o "
                     f"trecho pedido comeca no minuto {a.de_min:g}: nada a ler")
        if q_ate > ultimo:
            print(f"[trecho] AVISO: a filmagem tem {info_t.duracao_s/60:.1f} min, "
                  f"menos que o minuto final pedido ({a.ate_min:g}); le ate o fim. "
                  f"Trecho efetivo: {a.de_min or 0:g} a {info_t.duracao_s/60:.1f} min")
            q_ate = ultimo
        cfg["quadro_inicial"] = int(q_de)
        cfg["quadro_final"] = int(q_ate)
        cfg["trecho_min"] = [float(a.de_min or 0.0),
                             float((q_ate + 1) / fps_t / 60.0)]
        print(f"[trecho] lendo do minuto {a.de_min or 0:g} ao "
              f"{(q_ate + 1) / fps_t / 60.0:.1f} (quadros {q_de} a {q_ate}, "
              f"{fps_t:.3f} fps)")
    os.makedirs(a.saida, exist_ok=True)
    base = os.path.splitext(os.path.basename(a.video or "saida"))[0]
    csv_traj = a.traj or os.path.join(a.saida, f"{base}_trajetorias.csv")

    if a.comando == "info":
        info = ler_info(a.video)
        print(info.resumo())
        for iv in (0.5, 1.0, 2.0, 5.0):
            n = int(info.duracao_s / iv)
            print(f"  a 1 quadro a cada {iv:>4.1f} s  ->  {n:>8} quadros efetivos")
        return 0

    if a.comando == "quadros":
        exportar_quadros(a.video, cfg, a.saida, a.n)
        return 0

    if a.comando == "trecho":
        exportar_trecho(a.video, cfg, a.saida, a.inicio_min, a.duracao_min)
        return 0

    if a.comando == "arena":
        png = os.path.join(a.saida, f"{base}_arenas.png")
        arenas = detectar_arenas(a.video, cfg, png)
        cfg["arenas"] = arenas
        destino = salvar_config(cfg, os.path.join(a.saida, f"{base}_config.yaml"))
        print(f"[arena] configuracao inicial escrita em {destino}")
        return 0

    if a.comando == "fundo":
        cv2.imwrite(os.path.join(a.saida, f"{base}_fundo.png"), estimar_fundo(a.video, cfg))
        return 0

    if a.comando in ("rastrear", "tudo"):
        rastrear(a.video, cfg, csv_traj, processos=a.processos)
        if a.comando == "rastrear":
            return 0

    if a.comando in ("metricas", "tudo"):
        info = ler_info(a.video)
        resumo, series = calcular_metricas(csv_traj, cfg, info.fps)
        exportar_excel(resumo, series,
                       os.path.join(a.saida, f"{base}_metricas.xlsx"),
                       os.path.basename(a.video), cfg)
        placas = metricas_placa(csv_traj, cfg, info.fps)
        for r in placas:
            r["janela"] = "total"
            r["video"] = os.path.basename(a.video)
        for r in resumo:
            r.setdefault("janela", "total")
            r["video"] = os.path.basename(a.video)
        exportar_consolidado(resumo, os.path.join(a.saida, f"{base}_por_placa.xlsx"),
                             cfg, placas)
        exportar_painel(resumo, os.path.join(a.saida, f"{base}_por_placa.xlsx"),
                        cfg, placas)
        if not a.sem_mapas:
            # Mapas de calor por placa e media das placas, na pasta "mapas" ao
            # lado da tabela. Falta de matplotlib avisa e nao derruba a rodada:
            # a tabela por placa ja esta gravada nesse ponto.
            try:
                mapas_de_calor(csv_traj, cfg, info.fps, os.path.join(a.saida, "mapas"),
                               nome_video=base, por_janela=bool(a.mapas_por_janela))
            except Exception as exc:
                print(f"[mapa] AVISO: nao gerou os mapas de calor: {exc}")
        return 0

    if a.comando == "conferir":
        video_conferencia(a.video, csv_traj, cfg,
                          os.path.join(a.saida, f"{base}_conferencia.mp4"), a.segundos)
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
