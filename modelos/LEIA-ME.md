# Modelos de detecção publicados com o AGRIMIP Track

Dois modelos de *Diaphorina citri* adulta, linha `clf` (candidatos por realce de imagem mais classificador). São os modelos usados nas leituras do doutorado do autor. Nome: `<espécie>-<arena>-<linha>-<número>`.

| Arquivo | Cena em que foi treinado | Corte usado |
|---|---|---|
| `dcitri-placa150-clf-1.npz` | Placa de 150 mm, disco foliar de 40 mm, 10 insetos por placa | 0,50 |
| `dcitri-arena60-clf-1-dobra0.npz` a `-dobra3.npz` | Arena de 60 mm, disco foliar de 24 mm, 5 insetos por arena | 0,40 na arena e 0,20 dentro do disco |

Os dois usam o mesmo código e as mesmas 36 medidas. Mudam as árvores e os dados de treino. Um modelo vale para a cena em que foi treinado: outra arena, outra câmera, outra luz ou outro inseto pedem conferência a olho (`motor/quadros_conferencia.py`) e, quase sempre, treino novo (`MANUAL.md`, seção 8).

## Resumo: onde o programa lê bem e onde não lê

Medido no modelo da arena de 60 mm, contra marcação cega quadro a quadro (os números completos estão mais abaixo).

| Zona da arena | Parte dos insetos marcados | Recall | Precisão | Leitura |
|---|---|---|---|---|
| Fundo da arena (fora do disco) | 65% a 76% | 0,90 a 0,93 | 0,96 a 0,97 | **Boa**, e parecida entre os grupos |
| Borda do disco | 15% a 20% | 0,62 a 0,63 | 0,80 a 0,82 | Mediana, e desigual entre os grupos |
| Sobre o disco foliar | 9% a 15% | 0,09 a 0,15 | 0,34 a 0,39 | **Fraca** |

- **O que o programa sustenta:** posição, atividade e imobilidade dos insetos que estão fora do disco foliar, inclusive os parados.
- **O que ele não sustenta:** medida tirada da detecção direta sobre a folha (ocupação do disco, permanência no disco). Ela sai subestimada.
- **Frente à abordagem por subtração de fundo**, comum nos rastreadores gratuitos, na mesma marcação: recall de 0,81 contra 0,08. O ganho vem do inseto parado.

## Qual arquivo usar

- Placa grande, perto de 150 mm: `dcitri-placa150-clf-1.npz`, com `classificador_corte: 0.5` e os demais valores de `motor/config_de_partida_placa150.yaml` (a janela escolhe esse config sozinha quando a placa declarada tem 100 mm ou mais). Com o config da arena de 60 mm, este modelo perde detecção: na sessão de testes de 20/12/2026, a mesma filmagem de 150 mm, com as mesmas arenas, teve 74,9% dos insetos declarados detectados contra 86,5% com o config da placa de 150 mm.
- Arena pequena, perto de 60 mm: qualquer uma das quatro dobras, com os cortes do `motor/config_de_partida.yaml` (0,40 e 0,20). Na dúvida, use a `dobra0`.

As quatro dobras existem porque o modelo foi validado em quatro partes: cada arquivo foi treinado sem os dias de filmagem de uma parte, e cada vídeo do doutorado foi lido pelo arquivo que não treinou com o dia dele. Para vídeo novo, as quatro servem do mesmo jeito.

## Cartão dos modelos

No formato proposto por Mitchell et al. (2019, *Model cards for model reporting*, https://doi.org/10.1145/3287560.3287596).

| Item | `dcitri-placa150-clf-1` | `dcitri-arena60-clf-1` (quatro dobras) |
|---|---|---|
| O que faz | Separa candidato a inseto de não inseto (classificador de blob sobre 36 medidas), depois do realce de imagem do motor | O mesmo |
| Uso pretendido | Ler vídeos de *D. citri* adulta em placa de Petri de cerca de 150 mm, disco foliar de 40 mm, 10 insetos por placa, câmera de cima | O mesmo, em arena de cerca de 60 mm, disco de 24 mm, 5 insetos por arena |
| Fora do escopo | Outro inseto, outro estágio, outra câmera, outra luz, outro tamanho de arena, fundo sem disco foliar, filmagem de lado | O mesmo |
| Dados de treino | Filmagens do doutorado do autor (laboratório do Grupo AGRIMIP, FCA/UNESP, Botucatu) | 32 filmagens do doutorado, divididas em quatro dobras por dia de filmagem |
| Avaliação | Sem marcação cega quadro a quadro. Na leitura de quatro filmagens inteiras (sessão de testes de 20/12/2026), a detecção por placa ficou na mesma faixa de uma leitura anterior das mesmas filmagens, o que mostra que a leitura se repete, não que está certa | Marcação cega quadro a quadro, por zona e por grupo (tabelas abaixo) |
| Ponto fraco conhecido | Inseto sobre o disco foliar (não medido neste modelo) | Inseto sobre o disco foliar: recall de 0,09 a 0,15 |
| Corte | 0,50 | 0,40 na arena e 0,20 no disco |

**Estes modelos são ponto de partida.** Em cena diferente da descrita, a precisão e o recall não são conhecidos até você medir com marcação a mão da sua cena (`MANUAL.md`, seção 8.5). Se ficarem baixos, treine um modelo com os seus vídeos; o treino pela janela parte do mesmo código e das mesmas medidas.

## Validação do modelo da arena de 60 mm

Treino: marcação cega quadro a quadro em 32 filmagens, dividida em quatro dobras por dia de filmagem. Os números abaixo são fora da dobra (cada filmagem pontuada pelo arquivo que não treinou com o dia dela) e medem a detecção quadro a quadro, antes do rastreador. Acerto é candidato aceito a até 2 mm de um inseto marcado.

Nas 32 filmagens, com corte único de 0,40: recall 0,73 e precisão 0,90.

Validação por zona, num subconjunto com dois grupos filmados juntos (Testemunha e um grupo tratado), com os cortes de leitura (0,40 e 0,20 no disco). Duas marcações independentes: a primeira com 14 filmagens e 1.736 insetos, a segunda com 10 filmagens e 1.784 insetos.

| Marcação | Zona | Insetos | Teto de detecção | Recall | Precisão |
|---|---|---|---|---|---|
| Primeira | todas | 1.736 | 0,893 | 0,812 | 0,920 |
| Primeira | fundo da arena | 1.322 | 0,967 | 0,927 | 0,966 |
| Primeira | borda do disco | 257 | 0,755 | 0,626 | 0,819 |
| Primeira | disco foliar | 157 | 0,497 | 0,146 | 0,343 |
| Segunda | todas | 1.784 | 0,853 | 0,721 | 0,901 |
| Segunda | fundo da arena | 1.154 | 0,964 | 0,899 | 0,956 |
| Segunda | borda do disco | 362 | 0,760 | 0,622 | 0,797 |
| Segunda | disco foliar | 268 | 0,500 | 0,093 | 0,390 |

O teto de detecção é a fração dos insetos marcados que chegou a virar candidato. O que não vira candidato, nenhum corte recupera.

Por grupo:

| Marcação | Zona | Recall Testemunha | Recall grupo tratado | Precisão Testemunha | Precisão grupo tratado |
|---|---|---|---|---|---|
| Primeira | todas | 0,780 | 0,838 | 0,893 | 0,942 |
| Primeira | fundo da arena | 0,923 | 0,931 | 0,951 | 0,979 |
| Primeira | borda do disco | 0,480 | 0,717 | 0,716 | 0,873 |
| Primeira | disco foliar | 0,159 | 0,130 | 0,359 | 0,321 |
| Segunda | todas | 0,646 | 0,771 | 0,856 | 0,927 |
| Segunda | fundo da arena | 0,866 | 0,918 | 0,932 | 0,971 |
| Segunda | borda do disco | 0,493 | 0,697 | 0,694 | 0,850 |
| Segunda | disco foliar | 0,114 | 0,070 | 0,444 | 0,304 |

Como ler estes números:

1. **Fundo da arena:** leitura boa e parecida nos dois grupos. É onde está a maior parte dos insetos (65% a 76% dos marcados). Sustenta medidas de atividade e de imobilidade fora do disco.
2. **Borda do disco:** leitura mediana e desigual entre os grupos.
3. **Disco foliar:** o modelo acha de 9% a 15% dos insetos que estão sobre a folha, e de cada 10 detecções que põe no disco, 3 a 4 são inseto marcado. Medida tirada da detecção direta sobre o disco não tem sustentação nesta validação.
4. A diferença de recall entre os grupos na segunda marcação (0,125) passa do limite de 0,10 que o `COMO_CONTRIBUIR.md` pede para um modelo novo. Ela vem da borda e do disco; no fundo da arena é de 0,05.
5. Tudo isto é antes do rastreador. O efeito do rastreador sobre as detecções falsas do disco não foi medido.

## Comparação com a abordagem por subtração de fundo

Muitos rastreadores gratuitos separam o animal do fundo pelo movimento. A documentação que acompanha o ToxTrac (Rodriguez et al., 2018, Methods in Ecology and Evolution, 9(3), 460 a 464, DOI 10.1111/2041-210X.12874) avisa que a subtração de fundo dele só serve quando os animais não ficam parados. O psilídeo passa a maior parte do tempo parado.

Para medir o tamanho dessa perda, a mesma abordagem (fundo por mistura de gaussianas, filtro de Kalman e pareamento húngaro) foi refeita em Python e avaliada contra a mesma marcação cega. **O programa ToxTrac não foi rodado**: os números abaixo são da abordagem, não do programa.

Nas mesmas 14 filmagens e nos mesmos 1.736 insetos da primeira marcação:

| Zona | Insetos | Recall do AGRIMIP Track | Recall da subtração de fundo |
|---|---|---|---|
| todas | 1.736 | 0,812 | 0,079 |
| fundo da arena | 1.322 | 0,927 | 0,101 |
| borda do disco | 257 | 0,626 | 0,016 |
| disco foliar | 157 | 0,146 | 0,000 |

- Precisão geral: 0,92 no AGRIMIP Track e 0,82 na subtração de fundo. O que a subtração de fundo detecta costuma ser inseto; ela só detecta pouco.
- Nas 32 filmagens do treino (4.534 insetos), a subtração de fundo teve recall 0,13 e precisão 0,88, contra 0,73 e 0,90 do AGRIMIP Track. Por filmagem, o recall dela foi de 0,00 a 0,37 (mediana 0,08), e em três filmagens não houve nenhuma detecção nos quadros marcados.
- Sobre o disco foliar as duas falham. A fraqueza no disco não é resolvida por nenhuma das duas.

Limites desta comparação: é uma reimplementação com um ajuste só, sem a busca de parâmetros que um usuário experiente faria; o número do AGRIMIP Track é o da detecção quadro a quadro antes do rastreador, e o da subtração de fundo é o da leitura completa dela; vale para esta cena (arena pequena, inseto parado a maior parte do tempo, disco foliar).

## Validação do modelo da placa de 150 mm

Treino: 640 recortes rotulados a olho (386 com inseto), tirados de 40 filmagens em faixas da placa, mais candidatos negativos automáticos. **Este modelo não tem marcação cega quadro a quadro.** Por isso não há recall real por zona, nem teto de detecção, nem comparação entre grupos.

O que existe é uma validação cruzada por filmagem (5 partes) de um modelo treinado com a mesma receita do `motor/treino.py` nos mesmos 640 recortes, com corte 0,50 e cada recorte pesado pelo tamanho da faixa de onde saiu. Ela indica o que esperar, mas não é a validação do arquivo publicado, que usou todos os recortes no treino.

| Zona | Recortes | Com inseto | Recall | Precisão |
|---|---|---|---|---|
| todas | 640 | 386 | 0,92 | 0,93 |
| chão da placa | 256 | 171 | 0,96 | 0,94 |
| parede da placa | 192 | 126 | 0,89 | 0,97 |
| miolo do disco | 128 | 75 | 0,69 | 0,79 |
| borda do disco | 64 | 14 | 0,50 | 0,50 |

A borda do disco tem só 14 recortes com inseto: o número serve de alerta, não de medida.

## Um modelo lendo a cena do outro

Medido para saber se os dois são trocáveis. Não são.

- O modelo da placa de 150 mm, lendo a arena de 60 mm: recall 0,75 e precisão 0,90 na primeira marcação (contra 0,81 e 0,93 do modelo próprio), 0,62 e 0,88 na segunda (contra 0,72 e 0,92). Na borda do disco, recall de 0,28 a 0,29 contra 0,62 a 0,63.
- O modelo da arena de 60 mm, nos 640 recortes da placa de 150 mm: recall 0,89 e precisão 0,93, com perda junto à parede (recall 0,79).

## Conferência dos arquivos (SHA-256)

    d8209f90c826d553e883b52a7af4490da440676434873f7a58a2788f0dc4e704  dcitri-placa150-clf-1.npz
    9fb969de3d394679b45fe6740815d200f205fb25df5a447ddddb9d4e3e3ba548  dcitri-arena60-clf-1-dobra0.npz
    1f6f3739388ba4bcc11d55305c62a65bc91e3f1caec3601a3ca9df4c8e09cd46  dcitri-arena60-clf-1-dobra1.npz
    f0ed3a518c147ab0f14257aa79c0279c262a4a85acd8d3e473d51f42baba74e6  dcitri-arena60-clf-1-dobra2.npz
    07836cec6993b9ccd6c79e8d0f41f10dc23fe4f81a9d438e8c86b39c2f9e421c  dcitri-arena60-clf-1-dobra3.npz

Os vídeos e as marcações usados no treino não fazem parte do repositório. Estes modelos foram treinados antes do comando `treino.py congelar` existir e por isso não têm a pasta de versão completa (`ficha.json` e tabelas); este arquivo faz o papel da ficha.
