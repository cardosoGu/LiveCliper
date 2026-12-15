# Como o LiveCliper funciona

## Que links funcionam

| Origem | Vídeo gravado | Live em andamento |
|---|---|---|
| YouTube | sim | sim |
| Twitch | sim (VOD) | sim, se o canal salva VOD e há `TWITCH_CLIENT_ID`/`SECRET` |
| Kick | sim (VOD) | não: mande o link do VOD quando a live acabar |

Cada pedido processa até `ONDEMAND_MAX_HOURS` horas (padrão 4). Num vídeo gravado mais longo, o app
usa o trecho com mais picos (ou o começo, se não houver sinais). Numa live, usa do início até agora,
ou só as últimas horas. Para pegar o que veio depois numa live, mande o link de novo.

## Do link ao card

1. **Baixa o áudio e transcreve** (Whisper, via Groq).
2. **Acha os picos** pelo volume (risada, grito, aplauso). Em vídeo gravado do YouTube, soma o
   "Mais repetidos" e as reações no chat do replay.
3. **Uma IA de texto escolhe os assuntos**, marcando começo e fim.
4. **Ajusta o corte**: o Gemini ouve o trecho, e as bordas caem em frase ou pausa, sem cortar
   palavra. Cada corte tem de 15 a 60 s; uma história maior pode virar **série de 2 partes**.
5. **Avalia em vídeo** (Gemini): nota de 0 a 10, segurança, título, legenda, hashtags e
   enquadramento. O título conta o que acontece no corte (quem, fazendo o quê), em CAIXA ALTA, e
   a IA vê os últimos 15 títulos do canal para não repetir. O que você digita no **✏️ Editar**
   também vai para maiúsculas.
6. **Monta o vertical** 1080×1920, com legenda palavra a palavra e uma faixa vermelha com o
   título:
   - **com tela** (jogo, vídeo, live pix): webcam em cima e tela embaixo, ou tela cheia; a faixa
     sai depois de 5 s;
   - **só câmera** (IRL, podcast) ou tela sem importância: o vídeo, largo, entre bordas
     desfocadas, com a faixa o clipe inteiro;
   - **cartão "Seguir"** com a foto e o nome do seu canal, por 3 s depois do começo
     (`FOLLOW_HANDLE` e `data/logo.png`; sem `FOLLOW_HANDLE`, não aparece).

   Título, legenda e cartão ficam fora do topo e da base, que os apps cobrem com botões e descrição.

Só os melhores de cada pedido (5 por padrão) vão para o `#para-aprovar`. Os demais que passaram da
nota ficam na **reserva** por 7 dias: use o botão **📦 Ver reserva** no cartão do `#jobs`.

Com `DISCORD_APPROVAL_ROLE_ID` no `.env`, cada card novo marca esse cargo (numa série, só o card com
os botões). Marcar o cargo não dá permissão para aprovar.

Cada etapa fica salva, então um reinício continua de onde parou. Se a IA ou o Groq estiverem
indisponíveis, o pedido espera e segue sozinho.

## Depois da sua decisão

- Aprovados vão para o `#aprovados`, onde aparecem os links publicados e o botão **🗑️ Apagar post**.
- Descartados vão para o `#reprovados`, com o motivo.
- Se uma plataforma falhar, aparece **🔁** para reenviar só para ela. O vídeo fica guardado por 7 dias
  para isso.
- Numa série, um card vale para as duas partes. A última é publicada primeiro.

Ao aprovar, o horário é escolhido em três listas: **Dia** (Agora ou os próximos 24 dias), **Hora** e
**Minuto** (de 5 em 5), no fuso de São Paulo. O horário vale para o YouTube (modo `public`) e para o
TikTok pelo Zernio (`TIKTOK_MODE=zernio`); o Instagram publica na hora. Numa série agendada no
TikTok, a última parte sai no horário pedido e a anterior 2 minutos depois.

### Reagendar ou publicar agora

Enquanto o horário não chega, o card no `#aprovados` tem o botão **🕒 Reagendar**. Ele abre as mesmas
listas, já no horário atual: escolha outro, ou **Agora (publicar já)** para publicar o vídeo
programado na hora. Vale para todas as partes da série. O botão aparece depois que o clipe é enviado
às plataformas. Se uma delas recusar a mudança, a resposta diz qual, e ela fica no horário antigo.

### TikTok pelo Zernio

- O vídeo sai **público, com a legenda**, sem precisar tocar no celular.
- O post agendado fica no Zernio. Se ele falhar na hora de sair, o bot **não fica sabendo**: confira
  no painel do Zernio.
- O **🗑️ Apagar post** cancela um post ainda agendado. Vídeo já publicado você apaga no app do
  TikTok.
- O link do vídeo pode não aparecer na hora (o TikTok demora alguns minutos para informar).

## Discord

Os canais são criados pelo bot:

- **CONTROLE:** `#painel`, `#streamers`
- **CLIPES:** `#gerar-clipes`, `#para-aprovar`, `#aprovados`, `#reprovados`
- **REGISTROS:** `#jobs` (um cartão por pedido), `#alertas` (avisos e erros)

No `#painel` você pausa as publicações, liga ou desliga cada plataforma, escolhe a nota mínima e
quantos cortes chegam por pedido.

No `#streamers` você cadastra canais e descreve o que rende corte em cada um. A IA usa isso ao
escolher e avaliar.

Comandos (só o admin): `/status`, `/pause`, `/resume`, `/min_score N`, `/plataforma nome on|off`.

## Dados

Tudo fica em `data/` (banco SQLite, vídeos e cookies). Vídeos com mais de 48 h são apagados
sozinhos, exceto os que ainda aguardam aprovação ou publicação.

## Código

```
src/liveclips/
  main.py       liga tudo e mantém cada parte viva
  core/         configuração, banco, modelos, crédito ao criador
  ondemand/     do link ao corte: download, transcrição, picos, assuntos, bordas, fila
  ai/           avaliação em vídeo, IA de texto, gosto do admin, streamers
  processing/   pipeline de avaliação, render vertical, legendas, limpeza
  publishing/   agendador, Instagram, TikTok, YouTube, servidor de mídia
  control/      bot do Discord, aprovação, painel
```
