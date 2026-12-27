# AGRIMIP Track

Leitura de vídeo de insetos em arena fechada com zona de interesse (disco foliar), a partir de filmagens já gravadas. O programa acha as arenas e os discos, detecta os insetos quadro a quadro, inclusive os parados, e entrega por arena a posição, a ocupação do disco e a movimentação.

> **In English.** AGRIMIP Track reads pre-recorded videos of small insects in closed arenas with a zone of interest (a leaf disc). It finds arenas and discs, detects insects frame by frame, including motionless ones, and reports position, disc occupancy and movement per arena. It was built and checked with adult *Diaphorina citri* only, for insects that move little. This first public release ships the code (engine, training module, window in Portuguese and English), under the GNU GPL version 3, with the two *D. citri* detection models used in the author's doctoral work and their validation figures (`modelos/LEIA-ME.md`). Off the leaf disc the detector finds 90% to 93% of the marked insects, motionless ones included; on the leaf disc itself it is weak (9% to 15%), and this is reported as such. On the same blind annotation, a background-subtraction approach (re-implemented, not the ToxTrac program itself) reached a recall of 0.08 against 0.81. Documentation and output spreadsheets are in Portuguese (`MANUAL.md`).

> **Ponto de partida, não programa pronto.** Os modelos e os dois configs de partida deste pacote são os da cena do doutorado do autor (*D. citri* adulta, placa de 150 mm ou arena de 60 mm, disco foliar, câmera de cima). Em outra câmera, outra luz, outro tamanho de arena ou outro inseto, eles servem para começar: confira a leitura contra marcação a mão (`MANUAL.md`, seção 8) e, quase sempre, treine um modelo com os seus vídeos. A literatura de visão computacional em ecologia mostra o mesmo de forma repetida: modelo treinado num lugar perde acerto em lugar novo, e poucas marcações da cena nova recuperam boa parte da perda. Os problemas conhecidos, o que a janela já contorna e as referências estão em `PROBLEMAS_CONHECIDOS.md`.
>
> **A starting point, not a finished tool.** The shipped models and starting configs come from the author's own scene. In any other camera, lighting, arena size or insect, check the reading against hand annotation and, in most cases, train your own model. Known issues and workarounds: `PROBLEMAS_CONHECIDOS.md`.

## Situação desta versão (6.3.0 com interface 0.6.0, 20/12/2026)

É a primeira versão pública, com o código e os modelos de detecção usados no doutorado do autor. O que ela é e o que ainda não é:

| | Situação |
|---|---|
| Motor de leitura (9 comandos) | Pronto. Usado nas leituras do doutorado do autor |
| Projeto, leitura por amostras, programas de conferência | Prontos |
| Treino de modelo (`motor/treino.py`, 5 comandos) | Pronto pela linha de comando |
| Janela (`interface/`, português e inglês) | Versão 0.6.0. Conferida por teste automático e pela leitura de quatro filmagens inteiras de placa de 150 mm (7,8 a 8,0 h cada) na sessão de testes de 20/12/2026 |
| Configs de partida | Dois: `motor/config_de_partida.yaml` (arena de 60 mm) e `motor/config_de_partida_placa150.yaml` (placa de 150 mm, os valores da leitura do doutorado). A janela escolhe pelo diâmetro da placa |
| Medidas por hora e série completa | Calculadas pela janela depois da leitura (`motor/medidas_por_janela.py`), com as funções do próprio motor |
| Problemas conhecidos | Lista em `PROBLEMAS_CONHECIDOS.md`, com o que fazer em cada um |
| Modelos de detecção de D. citri | Dois, na pasta `modelos/`: placa de 150 mm e arena de 60 mm |
| Números de validação publicados | Em `modelos/LEIA-ME.md`, por zona e por grupo. **A detecção sobre o disco foliar é fraca** |
| Testes | Três testes automáticos com vídeo sintético (`testes/`) |
| Licença | GNU GPL versão 3 (arquivo `LICENSE`) |
| Idioma das saídas | Planilhas e mensagens em português |

Os modelos valem para a cena em que foram treinados. Se a sua arena, a sua câmera ou o seu inseto forem outros, confira a leitura a olho e treine um modelo com os seus vídeos (`MANUAL.md`, seção 8). Sem modelo, o programa lê pelo critério de área, o que serve para conhecer o programa e não para resultado.

## Instalação

Python 3.10 ou mais novo.

    pip install -r requirements.txt

Para conferir:

    python testes/teste_ponta_a_ponta.py
    python testes/teste_interface.py
    python testes/teste_treino.py

Os três têm de terminar dizendo que tudo passou. No Windows, a janela abre com dois cliques em `AGRIMIP_Track.bat`.

## Para que inseto ele foi feito

Tudo aqui foi desenvolvido, ajustado e conferido com **Diaphorina citri** (psilídeo-dos-citros, adulto, cerca de 3 mm), em placa de Petri com disco foliar verde, filmada de cima.

O programa foi pensado para **insetos que se movem pouco**: que passam a maior parte do tempo parados, se alimentando ou em repouso, e andam em trechos curtos. É a situação em que os rastreadores por subtração de fundo falham, porque o inseto parado some no fundo da imagem.

O que isso quer dizer na prática:

- Foi conferido com uma espécie. Para qualquer outra, o programa roda, mas o acerto não foi medido.
- Inseto que anda muito e rápido, que voa dentro da arena ou que se amontoa foge do que foi testado.
- O número de insetos por arena é declarado pelo usuário e o programa conta com ele.

## O que está preso ao psilídeo

Estes valores estão no código ou no config de partida com o tamanho e o ritmo de D. citri. Quem for usar com outro inseto precisa revê-los. A tabela traz os do config da arena de 60 mm; na placa de 150 mm valem os de `motor/config_de_partida_placa150.yaml` (por exemplo, 1 quadro analisado por segundo, piso do limiar 8 e memória de 10 quadros).

| Onde | Nome | Valor | O que representa |
|---|---|---|---|
| `motor/config_de_partida.yaml` | `area_min_mm2`, `area_max_mm2` | 1,0 e 25,0 | Tamanho aceito do candidato a inseto |
| `motor/config_de_partida.yaml` | `area_clf_min_mm2`, `area_clf_max_mm2` | 0,75 e 5,6 | Tamanho que chega ao classificador |
| `motor/config_de_partida.yaml` | `fps_analise`, `intervalo_passo_s` | 2,0 e 1,0 | Quadros analisados por segundo e passo do deslocamento |
| `motor/config_de_partida.yaml` | `cena_inicio_min` | 10 | Minutos iniciais usados como cena de referência |
| `motor/agrimip_motor.py` | `blackhat_kernel_mm` | 4,0 | Tamanho do realce de objeto escuro pequeno |
| `motor/agrimip_motor.py` | `dist_max_mm`, `desloc_min_mm` | 14,0 e 0,47 | Maior e menor passo aceito entre quadros |
| `motor/agrimip_motor.py` | `limiar_movimento_mm`, `vel_imovel` | 1,0 e 0,5 | A partir de quanto o inseto conta como em movimento |
| `motor/agrimip_motor.py` | `classificador_recorte_mm` | 9,0 | Lado do recorte que o classificador olha |
| `motor/agrimip_motor.py` | `inseto_escuro` | verdadeiro | Inseto mais escuro que o fundo |
| `motor/agrimip_motor.py` | função `discos_verdes` | faixa de verde | A zona de interesse é achada pela cor verde |
| `motor/agrimip_motor.py` | medida `verde_relativo` | no classificador | O classificador usa a cor para separar inseto de folha |
| `motor/teto_deteccao.py` | `RAIO_MM`, `CELULA_MM` | 5,0 e 2,0 | Quanto o inseto anda em 1 s; célula de estrutura fixa |
| `motor/insetos_parados.py` | `RAIO_MM`, `DESVIO_MAX_MM` | 2,0 e 0,8 | Quando duas detecções são o mesmo corpo parado |
| `motor/insetos_parados.py` | `DUR_MORTO_MIN`, `DUR_FICHA_MIN` | 120 e 30 | Minutos parado, fora do disco e até o fim, para contar como morto; para entrar na ficha |
| `motor/insetos_parados.py` | `BORDA_MM`, `RECORTE_MM` | 3,0 e 12,0 | Faixa junto ao disco que conta como disco; recorte da ficha |
| `motor/folha_recusados.py` | `LADO_MM` | 9,0 | Recorte da folha de conferência |

Os dois modelos publicados (`modelos/`) são de D. citri adulta. Cada inseto e cada arena pedem um modelo treinado com imagens deles.

## Como usar

    python motor/agrimip_motor.py arena video.mp4 -c motor/config_de_partida.yaml -o configs
    (preencher no config: diametro_placa_mm, diametro_disco_mm, n_esperado, classificador_npz)
    python motor/agrimip_motor.py tudo video.mp4 -c configs/video_config.yaml -o leituras/rodada/video

Depois da leitura, na pasta da rodada: `teto_deteccao.py`, `insetos_parados.py`, `quadros_conferencia.py` e `folha_recusados.py` conferem a qualidade. O projeto (pasta dos configs, tabela das filmagens, modelo) é descrito em `projeto.json`; o formato está no começo de `motor/projeto.py`.

Para placa de 150 mm, troque `motor/config_de_partida.yaml` por `motor/config_de_partida_placa150.yaml` nos comandos acima. Depois do comando `arena`, rode `python motor/arenas_pela_razao.py video.mp4 configs/video_config.yaml --antes CONFIG_DE_PARTIDA --placa-mm 150 --disco-mm 40` para ajustar a borda das placas pela razão entre os diâmetros, e confira a imagem `configs/video_arenas_ajuste.png`. Depois da leitura, `python motor/medidas_por_janela.py PASTA_DA_FILMAGEM configs/video_config.yaml` grava as medidas por hora (com `--serie`, também a série temporal inteira). Pela janela, os três passos são automáticos.

## Quem quiser pode atualizar, criando versões

O programa é aberto para ser adaptado a outro inseto, outra arena ou outro detector. A regra é uma só: **não alterar uma versão existente; criar outra.**

1. Copie o pacote e trabalhe na cópia.
2. Mude os valores da tabela acima para o seu inseto e, se for o caso, treine o seu modelo.
3. Dê nome ao que criou, seguindo `VERSOES.md`: número novo para o programa, e para o modelo `<espécie>-<arena>-<linha>-<número>`.
4. Rode o teste de ponta a ponta e confira a leitura a olho com `quadros_conferencia.py` antes de usar o resultado.
5. Diga na sua publicação qual versão do programa e qual modelo usou.

Uma versão nova não herda a conferência da anterior. O que foi medido com D. citri vale para D. citri.

## O que foi medido

Detecção quadro a quadro do modelo da arena de 60 mm, contra marcação cega (`modelos/LEIA-ME.md` traz as tabelas completas, por zona e por grupo).

| Zona da arena | Recall | Precisão | Leitura |
|---|---|---|---|
| Fundo da arena (fora do disco) | 0,90 a 0,93 | 0,96 a 0,97 | **Boa** |
| Borda do disco | 0,62 a 0,63 | 0,80 a 0,82 | Mediana |
| Sobre o disco foliar | 0,09 a 0,15 | 0,34 a 0,39 | **Fraca** |

Fora do disco, onde estava de 65% a 76% dos insetos marcados, o programa acha mais de 9 em cada 10, inclusive os parados. Sobre a folha ele acha cerca de 1 em cada 10.

Na mesma marcação, a abordagem por subtração de fundo (comum nos rastreadores gratuitos, como o ToxTrac; aqui refeita em Python, e não o programa em si) teve recall de 0,08 no total e de 0,10 no fundo da arena, contra 0,81 e 0,93 do AGRIMIP Track. Ela perde o inseto que para. Sobre o disco foliar as duas abordagens falham.

## Limites conhecidos

- Inseto parado em cima da folha é o caso mais difícil: o contraste cai e a maior parte dos insetos sobre o disco não é detectada. Na validação do modelo da arena de 60 mm, o programa achou de 9% a 15% dos insetos que estavam sobre a folha (`modelos/LEIA-ME.md`). A ocupação do disco sai subestimada.
- O modelo da placa de 150 mm não tem marcação cega quadro a quadro; a validação dele é mais fraca que a do outro.
- Mancha escura na folha (dano, necrose) pode ser tomada por inseto parado.
- A identidade de cada inseto troca ao longo da leitura. Por isso as medidas são por arena, e não por indivíduo.
- Sem estímulo, o vídeo não separa inseto morto de inseto imóvel.
- A detecção automática de arenas do motor erra a borda da placa grande. A janela ajusta pela razão entre os diâmetros da placa e do disco; a imagem de ajuste tem de ser conferida a olho. No teste de 20/12/2026, com as arenas automáticas ajustadas, detecção e velocidade ficaram próximas das da leitura com arenas conferidas, mas o tempo junto à parede não: ele muda muito com poucos milímetros de erro no centro da arena.
- Os demais problemas conhecidos do motor 6.3.0 e do pacote, com o que fazer em cada um: `PROBLEMAS_CONHECIDOS.md`.

## Manual

O passo a passo de instalação, filmagem, leitura, conferência e treino está em `MANUAL.md`.

## Autoria e como foi feito

Desenvolvido por Daniel Santos, no Grupo AGRIMIP, FCA/UNESP, Botucatu, durante o doutorado.

O código foi escrito com o Claude, modelo de inteligência artificial da Anthropic, em sessões de trabalho conduzidas pelo autor, que definiu os requisitos, filmou os ensaios, marcou os insetos à mão, rodou as leituras e os treinos, conferiu os resultados e tomou as decisões de método. O Claude não é autor do programa nem de publicações derivadas dele; a responsabilidade pelo programa e pelos resultados é das pessoas que assinam o trabalho.

## Licença

GNU General Public License, versão 3 (arquivo `LICENSE`). Qualquer pessoa pode usar, estudar, modificar e redistribuir o programa e os modelos. Quem distribuir uma versão modificada tem de fazê-lo sob a mesma licença e com o código aberto. O programa é entregue sem garantia.

## Como citar

Veja `CITATION.cff`. Cite sempre a versão do programa e o nome do modelo que usou.

## Como contribuir

Veja `COMO_CONTRIBUIR.md`.
