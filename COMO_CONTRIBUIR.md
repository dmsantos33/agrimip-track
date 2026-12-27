# Como contribuir

O programa é distribuído sob a GNU GPL versão 3 (arquivo `LICENSE`), e toda contribuição entra sob a mesma licença. O melhor caminho é abrir uma questão (issue) descrevendo o que você quer fazer antes de mandar código.

## Relatar um erro

Diga a versão do programa (`VERSOES.md`), o comando que rodou, a mensagem de erro e, se puder, anexe o config e um trecho curto do vídeo.

## Propor mudança no código

1. Trabalhe numa cópia e rode os três testes antes de propor: `testes/teste_ponta_a_ponta.py`, `testes/teste_interface.py` e `testes/teste_treino.py`.
2. Função nova entra como chave desligada por padrão. Com a chave desligada, a saída de uma leitura tem de ser idêntica à de antes.
3. Mudança que altera a saída de uma leitura existente é versão MAIOR nova, nunca alteração de uma versão publicada.
4. Não inclua vídeo, nome de produto, de empresa ou de ensaio em código, exemplo ou documentação.

## Contribuir com um modelo para outro inseto

Um modelo é publicado como versão: a pasta que `python motor/treino.py congelar` grava, com `modelo.npz`, `config_de_partida.yaml`, `ficha.json` e as tabelas de validação. Para entrar no índice de versões, a ficha tem de estar completa, o SHA-256 tem de conferir e os critérios mínimos têm de passar (precisão fora da dobra de pelo menos 0,80; diferença de recall entre grupos de no máximo 0,10, medida nas sessões em que os grupos foram filmados juntos; marcação cega; pelo menos 4 filmagens). Quem treinou é o autor da versão e é citado por ela.
