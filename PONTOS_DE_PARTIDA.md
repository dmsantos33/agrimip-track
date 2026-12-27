# Pontos de partida para outros insetos (não validados)

O AGRIMIP Track foi feito e conferido com Diaphorina citri. Esta tabela reúne valores de partida para quem for criar uma versão para outra praga. **Nenhuma linha além da primeira foi testada em vídeo.** Para D. citri há dois configs prontos: `motor/config_de_partida.yaml` (arena de 60 mm) e `motor/config_de_partida_placa150.yaml` (placa de 150 mm); a tabela abaixo usa os da arena de 60 mm.

De onde vêm os números: o comprimento e a cor são da literatura de cada espécie; largura, área projetada, tamanho do realce e saltos são **derivados por regra** (área de elipse; realce de 1,2 vez o comprimento; área mínima de 0,5 vez e máxima de 2,5 vezes a área projetada, para acomodar postura, muda e dois insetos em contato). O maior passo (`dist_max`) é por amostra, a 5 amostras por segundo. Confira tudo com o primeiro vídeo do seu inseto.

| praga / estágio | compr. (mm) | larg. est. (mm) | área proj. est. (mm2) | area_min / max (mm2) | kernel (mm) | dist_max (mm) | desloc_min (mm) | inseto_escuro | método | placa / escala | atenção |
|---|---|---|---|---|---|---|---|---|---|---|---|
| D. citri adulto (referência) | 2,7 a 3,3 | ~1,0 | 1,85 a 2,4 (medido 1,85 a 2,01) | 0,775 / 7,75; no config de partida atual, 1,0 / 25,0 | 3,74 | 5,0 (testar 1,5 a 2,0) | 0,295 | sim | blackhat | 60 mm, 0,2 | postura 30 a 45 graus; salto; cópula; estase |
| D. citri ninfa 4º e 5º ínstar | 1,0 a 1,6 | 0,7 a 1,0 | 0,55 a 1,3 | 0,4 / 3,0 | 2,0 | 1,0 | 0,2 | sim (amarelo-alaranjada: melhor sobre folha) | blackhat ou cor | 60 mm, 0,08 preferível | filamentos cerosos como falso positivo |
| Dalbulus maidis adulto | 3,7 a 4,3 | ~1,2 | ~3,8 | 1,5 / 10 | 5,0 | 5,0 | 0,3 | **não** (pálido) | tophat sobre folha; cor sobre papel | 60 mm, 0,2 | manchas cefálicas viram 2 blobs: fechar antes do CCL; salta |
| E. heros adulto | 11 | ~6 | ~52 | 25 / 130 | 13 (65 px) ou método fundo | 5,0 | 0,5 | sim | **fundo** congelado por placa | 90 a 150 mm, 0,2; 2 a 3 por placa | contato contínuo: watershed; voa, sobe na tampa |
| N. viridula adulto | 12 a 13 | ~7 | ~70 | 35 / 175 | 15 ou fundo | 5,0 | 0,5 | sim sobre papel; **fraco sobre folha** (verde) | fundo | 90 a 150 mm | idem; cor a* separa do verde da folha |
| Diceraeus spp. adulto | 7 a 10 | ~4,5 | 25 a 35 | 12 / 90 | 10 ou fundo | 5,0 | 0,5 | sim (dorso) | fundo | 90 mm | ventre verde ao virar |
| percevejo ninfa 3º a 5º | 3 a 8 | 2 a 5 | 5 a 30 | 2,5 / 75 | 6 a 10 | 3,0 | 0,3 | sim | blackhat até 5 mm, fundo acima | 60 a 90 mm | agregação até o 3º ínstar |
| S. frugiperda L1 (neonata) | 1,7 | ~0,3 | ~0,4 | 0,2 / 1,5 | 2,0 | 1,0 | 0,15 | sim (cabeça preta) | blackhat | **0,08 mm/px** obrigatório | 9 px a 0,2: não rastrear nessa escala; seda |
| S. frugiperda L3 | 6,4 | ~1,2 | ~6 | 3 / 15 | 8 | 1,5 | 0,3 | sim | blackhat | 60 mm, 0,2 | deforma (área e casco convexo, não alongamento); canibalismo (n dinâmico) |
| S. frugiperda L5 a L6 | 17 a 34 | 3 a 4,5 | 40 a 120 | 20 / 300 | fundo | 2,0 | 0,5 | sim | fundo | 90 a 150 mm | 1 a 2 por arena |
| H. armigera L1 | 2,1 | ~0,35 | ~0,6 | 0,3 / 2,0 | 2,5 | 1,0 | 0,15 | sim | blackhat | 0,08 mm/px | idem neonata |
| H. armigera L3 | 9,7 | ~1,6 | ~12 | 6 / 30 | 12 | 1,5 | 0,3 | sim | blackhat ou fundo | 60 a 90 mm | canibalismo |
| C. includens / R. nu larva (mede-palmo) | até 30 | ~3 | até 70 | 10 / 180 | fundo | 2,0 | 0,5 | **fraco** (verde sobre folha; bom sobre papel) | fundo; cor a* sobre folha | 90 mm | anda em arco: comprimento aparente cai pela metade no ciclo |
| D. saccharalis larva | até 30 | ~3 | até 70 | 10 / 180 | fundo | 2,0 | 0,5 | **não** (branca) sobre papel; sim sobre folha escura | tophat/fundo | 90 mm | broqueia e some; janela curta |
| A. gemmatalis larva | n. loc. | n. loc. | n. loc. | como Plusiinae | fundo | 2,0 | 0,5 | verde: fraco sobre folha | fundo | 90 mm | muito ativa de dia |
| B. tabaci adulto | 0,82 a 0,96 | ~0,4 | ~0,3 | 0,15 / 1,0 | 1,2 | 3,0 | 0,1 | **não** (branca) | tophat sobre folha ou fundo escuro | **0,08 mm/px**, 2 a 3 arenas por quadro | 4 a 5 px hoje: inviável a 0,2; voa |
| tripes adulto (Frankliniella, Thrips) | 1,0 a 1,8 | ~0,25 | 0,2 a 0,35 | 0,1 / 1,0 | 1,5 | 2,0 | 0,1 (piso 0,5 mm/s = 0,1 mm/amostra) | F. schultzei sim; F. occidentalis e T. tabaci fracos (amarelo) | blackhat a 0,08 | **0,08 mm/px**; microplaca 96 poços com meio-discos (Thoen) | fragmenta em 2 blobs; voa |
| Tuta absoluta L4 | 7,5 | ~1,2 | ~7 | 3,5 / 18 | 9 | 1,5 | 0,3 | sim (esverdeada a rosa sobre papel) | blackhat | 60 mm, 0,2 | interna: só pré-mina |
| Tuta absoluta adulto | ~7 (asa 4,2 a 5) | ~1,5 | ~8 | 4 / 20 | 9 | 5,0 | 0,3 | sim | blackhat | 60 mm, 0,2, **infravermelho** | noturno, voa |
| N. elegantalis L1 | ~0,8 | ~0,15 | ~0,1 | 0,05 / 0,4 | 1,0 | 1,0 | 0,1 | não (branca a rosa) | tophat a 0,08 | 0,08 mm/px | penetra o fruto em até 2 h |

## Como ler a tabela

- **inseto_escuro "não":** o inseto é mais claro que o fundo. O realce tem de ser o inverso (objeto claro), ou a detecção por cor.
- **método "fundo":** para inseto grande, o realce de objeto pequeno deixa de funcionar e a detecção passa a ser por diferença para uma imagem da arena sem o inseto.
- **0,08 mm por pixel:** inseto com menos de 1 mm precisa de muito mais resolução que a usada com o psilídeo (0,18 a 0,46 mm por pixel). Na escala do psilídeo ele ocupa 4 a 9 pixels e não dá para rastrear.
- **Dois regimes:** até cerca de 5 mm de comprimento vale o caminho do psilídeo (realce mais classificador); acima disso mudam o método de detecção, o tamanho da arena e o número de insetos por arena.

## O que a experiência com o psilídeo ensina para qualquer inseto

1. Trabalhe em milímetros. Em pixel os valores mudam a cada câmera.
2. Declare quantos insetos há em cada arena. Sem esse número, nenhuma calibração automática é confiável: a contagem cai de forma contínua com o limiar, sem patamar, porque o inseto sobre a folha tem contraste muito menor que o inseto sobre o fundo claro.
3. Confira a leitura sobre a zona de interesse em separado. É onde o contraste é pior e onde o resultado do ensaio costuma estar.
4. Marque verdade de campo às cegas antes de confiar em qualquer número (ver `MANUAL.md`, seção 8).
5. Afrouxar o corte do classificador acha mais insetos, mas tem custo: com o psilídeo, cortes abaixo de 0,40 fizeram o programa subestimar a proporção de insetos em movimento. Escolha o corte pela validação, não pelo número de detecções.
