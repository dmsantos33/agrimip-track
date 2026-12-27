# AGRIMIP Track: manual de uso e de treino

Versão do programa a que este manual se refere: 6.2.0.

O AGRIMIP Track foi feito com Diaphorina citri (psilídeo-dos-citros), para insetos que se movem pouco. O que está preso a essa espécie está listado no `README.md`. Este manual explica como instalar, como filmar, como ler um vídeo, como conferir a leitura e como treinar um modelo de detecção.

Sumário

1. O que o programa faz, em uma página
2. Instalação
3. Como filmar para o programa conseguir ler
4. Leitura de um vídeo, passo a passo
5. Leitura de um ensaio inteiro: o projeto
6. Como conferir a leitura
7. O que cada número significa
8. Como treinar um modelo
9. Problemas comuns
10. Como o programa foi feito

---

## 1. O que o programa faz, em uma página

O programa lê um vídeo já gravado, de cima, de arenas fechadas com insetos e uma zona de interesse (o disco foliar). Para cada quadro analisado ele faz quatro coisas:

1. **Acha os candidatos.** Um realce de imagem destaca todo objeto pequeno e escuro. O limiar é calculado por arena e por região (fora do disco, dentro do disco), porque o contraste do inseto sobre a folha é bem menor que sobre o fundo claro.
2. **Decide quais candidatos são inseto.** Um classificador treinado olha 36 medidas de cada candidato (tamanho, forma, contraste, cor, posição e a textura do recorte em volta) e dá uma probabilidade. Sujeira, risco na placa, borda do disco e reflexo são recusados.
3. **Separa o que está parado do que é fixo.** Uma cena de referência do começo da filmagem distingue o inseto que parou (continua na leitura, como imóvel) do objeto que sempre esteve ali (sujeira, marca).
4. **Liga as detecções entre quadros** e calcula posição, deslocamento, ocupação do disco e tempo junto à parede, por arena.

O resultado sai por arena, e não por indivíduo: a identidade de cada inseto troca ao longo de uma leitura longa, e por isso o programa não promete seguir "o inseto 3" do começo ao fim.

O ponto forte do programa é o inseto parado. Rastreadores por subtração de fundo só enxergam o que se move; o inseto que para vira fundo e some. Para um inseto que passa a maior parte do tempo parado, isso apaga justamente o que se quer medir. Na comparação feita com D. citri, a subtração de fundo achou 8% dos insetos marcados e o AGRIMIP Track, 81% (`modelos/LEIA-ME.md`). O ponto fraco do programa é o inseto sobre a folha: ali ele acha cerca de 1 em cada 10.

## 2. Instalação

Precisa de Python 3.10 ou mais novo (foi desenvolvido no 3.12) e destas bibliotecas:

    pip install numpy opencv-python scipy pandas pyyaml openpyxl matplotlib

Não precisa de placa de vídeo. A leitura roda em processador comum; o que mais gasta tempo é abrir o vídeo, não a detecção.

Para conferir que está tudo certo:

    python testes/teste_ponta_a_ponta.py

O teste cria um vídeo sintético, lê e passa por todos os programas. Tem de terminar com "TUDO PASSOU". Se parar antes, a mensagem diz em qual passo.

## 3. Como filmar para o programa conseguir ler

O programa lê o que a câmera registrou. Estas recomendações vêm dos problemas que apareceram nas filmagens usadas no desenvolvimento.

- **Câmera de cima, fixa, o ensaio inteiro.** Se a câmera ou a bancada se mexem, a posição das arenas muda e a leitura perde a referência.
- **Fundo claro e uniforme** (papel branco). O inseto tem de ser mais escuro que o fundo.
- **Luz difusa.** Reflexo na tampa ou na parede da placa esconde o inseto que estiver embaixo dele e gera candidato falso. Luz direta de um lado só deixa uma parte da bancada pior que a outra.
- **Não deixe a imagem estourar.** Fundo quase branco puro com inseto cinza derruba a detecção na origem.
- **Disco foliar inteiro, verde e sem mancha.** O programa acha o disco pela cor. Folha amarelada ou com necrose atrapalha duas vezes: o disco é mal achado, e a mancha escura pode ser tomada por inseto parado.
- **Resolução.** Nas filmagens do desenvolvimento, 1 pixel valia de 0,18 a 0,46 mm e o psilídeo ocupava de cerca de 10 a 130 pixels. Abaixo disso o inseto vira um ponto sem forma e o classificador perde o que usar.
- **Mesma taxa de quadros o ensaio inteiro, sem perda de quadro.** Vídeo que perdeu quadros na gravação tem o tempo errado, e toda medida de movimento sai errada junto. Não grave a mesma câmera em dois programas ao mesmo tempo.
- **Espere a placa desembaçar.** Placa embaçada no começo da filmagem não é lida; descarte esse trecho com `--de`.
- **Não escreva no campo da câmera o que não pode aparecer.** O que estiver escrito no papel da bancada fica gravado em todo quadro.
- **Anote quantos insetos pôs em cada arena.** O programa usa esse número.

## 4. Leitura de um vídeo, passo a passo

### Passo 1: achar as arenas

    python motor/agrimip_motor.py arena video.mp4 -c motor/config_de_partida.yaml -o configs

Sai `configs/video_config.yaml`, com as arenas e os discos achados, e uma imagem `configs/video_arenas.png`. **Abra a imagem e confira**: cada arena tem de estar com o círculo em cima da parede, e cada disco com o círculo em cima da borda da folha. Se alguma estiver errada, corrija o centro e o raio dela no arquivo de config.

Em placa de 150 mm, use `-c motor/config_de_partida_placa150.yaml` no lugar do config da arena de 60 mm, e depois do comando `arena` rode

    python motor/arenas_pela_razao.py video.mp4 configs/video_config.yaml --antes motor/config_de_partida_placa150.yaml --placa-mm 150 --disco-mm 40

O comando `arena` do motor 6.3.0 erra a borda da placa grande (na sessão de testes de 20/12/2026, de 123 a 157 mm numa placa de 150 mm); este passo prende a busca da borda ao raio esperado pela razão entre os diâmetros e grava a imagem `configs/video_arenas_ajuste.png` (verde: arena ajustada; laranja: a do motor; magenta: disco). Confira a imagem do mesmo jeito. A janela faz os dois passos sozinha.

### Passo 2: preencher o que é do seu ensaio

Abra `configs/video_config.yaml` e preencha:

| Campo | O que pôr |
|---|---|
| `diametro_placa_mm` | Diâmetro interno da arena, em mm |
| `diametro_disco_mm` | Diâmetro do disco foliar, em mm (o do vazador) |
| `n_esperado` | Quantos insetos há em cada arena |
| `classificador_npz` | Caminho do arquivo do modelo de detecção |

Com `escala_automatica: true` (já vem assim no config de partida), o programa calcula sozinho quantos milímetros vale um pixel, a partir do diâmetro que você declarou. Se o diâmetro faltar, ele para e avisa, em vez de ler em pixel.

### Passo 3: ler

    python motor/agrimip_motor.py tudo video.mp4 -c configs/video_config.yaml -o leituras/rodada1/video

Opções que mais se usam:

| Opção | Para que serve |
|---|---|
| `--de 20 --ate 260` | Lê só do minuto 20 ao 260. Use o mesmo trecho em todas as filmagens que for comparar |
| `--a-cada 60 --ler 10` | Leitura por amostras: 10 minutos de cada hora. É mais rápida, e as taxas saem muito próximas das da leitura inteira |
| `--cena-inicio 10` | Minutos iniciais usados como cena de referência |
| `--threads 3` | Núcleos que este processo pode usar. Útil para ler várias filmagens ao mesmo tempo |
| `--sem-mapas` | Não gera os mapas de calor |

Na pasta de saída ficam, entre outros:

- `video_trajetorias.csv`: uma linha por detecção, com quadro, arena, posição e situação (ok, novo, perdido, fixo, descartado).
- `video_por_placa.xlsx`: a planilha principal. A aba `POR_PLACA` é a tabela por arena, calculada sobre as detecções e sem depender de identidade; é a que vai para a estatística. A aba `ACEITACAO` traz o parecer da leitura (seção 6). Há ainda uma aba com os mesmos números sob os nomes usados na literatura de rastreamento e uma aba por indivíduo, que deve ser lida com reserva porque a identidade troca.
- `video_metricas.xlsx`: as medidas detalhadas e a série no tempo.
- a pasta `mapas`: mapas de calor por arena.

### Sobre o tempo de leitura

No computador do desenvolvimento (16 núcleos lógicos), lendo quatro filmagens ao mesmo tempo, o programa processou no total cerca de 6 minutos de vídeo por minuto de relógio. Quatro filmagens de 4 horas, lidas inteiras e em paralelo, levam perto de 2 h 40 min. Impeça o computador de dormir durante a leitura.

## 5. Leitura de um ensaio inteiro: o projeto

Quando são muitas filmagens, organize num **projeto**: uma pasta com um arquivo `projeto.json`, a pasta dos configs e uma tabela das filmagens.

    meu_ensaio/
      projeto.json
      filmagens.csv
      configs/
      leituras/

`filmagens.csv` tem uma linha por filmagem:

    usar;sessao;grupo;nome;caminho
    S;1;Testemunha;video_01;D:/videos/video_01.mp4
    S;1;Grupo A;video_02;D:/videos/video_02.mp4

- `sessao` é o dia ou a ocasião da filmagem; `grupo` é o que você está comparando.
- `nome` é o nome do arquivo de vídeo sem a extensão. O config da filmagem chama `<nome>_config.yaml`.
- `usar` com N tira a filmagem das leituras sem apagar a linha.
- `modelo` (coluna opcional) é o modelo próprio da filmagem, para quando vídeos do mesmo projeto precisam ser lidos por modelos diferentes; por exemplo, cada vídeo pelo modelo que não o viu no treino. Vazia, vale o modelo do projeto. A janela só grava essa coluna quando alguma filmagem tem modelo próprio.

O formato completo do `projeto.json` está no começo de `motor/projeto.py`. Cada rodada de leitura guarda um arquivo `_rodada.json` dizendo qual projeto, quais configs e qual tabela usou, e o programa se recusa a resumir uma rodada com config de outro projeto.

## 6. Como conferir a leitura

Não use um número antes de olhar a leitura. Os quatro programas abaixo rodam sobre a pasta da rodada, sem reler o vídeo (com exceção dos dois que desenham sobre quadros).

| Programa | O que mostra | O que olhar |
|---|---|---|
| `motor/quadros_conferencia.py <rodada>` | Três quadros reais de cada filmagem com as detecções desenhadas | Conte a olho os insetos de cada arena e compare com os círculos. É a conferência mais importante |
| `motor/folha_recusados.py <rodada>` | Os recortes que o classificador recusou e os que aceitou, lado a lado | Entre os recusados não pode haver inseto evidente; entre os aceitos não pode haver sujeira |
| `motor/teto_deteccao.py <rodada>` | Quanto inseto pode estar sendo perdido, por arena | A perda que se prova (buraco de trilha) deve ser pequena e parecida entre os grupos |
| `motor/insetos_parados.py <pasta da filmagem>` | Os objetos que ficaram parados, com ficha e tabela editável | Na ficha, confira se cada "parado" é inseto mesmo |

Além desses programas, toda leitura já sai com um **parecer** na aba `ACEITACAO` da planilha por placa: passos no teto do maior salto, relação entre velocidade máxima e média, visibilidade por trilha, pareamento e detecção, cada um com o critério e o veredito. Os critérios pressupõem leitura contínua; em leitura por amostras a identidade recomeça a cada amostra e os itens de trilha reprovam sem que haja problema.

Os cortes do parecer são chaves do config (`parecer_trilhas_max`, `parecer_candidatos_max`, `parecer_teto_max_pct`, `parecer_visibilidade_min_pct`, `parecer_pareamento_min_pct`, `parecer_deteccao_min_pct`, `parecer_velocidade_razao_max` e `parecer_velocidade_amplitude_pct`). Sem elas, valem os cortes do painel original, que vêm de rastreamento com identidade: trilhas por inseto até 1,5, visibilidade por trilha de pelo menos 85%, detecção de pelo menos 80%. Num inseto pequeno que fica parado, a identidade se perde a cada poucos segundos, e esses cortes reprovam leituras usadas no desenvolvimento cujas medidas não dependem de identidade.

Por isso o config de partida traz cortes **provisórios**: cada um é o pior valor observado em 33 leituras de 4 h de *Diaphorina citri* em placa de 150 mm com disco foliar e 10 insetos por placa, arredondado para fora (trilhas por inseto até 90, candidatos por inseto até 4,5, visibilidade por trilha de pelo menos 0,7%, pareamento de pelo menos 40%, detecção de pelo menos 40%, velocidade máxima no teto acima de 120 vezes a média). O parecer passa a reprovar o que for pior do que todas elas. Isso não diz que a leitura é boa: quem diz é a conferência contra marcação à mão (seção 8). Os cortes dependem da bancada: em arena menor, ou com menos insetos por arena, pareamento e detecção caem sem que a leitura esteja pior, e o projeto pode trazer os seus próprios cortes no config. A coluna `origem` da planilha avisa quando um corte foi mudado. Mudar um corte muda só o veredito, nunca a leitura.

Três sinais de que a leitura não está boa:

1. **Detecção muito diferente entre os grupos que você compara.** Se o programa enxerga 80% dos insetos de um grupo e 50% dos do outro, a diferença entre eles pode ser da leitura, e não do ensaio.
2. **Muitos insetos detectados sobre o disco em folha manchada.** Confira no quadro se são insetos.
3. **Arena com quase nenhuma detecção.** Olhe o vídeo antes de aceitar zero.

Lembre que o olho também não vê tudo: inseto na tampa, na parede ou embaixo da borda do disco não aparece para ninguém. O teto da detecção é o que dá para ver, não o número de insetos que você pôs.

## 7. O que cada número significa

As medidas são por arena e por inseto declarado (`n_esperado`), e não por inseto seguido.

| Medida | Como é calculada |
|---|---|
| Taxa de detecção (%) | Detecções divididas por (quadros analisados x insetos declarados) |
| Insetos móveis, imóveis e não vistos por quadro | Quantos dos declarados estavam andando, parados ou fora da leitura, em média |
| Taxa de mobilidade (%) | Passos de 1 s com deslocamento igual ou maior que `limiar_movimento_mm` (1 mm no padrão), sobre o total de passos. O inseto conta como parado abaixo de `vel_imovel` (0,5 mm/s no padrão). Relate sempre os dois valores que usou |
| Velocidade média (mm/s) | Deslocamento médio por passo de 1 s, contando os parados como zero |
| Velocidade em movimento (mm/s) | Deslocamento médio só dos passos em que houve movimento |
| Permanência no disco (%) | Detecções sobre o disco, sobre o total de detecções |
| Permanência junto à parede (%) | Detecções a até 2 mm da parede |
| Distância média à parede (mm) | Média da distância das detecções à parede da arena |
| Parados | Objetos que ficaram no mesmo ponto; "morto" é o que parou fora do disco e não andou mais até o fim, por 120 minutos ou mais |

Três cuidados de interpretação:

- **A velocidade média e a velocidade em movimento respondem a perguntas diferentes** e podem diferir por 5 a 10 vezes. Relate as duas, mais a taxa de mobilidade.
- **A permanência no disco depende da taxa de detecção.** Se a detecção cai, a proporção sobre o disco pode subir sem que nenhum inseto tenha mudado de lugar.
- **Sem estímulo, o vídeo não separa morto de imóvel.** Inseto derrubado por um produto de ação rápida é efeito do produto; a contagem de "mortos" pelo vídeo é uma medida de imobilidade prolongada, não de mortalidade.

## 8. Como treinar um modelo

O modelo que acompanha o programa é de D. citri. Para outro inseto, outra arena ou outra câmera, treine o seu. O procedimento abaixo é o que foi usado no desenvolvimento.

**Situação nesta versão:** os cinco comandos de treino estão em `motor/treino.py`, e a tela Treinar da janela chama os cinco, na ordem e com trava (seção 11). Pela linha de comando:

```
python motor/treino.py quadros  <pasta do projeto>
python motor/treino.py marcar   <pasta do projeto>
python motor/treino.py extrair  <pasta do projeto>
python motor/treino.py treinar  <pasta do projeto>
python motor/treino.py congelar <pasta do projeto> <nome-da-versao>
```

`quadros` sorteia os pares de quadros e dá a cada um um código; `marcar` monta a página de marcação cega em `treino/conjunto_1/recortes/marcar.html`; `extrair` roda a detecção do motor nos quadros marcados; `treinar` valida por dobras de sessão e grava o modelo; `congelar` grava a versão em `versoes/<nome>` com a ficha. Para aprimorar um modelo existente, use `treinar --partir-de modelo.npz`. Treinar pede scikit-learn, pandas e scipy (`pip install scikit-learn pandas scipy`); ler vídeos não. A diferença de recall entre grupos é medida só nas sessões em que os grupos foram filmados juntos. O que segue descreve o método e os critérios.

### 8.1 A ideia

O classificador não aprende a achar inseto na imagem inteira. Ele aprende a responder, para cada **candidato** que o realce de imagem já achou, se aquilo é inseto ou não. Por isso o treino precisa de dois conjuntos: candidatos que são inseto e candidatos que não são (sujeira, borda do disco, reflexo, risco).

### 8.2 Passo 1: marcar a verdade de campo

1. Escolha filmagens que cubram a variação do seu ensaio: todos os grupos, todas as sessões, as duas pontas da bancada, começo e fim da gravação.
2. De cada filmagem, sorteie instantes. Em cada instante, salve **dois quadros separados por 1 segundo**. O par serve para duas coisas: decidir se algo é inseto (o que se mexeu entre os dois) e medir depois se o programa acerta quem andou.
3. Para cada arena de cada par, marque a posição de **todos os insetos visíveis**, parados ou não.
4. **Marque às cegas.** Quem marca não pode saber de que grupo é a arena. Embaralhe a ordem e esconda o nome.
5. Deixe de fora os pares escuros demais para o olho decidir.

Quanto marcar: no desenvolvimento, um conjunto com cerca de 1.100 pares de quadros e 4.500 insetos marcados sustentou o treino e a validação. Dê atenção ao inseto sobre o disco: é onde o modelo mais erra e onde costuma faltar exemplo.

### 8.3 Passo 2: extrair os candidatos

Para cada quadro marcado, roda-se a detecção do próprio motor com o classificador desligado (aceita tudo), e guarda-se cada candidato com as suas medidas e o seu recorte. Cada candidato recebe o rótulo pela distância ao inseto marcado mais próximo, um para um:

| Distância ao inseto marcado | Rótulo |
|---|---|
| Até 2 mm | Inseto |
| Entre 2 e 4 mm | Dúvida (fica fora do treino) |
| Mais de 4 mm | Não é inseto |

É importante que a extração use **o mesmo motor e o mesmo config da leitura**: o classificador tem de ser treinado exatamente no que vai ver depois.

Uma checagem que vale ouro: conte quantos insetos marcados não têm **nenhum** candidato a 2 mm. Esse é o teto de qualquer classificador. Se for alto, o problema está no realce de imagem (contraste), e treinar mais não resolve.

### 8.4 Passo 3: treinar

- Modelo: árvores de decisão em gradiente (HistGradientBoosting), com 300 árvores, taxa de aprendizado 0,06, profundidade 4, 8 folhas, mínimo de 8 amostras por folha.
- Entrada: 36 medidas por candidato, 22 do objeto (área, comprimento, espessura, alongamento, solidez, circularidade, contraste, realce, diferença para a cena, posição em relação à parede e ao disco, cor) e 14 do recorte em volta dele.
- Negativos: até 8 por inseto em cada filmagem, começando pelos mais difíceis.
- Saída: um arquivo `.npz` que o motor lê só com numpy, sem precisar da biblioteca de treino.

### 8.5 Passo 4: validar do jeito certo

**Nunca avalie o modelo nas filmagens em que ele foi treinado.** Divida as filmagens em grupos (dobras), treine em três e avalie na quarta, e rode os quatro arranjos. Duas regras:

1. **A divisão é por filmagem, e nunca por quadro.** Quadros da mesma filmagem são quase iguais; misturá-los entre treino e avaliação dá um número bonito e falso.
2. **Os grupos que você vai comparar no ensaio ficam juntos na mesma dobra.** Assim nenhum deles é avaliado com vantagem sobre o outro.

Meça, por filmagem e por zona (fundo da arena, borda do disco, disco):

- **Recall:** dos insetos marcados, quantos o programa achou a até 2 mm.
- **Precisão:** das detecções do programa, quantas tinham inseto marcado a até 2 mm.

### 8.6 Passo 5: escolher o corte

O classificador dá uma probabilidade; o **corte** é a partir de quanto se aceita. Corte baixo acha mais inseto e aceita mais sujeira; corte alto faz o contrário. O programa aceita um corte para fora do disco e outro para dentro (`classificador_corte` e `classificador_corte_disco`).

O critério usado no desenvolvimento, e que recomendamos:

1. Precisão de pelo menos 0,80 como piso.
2. Entre os cortes que passam, o de maior recall.
3. A diferença de recall entre os grupos que você compara não deve passar de 0,10. Leitura desigual entre grupos é pior que leitura fraca nos dois.
4. Confira que o programa não erra a proporção de insetos que andaram (comparando com os pares de quadros marcados).

**Decida o corte só pela verdade de campo, antes de olhar o resultado do ensaio.** Escolher o corte que dá o resultado mais bonito é o mesmo erro de escolher o teste estatístico depois de ver os dados.

### 8.7 Passo 6: congelar e dar nome

Escolhido o modelo e o corte, congele os dois e só então leia o ensaio inteiro. Dê nome ao modelo conforme `VERSOES.md` (`<espécie>-<arena>-<linha>-<número>`) e guarde junto: a data, as filmagens usadas, o recall e a precisão por zona.

### 8.8 O que esperar

Com D. citri, o inseto no fundo da arena é achado quase sempre. Sobre o disco foliar o acerto é bem menor, por duas razões somadas: parte dos insetos nem vira candidato, porque o contraste cai, e o que vira candidato é pouco distinguível da própria folha pelas medidas que o classificador usa. Isso é limite do método, declarado no `README.md`, e não se resolve só com mais treino.

### 8.9 Inseto novo: por onde começar

- `PONTOS_DE_PARTIDA.md` traz valores de partida, em milímetros, para várias pragas. Nenhum foi testado em vídeo além do de D. citri.
- O motor tem uma rotina que mede no próprio vídeo se o inseto é escuro ou claro, o tamanho típico dele e o limiar de contraste (`calibrar_deteccao`). Nesta versão ela ainda não tem comando próprio na linha de comando; entra junto com a interface.
- Em qualquer caso, declare o número de insetos por arena: sem ele a calibração automática não é confiável.

## 9. Problemas comuns

Os problemas conhecidos do motor 6.3.0 e do pacote, com o efeito medido e o que fazer em cada um, estão em `PROBLEMAS_CONHECIDOS.md`.

| O que acontece | Causa provável | O que fazer |
|---|---|---|
| "escala_automatica está ligada... diâmetro não foi preenchido" | Faltou o diâmetro no config | Preencha `diametro_placa_mm` e `diametro_disco_mm` |
| Aviso de que o modelo não foi achado e a leitura segue pelo critério de área | Caminho errado em `classificador_npz` | Corrija o caminho. **Não use essa leitura**: sem o modelo ela é bem pior |
| Inseto parado some da leitura | Cena de referência desligada, ou trecho começando dentro dos minutos da cena | Use `cena_inicio_min: 10` e comece a leitura depois do minuto 10 |
| Disco não é achado | Folha amarelada, escura ou muito pequena | Marque o disco à mão no config (centro e raio) |
| Vídeo não abre e o caminho tem acento | Limitação do leitor de vídeo no Windows | Ponha o vídeo numa pasta sem acento no nome |
| Leitura parou no meio | O computador dormiu | Desative a suspensão durante a leitura |
| Velocidades absurdas num dia só | Vídeo gravado com perda de quadros | Confira se a duração do arquivo bate com o tempo real da gravação |
| Detecção muito menor numa ponta da bancada | Luz desigual, reflexo | Corrija na filmagem; na leitura, registre como limitação |

## 10. Como o programa foi feito

O AGRIMIP Track foi desenvolvido no Grupo AGRIMIP (FCA/UNESP, Botucatu) por Daniel Santos, durante o doutorado.

O código foi escrito com o **Claude**, modelo de inteligência artificial da Anthropic, em sessões de trabalho conduzidas pelo autor. Coube ao autor definir o que o programa devia fazer, montar e filmar os ensaios, marcar os insetos à mão para a verdade de campo, rodar as leituras e os treinos no próprio computador, conferir os resultados e tomar as decisões de método. Coube ao Claude escrever e revisar o código, propor alternativas, apontar riscos e redigir a documentação, incluindo este manual.

O Claude não é autor do programa nem de publicações derivadas dele. A responsabilidade pelo programa, pelas leituras e pelas conclusões é das pessoas que assinam o trabalho.

## 11. A janela (interface 0.6.0)

Tudo o que as seções anteriores fazem pela linha de comando pode ser feito pela janela. Ela não tem algoritmo próprio: monta o projeto e o config de cada filmagem e chama o motor. Cada ação mostra, no registro de baixo, a linha de comando equivalente, e o botão "Copiar o último comando" a leva para a área de transferência.

Para abrir: dois cliques em `AGRIMIP_Track.bat`, ou `python interface/agrimip_track.py`. Além das bibliotecas do motor, a janela usa Pillow e openpyxl (`pip install pillow openpyxl`). O idioma (português ou inglês) troca no menu.

O menu da esquerda traz os passos na ordem do trabalho:

| Passo | O que se faz nele |
|---|---|
| 1. Projeto | Diâmetros, insetos por arena, arenas por vídeo, trecho de leitura, ponto de partida (automático pelo diâmetro da placa: de 100 mm para cima, o config da placa de 150 mm; o registro diz qual está em uso), cortes do classificador (vazio usa os do config) e modelo de detecção (pelo botão Procurar ou pela lista dos modelos encontrados). Embaixo, a lista "O que falta para ler" diz em que passo resolver cada pendência; dois cliques levam ao passo |
| 2. Vídeos | A tabela das filmagens, com grupo, sessão, papel e modelo de cada uma (o botão "Definir modelo..." dá a uma filmagem um modelo próprio; "Modelo do projeto" desfaz; "Definir papel..." diz se ela é de treino, de teste ou de leitura). A coluna Situação diz o que falta para cada filmagem poder ser lida |
| 3. Arenas | Detecção automática das arenas e dos discos em dois passos (o comando arena do motor e o ajuste da borda da placa pela razão entre os diâmetros declarados, com a imagem `configs/<filmagem>_arenas_ajuste.png` para conferir) e ajuste com o mouse sobre um quadro do vídeo: arrastar pelo meio move, pela borda muda o tamanho. "Copiar para a sessão" salva as arenas da filmagem aberta e as grava nas outras filmagens da mesma sessão que tenham o mesmo tamanho de imagem |
| 4. Treinar | Os cinco passos do treino (seção 8), cada um liberado só depois do anterior: sortear os quadros, marcar às cegas, extrair os candidatos, treinar e validar, congelar a versão. Mostra a validação fora da dobra por corte e o corte sugerido |
| 5. Testar | Lê 10 minutos de uma filmagem de teste (ou sem papel) numa rodada separada, para conferir antes da leitura longa. Começa depois dos minutos da cena inicial, que o motor usa como referência do que está parado |
| 6. Ler | Nome da rodada, trecho, leitura por amostras, processos, e a leitura das filmagens de leitura (ou sem papel). Depois de cada filmagem, calcula as medidas por hora (`<filmagem>_por_placa_janelas.xlsx`, janelas de `janela_min` minutos). As opções voltam vazias ao abrir outro projeto |
| 7. Conferir | Parecer da leitura, com os insetos não localizados como número próprio na última linha, teto de detecção, quadros de conferência, folha de recusados, insetos parados (a ficha com imagem sai porque a janela grava o caminho do vídeo no config), vídeo de conferência e Série completa (a série temporal inteira em CSV compactado; a aba `serie_temporal` do Excel do motor para em 1.000.000 de linhas) |
| 8. Medições | Abre na última rodada que não é teste. Todas as arenas de uma rodada numa tabela só (a linha total de cada arena e, quando calculadas, as linhas por hora), com sessão e grupo de cada filmagem. As medidas vêm em quatro grupos que se marcam ou desmarcam: deslocamento, parada, disco e parede, qualidade da leitura. Os valores do motor são os da planilha por placa, sem recálculo; seis colunas são calculadas pela janela a partir deles (abaixo) |
| 9. Exportar | Grava `<rodada>_medicoes.xlsx` na pasta da rodada (uma aba, uma linha por arena, com as medidas dos grupos marcados em Medições) e lista os arquivos de cada filmagem; dois cliques abrem |
| Comandos | Os nove comandos do motor, com todas as opções |

**O papel do vídeo.** Cada filmagem pode ter um papel: treino, teste ou leitura. O papel decide em que tela ela aparece: a de treino só em Treinar, a de teste só em Testar, a de leitura só em Ler. Assim um vídeo de teste nunca entra no treino. Filmagem sem papel aparece nas três telas, como nas versões anteriores, e a coluna `papel` só é gravada em `filmagens.csv` quando alguma filmagem tem papel. Quando há papel, a janela grava ao lado do `projeto.json` os arquivos `projeto_treino.json` e `filmagens_treino.csv`, só com as filmagens de treino, e é esse projeto que o `treino.py` recebe; o `projeto.json` não muda.

**O treino pela janela.** O conjunto de treino fica em `treino/<conjunto>` na pasta do projeto, igual à linha de comando. O passo 2 monta a página de marcação e a abre no navegador; a página mostra só o código de cada par, sem o nome da filmagem nem o grupo. Depois de marcar, baixe o `marcacao.csv` na página e use "Trazer o marcacao.csv..." para guardá-lo no conjunto: só então o passo 3 é liberado. O passo 5 pede o nome da versão; os critérios mínimos são os do `treino.py`, e a versão que não passa só é guardada se a opção de rascunho estiver marcada. A versão congelada aparece na lista de modelos do passo Projeto. O botão "Rodar 3, 4 e 5 em seguida" põe os três últimos passos numa fila só e para na primeira falha; ele pede a marcação já trazida e o nome da versão.

**As seis colunas calculadas pela janela.** Saem das colunas do motor, por arena, e têm o cálculo em `interface/nucleo.py` (função `colunas_derivadas`):

| Coluna | Como é calculada |
|---|---|
| `nao_localizados_por_quadro` | insetos declarados menos insetos detectados por quadro, nunca abaixo de zero |
| `nao_localizados_pct` | o mesmo, em % dos declarados |
| `disco_limite_inferior` | insetos vistos sobre o disco, por quadro (igual a `insetos_em_disco_media`) |
| `disco_limite_superior` | insetos declarados menos os vistos fora do disco, por quadro |
| `disco_limite_inferior_pct` e `disco_limite_superior_pct` | os dois limites em % dos declarados |

Os dois limites cercam a ocupação real do disco: o inferior conta só quem a leitura viu sobre a folha, onde a detecção é fraca; o superior supõe que todo inseto não localizado estava sobre ela. O número de declarados é o do projeto: a janela não sabe de inseto morto, que escapou ou que foi reposto, e nesses casos o limite superior fica alto demais.

Onde guardar os modelos para aparecerem na lista do passo Projeto:

| Pasta | Para quê |
|---|---|
| `modelos` do aplicativo | Modelos publicados junto com o programa |
| `_local/modelos` do aplicativo | Modelos seus que não vão para o repositório (a pasta `_local` está no `.gitignore`) |
| `modelos` do projeto | Modelos daquele ensaio |
| `versoes` do projeto | Versões congeladas por `treino.py congelar` |

A lista só mostra o que achou; quem escolhe o modelo é você, e a escolha vale depois de salvar o projeto. O botão "Atualizar lista" relê as pastas.

Cinco travas da janela:

- filmagem com pendência (sem arenas, sem diâmetro, número de arenas diferente do declarado) não entra na leitura, e a janela diz por quê;
- sem modelo de detecção a leitura só sai se você marcar "Ler sem classificador". Pela linha de comando, o motor avisa e segue pelo critério de área; a janela exige a escolha explícita;
- duas filmagens com o mesmo nome de arquivo não entram na mesma tabela;
- filmagem com papel de teste ou de leitura não entra no treino;
- cada passo do treino só roda depois do anterior.

A janela foi conferida por teste automático (`testes/teste_interface.py`, 125 verificações), que roda o projeto, as arenas, a leitura, a conferência, o papel do vídeo, as medições e os dois primeiros passos do treino pelos mesmos caminhos dos botões. Esse teste não abre a janela de verdade: aparência e comportamento do mouse só se conferem abrindo o programa.
