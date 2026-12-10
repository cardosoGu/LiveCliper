# Cortes que prendem: início, fim e seleção dos clipes

**Status:** em definição. Este arquivo registra as decisões à medida que forem tomadas. O plano de ação só vem depois que todos os pontos estiverem fechados.

## Objetivo

Que cada clipe prenda quem assiste até o desfecho e faça rir. Ele precisa começar onde a história começa, terminar logo depois da reação e se sustentar sozinho para quem nunca viu a live.

## Como medir

Usamos de gabarito a live do Sherex (`qUZfE7NGjjI`), que tem momentos virais conhecidos:
- O clipe do Sherex começa quando a IA conta que achou o programa que está comendo 28 GB, e não em "O app que tira print e grava tela".
- O clipe do "streamer merda" (job 24, por volta de 11 732 s) inclui a fala da IA que provocou a discussão.
- Os momentos virais conhecidos (o Sherex e o "5963 prints só do rato") continuam entre os mais bem avaliados.
- Nenhum clipe termina no meio de uma frase nem tem mais de uns 5 s de tempo morto no fim.

Validamos rodando a live de novo depois do rebuild (um job novo) e comparando com o job 24.

## O que motivou

Problemas vistos nos jobs 23 e 24:
- **Começo cortado.** O Sherex começou sem a abertura dos 28 GB. O "streamer merda" começou sem a fala da IA.
- **Fim sem desfecho, ou com linguiça.** Primeiro o corte parava 6 s depois do pico. Agora a folga fixa de 6 s pode sobrar.
- **Janela larga demais.** O clipe do boneco do Roblox teve 2 min, com muito tempo sem nada acontecer.
- **Quem decide o corte não ouve o vídeo.** A IA de texto lê só a transcrição. O avaliador, que vê e ouve, não pode mexer no corte.
- **Nota generosa.** No job 24, 9 de 9 candidatos foram para a aprovação, com notas de 7,3 a 9,3.
- **Rosto perdido.** No #2479, o detector Haar não achou o El Gato e o clipe saiu só com a tela do jogo.

## Princípios (da pesquisa sobre clipes virais)

As fontes são guias de agências e de ferramentas, com interesse comercial. Os números delas não têm fonte independente, mas os princípios batem entre si:
- Começar o mais tarde possível que ainda faça sentido. Nunca cortar o gatilho.
- Terminar logo depois da reação, sem "deixar respirar".
- O clipe precisa fazer sentido para quem nunca viu a live. O título dá o contexto.
- Reação vale mais que lance de habilidade.
- A duração é a que a história pede. Normalmente fica entre 20 e 45 s, e passa de 1 min só se a cada momento acontecer algo novo.

Os critérios valem para qualquer streamer. O que é específico de um canal fica no cadastro de streamer, nunca no prompt geral.

## Decisões tomadas

| # | Decisão | Motivo |
|---|---|---|
| D1 | **Abertura em ordem, a partir do gatilho.** O clipe começa no gatilho da história, mesmo que a parte mais engraçada venha depois, e corta só o tempo morto antes dele. Não usamos abertura a frio (clímax primeiro). | No Sherex, a IA contando que achou o programa é engraçada e necessária; cortá-la estragou o clipe. |
| D2 | **Sem folga fixa no fim.** Sai a soma de 6 s depois do fim escolhido. O corte só termina a frase que estiver no meio e estende enquanto a risada continuar (até 6 s, só com volume alto). | Se o fim escolhido já inclui a reação, 6 s a mais é linguiça. |
| D3 | **Prompt pede o corte mais curto que tenha gatilho, desfecho e reação.** O que sai sem perder o entendimento, sai. O modo "história" (até ~2 min, em partes) fica restrito a narrativas contadas em etapas, e não a momentos que se arrastam. O limite de clipe único continua em 65 s. | Evitar casos como o do boneco do Roblox. |
| D4 | **A janela de texto da IA de texto cai de 150 s antes e 90 s depois para 90 s antes e 45 s depois do pico.** | Com o limite de 65 s, o resto não seria usado e só dá espaço para abrir demais. |
| D5 | **Passo novo: o Gemini ouve o áudio e marca o corte.** Para cada candidato, o app manda só o áudio do trecho com folga (cerca de 30 s antes e 20 s depois da janela da IA de texto). O Gemini devolve onde está o gatilho e onde a reação termina. O app ajusta esse ponto ao fim de palavra da transcrição. Se a chamada falhar, vale o corte da IA de texto. | Ele ouve a voz da IA do stream, o tom e a risada, que o texto perde. Custa cerca de 30% a mais de tokens e uma chamada a mais por candidato. O Gemini acerta tempo no nível do segundo e erra mais em vídeo longo, por isso o trecho é curto. |
| D6 | **Trocar o detector de rosto Haar pelo YuNet**, que já vem no OpenCV. Precisa ser testado nos quadros reais (com fone, câmera pequena e personagens de jogo) antes de valer. | O YuNet é mais rápido e acha mais rostos de perfil e meio cobertos. |
| D7 | **Manter o resto:** a detecção de picos (volume, chat e trecho mais revisto), o Gemini como IA de texto e de vídeo, o Groq com Whisper, o ffmpeg e o yt-dlp. Não usar ferramenta paga pronta. | O teste do Sherex mostrou que a seleção acha os momentos. As alternativas não têm teste independente em português, nem cadastro de streamer ou mesa de aprovação. |

## Em aberto

- **E1. Quantos clipes mandar por live.** As opções são:
  - **A:** nota mínima de 7, como hoje.
  - **B (recomendada):** só os N de maior nota, desde que tenham 7 ou mais. Os que ficarem de fora viram reserva e podem ser pedidos no Discord.
  - **C:** nota mínima mais alta e também um limite de N.

  Falta escolher a opção e o valor de N. O custo do Gemini é o mesmo, porque todos os candidatos são avaliados.
- **E2. Whisper large-v3 turbo.** Trocar para a versão turbo, que custa menos e tem nota um pouco melhor em português num ranking independente. Precisa ser comparado numa live nossa antes.
- **E3. Layout e enquadramento:**
  - Câmera sozinha com o rosto maior.
  - Nunca usar tela de chat ilegível.
  - Tratar a resposta da IA na tela como "tela relevante".
- **E4. Título e legenda:**
  - O título descreve a situação, para servir de contexto no primeiro quadro.
  - Hashtags sem lixo de plataforma nem o @ do canal.
  - Atribuir a fala à IA certa (Grok ou Claude).
- **E5. Calibrar a nota:** dar uma nota mais baixa a clipes sem gatilho ou sem desfecho e a frases soltas de IA. Não tem efeito sem a D5, porque o avaliador só vê o corte.
- **E6. Clipes de mais de 65 s:** se viram série ("PARTE 1/2") ou um vídeo só, já que você não quer teto de duração.

## Fora do escopo

- Baixar clipes virais de referência para calibrar. Precisa da sua autorização explícita, que ainda não foi dada.
- Montagem com zoom ou cortes internos dentro de um clipe.
