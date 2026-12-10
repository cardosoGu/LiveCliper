# Melhorias futuras

Ideias que ficaram de fora da rodada de [cortes virais](2026-12-10-cortes-virais-design.md), para avaliar depois. Nenhuma delas está decidida.

## Transcrição: Whisper large-v3 turbo

- **Ideia:** trocar o `whisper-large-v3` do Groq pelo `whisper-large-v3-turbo`.
- **A favor:** custa menos e é mais rápido. Num ranking independente de português do Brasil, teve 6,7% de erro contra 7,9% do v3.
- **Contra:** o ranking não usou áudio de live, com jogo, música e gritaria.
- **Como testar:** transcrever a mesma live com os dois modelos e comparar os trechos dos clipes.
- **Por que ficou para depois:** a transcrição não é o que está estragando os clipes, e misturar mudanças dificulta saber o que melhorou.

## Título em faixa fixa no topo

- **Ideia:** reservar uma faixa no topo, com o vídeo um pouco menor, para o título ficar visível o clipe todo, como fazem os canais de clipes virais.
- **Por que ficou para depois:** você preferiu o visual atual (D10). Vale testar se os clipes perderem público no meio.
- **Problema relacionado:** na tela dividida, o título cobre o rosto do streamer nos primeiros 5 s.

## Dar mais peso ao histórico de aprovações ("gosto")

- **Ideia:** usar mais o que você aprova e descarta para ajustar a nota.
- **Por que ficou para depois:** só funciona com muitas aprovações acumuladas.

## Calibrar com clipes de referência

- **Ideia:** passar clipes virais conhecidos pelo avaliador para conferir se a nota bate.
- **Pré-requisito:** baixar os clipes, o que precisa da sua autorização explícita.

## Rosto maior quando só a câmera aparece

- **Ideia:** no layout só de câmera, aproximar mais o recorte para o rosto ficar maior.

## Montagem dentro do clipe

- **Ideia:** cortes internos e zoom dentro de um clipe, como em algumas edições virais.

## Checagem de rosto sem validação em quadros reais

- **Problema:** o YuNet (D6) entrou sem validação em quadros reais; com MIN_SHARE 0.01 um recorte errado ainda passa quando aparece rosto de personagem do jogo.
- **Próximo passo:** validar nos quadros reais e filtrar por tamanho/posição do rosto ou subir o limiar.
