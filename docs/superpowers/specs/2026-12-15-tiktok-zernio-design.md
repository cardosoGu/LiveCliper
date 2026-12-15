# TikTok pelo Zernio

Data: 2026-12-15

## Problema

Com `TIKTOK_MODE=draft`, o corte aprovado chega só como arquivo na caixa de entrada do app, sem
legenda, e o admin publica na mão. A publicação direta pela API do TikTok exige uma auditoria que
não aceita ferramenta de uso pessoal.

## Objetivo

Um modo novo, `TIKTOK_MODE=zernio`, em que o corte aprovado sai **público, com legenda**, pelo
[Zernio](https://docs.zernio.com/v2), na hora ou no horário informado na aprovação.

Sem mudança: a aprovação do admin continua obrigatória, e os modos `off`, `draft`, `private` e
`public` funcionam como antes. Voltar ao rascunho é trocar uma linha no `.env`.

## Fora do escopo

- Instagram e YouTube continuam com os publicadores atuais (o Instagram não passa a agendar).
- Webhooks do Zernio: o bot não tem como saber se um post **agendado** falhou depois. Fica na
  documentação para o admin conferir no painel do Zernio.
- Guardar no banco o estado do envio para sobreviver a reinício no meio do upload.

## Configuração

| Variável | Uso |
|---|---|
| `TIKTOK_MODE=zernio` | liga o modo |
| `ZERNIO_API_KEY` | chave da API (só no `.env`) |
| `ZERNIO_TIKTOK_ACCOUNT_ID` | opcional; vazio = o bot usa a única conta TikTok conectada |

Sem `ZERNIO_API_KEY`, o TikTok fica fora e o log avisa. As chaves `TIKTOK_CLIENT_*` não são usadas
neste modo.

## Publicador

Arquivo novo `publishing/platforms/zernio.py`, classe `ZernioTikTokPublisher`, com `name = "tiktok"`
(assim o painel, o liga/desliga e o 🔁 continuam valendo), `needs_public_url = False` e
`schedules = True`. `http` e `sleep` são injetados.

API v2, base `https://api.zernio.com/v2`, cabeçalho `Authorization: Bearer <chave>`:

1. Conta: `ZERNIO_TIKTOK_ACCOUNT_ID`, ou `GET /accounts?platform=tiktok&status=connected` →
   `data[].id`. Nenhuma ou mais de uma conta é erro com instrução.
2. `POST /media/uploads` (`filename`, `contentType`, `size`) → `id`, `uploadUrl`.
3. `PUT uploadUrl` com o MP4 (`Content-Type: video/mp4`, **sem** a chave).
4. `POST /media/uploads/{id}/complete` → `url`.
5. `POST /posts` com `content` (até 2200 caracteres), `mediaItems` e uma entrada em `platforms`
   com `platformOptions`: `privacyLevel=PUBLIC_TO_EVERYONE`, `allowComment`, `allowDuet`,
   `allowStitch`, `contentPreviewConfirmed` e `expressConsentGiven` verdadeiros (o consentimento é
   a aprovação no Discord).
   - Horário a mais de 2 min no futuro: `scheduledFor` em UTC → o bot não espera.
   - Senão: `publishNow: true`.
6. Na publicação imediata, `GET /posts/{id}` a cada 5 s, até 60 vezes, olhando o `status` do
   item do TikTok em `platforms[]`:
   - `published`: devolve `platformPostUrl` (pode vir vazio por alguns minutos);
   - `failed`: erro com a mensagem da plataforma;
   - acabou o tempo, ou a consulta falhou: **considera enviado** (sem link). O post já existe no
     Zernio; tratar como erro faria o agendador repetir e duplicar.

O `post_id` gravado é `zernio:<id>`, o que distingue essas publicações das do rascunho sem coluna
nova.

## Sem post duplicado

`POST /posts` leva `Idempotency-Key`, calculada a partir do corpo. Se o resultado for
desconhecido (queda de rede ou erro 5xx, ou `409 idempotency_conflict`), o publicador guarda em
memória a URL do vídeo enviado; a nova tentativa manda o mesmo corpo e a mesma chave, e o Zernio
devolve o primeiro post. Em qualquer resposta definitiva o cache é descartado. Um reinício no meio
perde o cache: é o limite aceito.

## Agendamento e tela

- O campo de horário na aprovação vale quando o YouTube está em `public` **ou** o TikTok está em
  `zernio`. A confirmação diz quais plataformas ficam agendadas.
- Enquanto o horário não chega, o `#aprovados` mostra `TikTok 🕒 agendado para …`. Depois, sem
  link: `TikTok ✅ enviado pelo Zernio`.
- O aviso "publique as partes do app na ordem" vale só para o rascunho.
- Se o horário já passou quando o corte é enviado, o card avisa que o TikTok publicou na hora.
- Série agendada: a última parte sai no horário pedido e cada parte anterior 2 minutos depois da
  seguinte, para manter a ordem no perfil. Só no TikTok pelo Zernio.

## Apagar post

`delete(post_id)` chama `DELETE /posts/{id}`, que **cancela um post agendado**. Um vídeo já
publicado no TikTok não pode ser apagado por API: devolve falso e o bot manda apagar à mão.
Publicações antigas sem o prefixo `zernio:` também devolvem falso.

## Erros

Mensagens começam sem a chave nem URL assinada, e sem `; ` (o agendador usa como separador).
`409 duplicate_content` vira "o Zernio já recebeu esse vídeo nas últimas 24h".

## Testes

Com `respx`, sem rede: upload e publicação, agendamento, descoberta de conta, falha da plataforma,
tempo esgotado, repetição após queda, apagar; configuração; `build_publishers`; textos do card e do
agendador.

## Riscos conhecidos

Termos do Zernio permitem encerrar a conta sem aviso; o plano grátis pode mudar; o contrato da API
foi lido na documentação e **não foi testado com uma conta real**.
