# AGRIMIP Track: versões

## Programa

Numeração MAIOR.MENOR.CORREÇÃO.

| Versão | Data | O que mudou |
|---|---|---|
| 6.0.0 | 24/11/2026 | Primeiro motor do pacote de publicação |
| 6.1.0 | 24/11/2026 | Entram o módulo de projeto, a leitura por amostras e os quatro programas de qualidade; teste de ponta a ponta com vídeo sintético |
| 6.2.0 | 24/11/2026 | Escala automática pelo diâmetro declarado (chave nova, desligada por padrão) e config de partida com os valores de leitura validados |
| 6.3.0 | 25/11/2026 | Entram o módulo de treino (`motor/treino.py`, cinco comandos) e a janela (interface 0.3.0, português e inglês, com a lista dos modelos encontrados nas pastas do aplicativo e do projeto e modelo próprio por filmagem, opcional). Os cortes do parecer viram chaves do config, com o padrão igual ao painel original, e o config de partida traz cortes provisórios. A janela passa a gravar o número de insetos em cada arena, sem o que a taxa de detecção e o parecer saíam vazios. A leitura não muda |
| 6.3.0 (interface 0.4.0) | 26/11/2026 | Só a janela muda: menu lateral com os passos na ordem do trabalho (Projeto, Vídeos, Arenas, Treinar, Testar, Ler, Conferir, Medições, Exportar) no lugar das abas, tela de medições com todas as arenas da rodada e exportação da rodada em Excel de uma aba. O motor e a leitura não mudam |
| 6.3.0 (primeira publicação) | 30/11/2026 | Entram o arquivo de licença (GNU GPL versão 3) e a pasta `modelos/`, com os dois modelos de D. citri e a validação deles. O código não muda |
| 6.3.0 (interface 0.6.0) | 20/12/2026 | O motor não muda. Entram o config de partida da placa de 150 mm (`motor/config_de_partida_placa150.yaml`, os valores da leitura do doutorado em placa grande) e a escolha automática do ponto de partida pelo diâmetro da placa; os cortes do classificador passam a poder ser declarados no projeto; os cortes do parecer que faltam no config vêm do ponto de partida. A detecção de arenas ganha um segundo passo, `motor/arenas_pela_razao.py`, que ajusta a borda da placa pela razão entre os diâmetros. Depois de cada leitura a janela calcula as medidas por hora (`motor/medidas_por_janela.py`, com as funções de janela do próprio motor), e a série temporal inteira pode ser gravada em CSV. Parar fica registrado como interrompido e encerra os processos da leitura em paralelo. Correções menores e a lista `PROBLEMAS_CONHECIDOS.md` |
| 6.3.0 (interface 0.5.0) | 02/12/2026 | Só a janela muda: papel do vídeo (treino, teste ou leitura), tela Treinar ligada aos cinco passos do treino com trava de ordem, medições em quatro grupos, insetos não localizados e os dois limites do disco como colunas calculadas pela janela, lista do que falta para ler na tela Projeto e cópia das arenas para as filmagens da mesma sessão. O motor, o treino e a leitura não mudam |

- MAIOR muda quando a saída de uma mesma leitura deixa de ser igual.
- MENOR muda quando entra função nova sem alterar leitura existente.
- CORREÇÃO muda em conserto que não altera resultado.

## Detectores

O programa aceita dois detectores, tratados como linhas de versão separadas.

| Linha | Detector | Exige | Situação |
|---|---|---|---|
| clf | Candidatos por realce de imagem mais classificador | numpy e OpenCV | Padrão |
| cnn | Rede de detecção | GPU e biblioteca de terceiros | Opcional |

## Modelos

Nome: `<espécie>-<arena>-<linha>-<número>`.

| Modelo | Cena | Situação |
|---|---|---|
| `dcitri-placa150-clf-1` | Placa de 150 mm, disco de 40 mm, 10 insetos | Publicado. Sem marcação cega quadro a quadro |
| `dcitri-arena60-clf-1` (4 dobras) | Arena de 60 mm, disco de 24 mm, 5 insetos | Publicado. Validado fora da dobra, por zona e por grupo |

Os arquivos e os números de validação estão em `modelos/` (`modelos/LEIA-ME.md`). Os dois foram treinados antes do comando `congelar` existir e não têm a pasta de versão completa descrita abaixo.

Uma versão de modelo é uma pasta com `modelo.npz`, `config_de_partida.yaml`, `ficha.json` (dados, treino, validação por zona, critérios, SHA-256) e as tabelas de validação. É o que `treino.py congelar` grava.

## Registro em cada leitura

Previsto e ainda não implementado: gravar em toda saída a versão do programa, o nome do modelo e o SHA-256 do arquivo do modelo. Por enquanto, anote esses três dados junto com a leitura.

## Como criar uma versão

O programa foi feito com Diaphorina citri, para insetos que se movem pouco. Quem quiser adaptar cria uma versão; não altera uma existente.

- Mudou valor de tamanho, de tempo ou de regra de leitura: versão nova do programa (MAIOR, porque a saída muda).
- Treinou modelo para outro inseto ou outra arena: modelo novo, com o nome da espécie e da arena.
- Acrescente uma linha na tabela de versões dizendo o que mudou e para qual inseto.
- A lista do que está preso ao psilídeo está no `README.md`.
