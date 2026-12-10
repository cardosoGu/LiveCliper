# Cortes que prendem: início, fim e seleção dos clipes

**Status:** decisões fechadas, aguardando sua revisão. Depois dela vem o plano de ação.

## Objetivo

Que cada clipe prenda quem assiste até o desfecho e faça rir. Ele precisa começar onde a história começa, terminar logo depois da reação e se sustentar sozinho para quem nunca viu a live.

## Como medir

Usamos de gabarito a live do Sherex (`qUZfE7NGjjI`), que tem momentos virais conhecidos:
- O clipe do Sherex começa quando a IA conta que achou o programa que está comendo 28 GB, e não em "O app que tira print e grava tela".
- O clipe do "streamer merda" (job 24, por volta de 11 732 s) inclui a fala da IA que provocou a discussão.
- Os momentos virais conhecidos (o Sherex e o "5963 prints só do rato") ficam entre os 5 enviados para a aprovação (D8).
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
- O clipe precisa fazer sentido para quem nunca viu a live. Texto na tela ajuda a dar contexto (aqui o título continua como hoje, D10 e D11).
- Reação vale mais que lance de habilidade.
- A duração é a que a história pede. Normalmente fica entre 20 e 45 s, e passa de 1 min só se a cada momento acontecer algo novo.

Os critérios valem para qualquer streamer. O que é específico de um canal fica no cadastro de streamer, nunca no prompt geral.

## Decisões tomadas

| # | Decisão | Motivo |
|---|---|---|
| D1 | **Abertura em ordem, a partir do gatilho.** O clipe começa no gatilho da história, mesmo que a parte mais engraçada venha depois, e corta só o tempo morto antes dele. Não usamos abertura a frio (clímax primeiro). | No Sherex, a IA contando que achou o programa é engraçada e necessária; cortá-la estragou o clipe. |
| D2 | **Sem folga fixa no fim.** Sai a soma de 6 s depois do fim escolhido. O corte só termina a frase que estiver no meio e estende enquanto a risada continuar (até 6 s, só com volume alto). | Se o fim escolhido já inclui a reação, 6 s a mais é linguiça. |
| D3 | **Prompt pede o corte mais curto que tenha gatilho, desfecho e reação.** O que sai sem perder o entendimento, sai. O modo "história" (até ~2 min, em partes) fica restrito a narrativas contadas em etapas, e não a momentos que se arrastam. O teto de um vídeo só está na D9. | Evitar casos como o do boneco do Roblox. |
| D4 | **A janela de texto da IA de texto cai de 150 s antes e 90 s depois para 90 s antes e 45 s depois do pico.** | Com o teto de 60 s (D9), o resto não seria usado e só dá espaço para abrir demais. |
| D5 | **Passo novo: o Gemini ouve o áudio e marca o corte.** Para cada candidato, o app manda só o áudio do trecho com folga (cerca de 30 s antes e 20 s depois da janela da IA de texto). O Gemini devolve onde está o gatilho e onde a reação termina. O app ajusta esse ponto ao fim de palavra da transcrição. Se a chamada falhar, vale o corte da IA de texto. | Ele ouve a voz da IA do stream, o tom e a risada, que o texto perde. Custa cerca de 30% a mais de tokens e uma chamada a mais por candidato. O Gemini acerta tempo no nível do segundo e erra mais em vídeo longo, por isso o trecho é curto. |
| D6 | **Trocar o detector de rosto Haar pelo YuNet**, que já vem no OpenCV. Precisa ser testado nos quadros reais (com fone, câmera pequena e personagens de jogo) antes de valer. | O YuNet é mais rápido e acha mais rostos de perfil e meio cobertos. |
| D7 | **Manter o resto:** a detecção de picos (volume, chat e trecho mais revisto), o Gemini como IA de texto e de vídeo, o Groq com Whisper, o ffmpeg e o yt-dlp. Não usar ferramenta paga pronta. | O teste do Sherex mostrou que a seleção acha os momentos. As alternativas não têm teste independente em português, nem cadastro de streamer ou mesa de aprovação. |
| D8 | **Só os melhores clipes de cada live.** Vão para a aprovação os N de maior nota, desde que tenham pelo menos a nota mínima (hoje 7). O padrão de N é 5, e ele pode ser ajustado no painel, como a nota mínima. Os outros não são apagados: ficam como reserva. A mensagem de resumo do job no Discord ganha um botão "Ver reserva", que manda os próximos para a aprovação, em ordem de nota. | A nota serve para ordenar (no job 24 o Sherex e o rato foram os dois primeiros), mas não para medir (9 de 9 passaram do 7). O custo do Gemini não muda. |
| D9 | **Teto de 60 s para um vídeo só.** O prompt do passo que ouve o áudio (D5) já informa o limite. Se mesmo assim o corte passar de 60 s, o app faz uma segunda chamada, uma vez só, pedindo uma versão mais curta da mesma história. Se ainda passar, corta no limite. Não divide em partes. A série ("PARTE 1/2") fica só para o modo "história" (D3). Substitui o limite antigo de 65 s. | É o limite clássico de Shorts e Reels, e a pesquisa indica que a maioria dos clipes fica entre 20 e 45 s. Uma série de um momento só termina a parte 1 sem desfecho. |
| D10 | **O visual do título não muda.** Ele continua com a animação "pop", aparece por 5 s, na mesma posição de hoje e com o vídeo em tela cheia. Não entra faixa fixa no topo. | Escolha sua: o visual atual parece mais profissional. Fica registrado que, na tela dividida, o título cobre o rosto nos primeiros 5 s. |
| D11 | **O texto do título também não muda.** A IA continua escrevendo o título como hoje. | Escolha sua: o estilo atual funciona, e o título pode ser editado na mesa de aprovação. |
| D12 | **Legenda do post mais limpa.** As hashtags não incluem plataforma, categoria errada (por exemplo #TwitchBR ou #JustChatting numa live do YouTube) nem o @ do canal. A IA não inventa quem falou o quê: se não tiver certeza, descreve sem nome ("a IA", "o chat", "o convidado"). Os nomes específicos de cada canal vêm só do cadastro de streamer, nunca do prompt geral. | No job 23 vieram #ChatGPT e #TwitchBR errados, e o Grok foi confundido com o Claude. |
| D13 | **Critérios explícitos de nota no prompt do avaliador**, válidos para qualquer streamer. **Sobem a nota:** algo acontece de verdade com o streamer (consequência real); um detalhe concreto que dá vontade de repetir; reação forte dele; o clipe se entende sem ter visto a live. **Descem a nota:** falta o gatilho ou o desfecho; é só uma frase solta da IA, sem reação; tempo morto; passar de 45 s sem acontecer nada novo; depender de contexto que o clipe não mostra. O prompt traz uma régua com exemplos genéricos do que vale 9, 7 e 5. O "gosto" (histórico de aprovações) continua como está hoje. | Para a D8 funcionar, a nota precisa ordenar bem. Hoje quase tudo fica entre 7 e 9. |
| D14 | **A tela entra só se fizer parte do contexto do clipe.** Se o que aparece nela é parte do que acontece, o clipe mostra a tela. Se não é, mostra só a câmera. O app já faz isso com o campo `screen_relevant` do avaliador (`layout.py`, `effective_layout`), então não há código novo. Na lista de exemplos do prompt, "conversa com a IA" vira um exemplo genérico ("texto, janela ou conversa na tela, quando é o assunto do clipe"). O resto da E3 (rosto maior quando só a câmera aparece) foi para as melhorias futuras. | Decisão sua. Vale para qualquer streamer. |

## Em aberto

Nenhum. Todos os pontos foram decididos.

## Fora do escopo

As ideias adiadas estão em [melhorias futuras](2026-12-10-melhorias-futuras.md): Whisper turbo, título em faixa fixa, mais peso ao "gosto", calibrar com clipes de referência e montagem dentro do clipe.
