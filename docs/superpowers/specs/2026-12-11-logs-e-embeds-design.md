# Logs sistemáticas, embeds e organização do Discord

Status: desenho aprovado em 2026-12-11 (logs e embeds) e ampliado no mesmo dia com a organização dos canais, o ciclo de vida das threads e o fluxo aprovados/reprovados. O trabalho se divide em duas etapas, cada uma com seu plano.

## Objetivo

O admin fica sabendo de tudo o que acontece sem abrir os logs do Docker: cada job, a IA cair ou voltar, uma chave sem cota, falhas de publicação. As mensagens do bot ficam mais fáceis de ler com embeds. O servidor do Discord fica organizado em seções, sem o `#logs` virar um depósito de tudo.

## Motivação

Hoje o `#logs` só recebe quatro avisos: "liveclips iniciado", falha ao publicar, falha de render e post publicado. Outros eventos só aparecem no log do Docker:
- o andamento dos jobs;
- a cota esgotada;
- a IA fora do ar e a volta dela;
- o editor de áudio sem resposta.

Na live do job 26, a thread ficou 39 minutos parada em "a IA está avaliando 16 corte(s)…" sem dizer que faltava cota. Depois o job disse "5 corte(s) enviado(s) para o #aprovação" quando os clipes ainda estavam renderizando, a uns 3 minutos cada, um de cada vez.

Além disso, os canais estão poluídos: o `#aprovação` mistura clipes a revisar, aprovados e descartados; o `#logs` mistura tudo; a thread de cada job só some se o admin clicar em "Entendi (apagar thread)".

## Decisões

| # | Decisão |
|---|---------|
| L1 | Nível de detalhe do registro de jobs: marcos e problemas, sem uma linha por corte. |
| L2 | Cada job tem um cartão (embed) no `#jobs`, editado a cada etapa. Problemas e o fim do job saem como mensagens novas, para notificar. |
| L3 | Ganham embed o painel, os registros, o aviso de "Publicado" e o status da thread do job. Os cards do `#para-aprovar` continuam com vídeo e texto (o vídeo não toca dentro de um embed). |
| L4 | A mensagem do fim do job diz a verdade sobre a aprovação: "indo para o #para-aprovar (renderizando, ~3 min cada)". Quando o último card do job sai, a thread avisa. Não há pré-render. |
| C1 | Seções e canais criados por código, a partir de uma lista declarativa (nome, seção, descrição), em módulo próprio. Canal existente mantém o id: só é renomeado e movido. |
| C2 | O `#logs` se divide em `#jobs` (cartão de cada job, registro permanente) e `#alertas` (problemas e avisos). |
| C3 | O card aprovado sai do `#para-aprovar` e vira um registro em embed no `#aprovados`, atualizado ao publicar. O registro não tem vídeo. |
| C4 | O clipe reprovado vai para o `#reprovados` com o motivo digitado pelo admin. Cortes descartados pela IA não vão para lá; a contagem deles fica no cartão do job. |
| C5 | A thread do job vive enquanto o job roda (andamento e botão cancelar). Ao terminar, falhar ou ser cancelado, a thread é apagada e o cartão do `#jobs` guarda o resultado, inclusive o erro. O botão "Entendi (apagar thread)" deixa de existir. O botão "📦 Ver reserva" passa para o cartão do job. |
| S1 | Agendamento só no YouTube (etapa 3). Ao aprovar, o admin pode informar um horário; o vídeo sobe como agendado (`publishAt`) e o YouTube publica sozinho. Instagram segue na hora. TikTok não agenda: o envio vai para a caixa de entrada do app e a postagem é do admin. |
| E | Duas etapas. Etapa 1: logs, embeds, canais `#jobs` e `#alertas`, ciclo de vida da thread. Etapa 2: lista declarativa de canais com seções, `#para-aprovar` e o fluxo `#aprovados` / `#reprovados`. |

## Estrutura final do servidor

| Seção | Canais |
|---|---|
| 🎛️ CONTROLE | `#painel`, `#streamers` |
| 🎬 CLIPES | `#gerar-clipes`, `#para-aprovar`, `#aprovados`, `#reprovados` |
| 📋 REGISTROS | `#jobs`, `#alertas` |

- O `#aprovação` atual vira `#para-aprovar` (mesmo id).
- O `#logs` atual vira `#alertas` (mesmo id). O `#jobs` é novo.
- O id do `.env` `DISCORD_CHANNEL_ID` (o antigo `#logs`) passa a valer para `#alertas`; `DISCORD_APPROVAL_CHANNEL_ID` para `#para-aprovar`.
- O bot precisa das permissões "Gerenciar canais" e "Gerenciar threads".

## Comportamento (etapa 1)

### Cartão do job no #jobs (L2)

- Quando o job começa, o bot posta um embed no `#jobs` e guarda o id da mensagem (`jobs.log_message_id`). Cada etapa edita esse embed.
- **Título:** o nome da live, com link para a URL.
- **Cor:** azul rodando, verde terminou, vermelho falhou, cinza cancelado.
- **Campos:** etapa; início; duração; resultado no fim (quantos foram para a aprovação, quantos ficaram na reserva, quantos a IA descartou; no erro, o motivo).
- **Rodapé:** `job #<id>`.
- **Botão no cartão:** "📦 Ver reserva (N)" quando o job termina com reserva.
- **Fim, falha ou cancelamento:** sai também uma mensagem nova curta no `#jobs` com o resultado, para gerar a notificação.
- **Se a edição do cartão falhar** (mensagem apagada, Discord fora): posta um cartão novo na etapa seguinte. Nunca trava o job.

### Avisos no #alertas

Cada aviso é uma mensagem nova com embed colorido. Avisos com o mesmo texto não se repetem dentro de 10 minutos, como já é hoje no `Monitor.alert`.

| Cor | Evento | Quando avisa | Conteúdo |
|---|---|---|---|
| vermelho | IA fora do ar | uma vez, na transição de no ar para fora do ar | motivo e quantos cortes esperam |
| vermelho | job falhou | ao falhar | motivo |
| vermelho | render falhou | ao falhar | motivo |
| vermelho | nenhuma plataforma aceitou o post | ao falhar | motivo |
| amarelo | chave do Gemini sem cota | no máximo uma vez por chave por dia local | número da chave |
| amarelo | editor de áudio não ajustou cortes | uma vez por job | "não ajustou X de Y cortes, usei o corte de texto" |
| amarelo | publicação parcial | ao publicar | onde publicou e onde falhou |
| verde | IA voltou | uma vez, na transição de fora do ar para no ar | quanto tempo ficou fora |
| verde | publicado | ao publicar | embed com título, nota e link de cada plataforma |

No aviso de publicado, o TikTok em modo rascunho aparece como "📥 na caixa de entrada do app" em vez do id `v_inbox_file~…`.

### Thread do job (C5, L4)

- Enquanto o job roda, o status da thread é um embed editado, com a mesma etapa do cartão, mais o botão 🛑 Cancelar.
- **Ao terminar, falhar ou ser cancelado:** a thread é apagada. Sem a permissão "Gerenciar threads", ela é arquivada (comportamento atual de `remove_thread`). O resultado fica no cartão do `#jobs`.
- **Fim com clipes promovidos:** o resultado diz "N indo para o #para-aprovar (renderizando, ~3 min cada)". Como a thread já foi apagada, quem avisa que os cards chegaram é o próprio cartão do `#jobs`: quando todos os promovidos do job têm card, a mesa de aprovação posta uma mensagem nova no `#jobs` ("✅ os N cortes do job #X já estão no #para-aprovar").
- **Sem clipes promovidos:** o texto continua como hoje.

### Painel em embed (L3)

O texto do painel vira um embed com campos fixos: publicação (ativa ou pausada), plataformas ligadas, nota mínima, clipes por live, IA hoje (avaliações/limite e se está no ar), fila de aprovação, sob demanda e posts de hoje. Botões e menus continuam iguais.

## Comportamento (etapa 2)

### Canais declarativos (C1)

- Uma lista declarativa descreve seções e canais: chave, nome, seção, descrição (tópico do canal) e chaves antigas.
- No arranque, `ensure_channels` percorre a lista:
  - acha o canal pelo id do `.env`, pelo id salvo no `kv`, pela chave antiga (migração) ou pelo nome;
  - se não existe, cria na seção certa;
  - se existe com nome diferente, renomeia e move para a seção;
  - sem permissão, mantém o canal onde está e segue.
- Adicionar um canal novo no futuro é adicionar uma linha na lista.

### Aprovado e reprovado (C3, C4)

- **Aprovar:** o card do `#para-aprovar` é apagado e nasce um registro embed no `#aprovados`, com título, nota, legenda, link de origem e o status da publicação. Ao publicar, o mesmo registro é editado com os links e as falhas por plataforma. Os botões "🔁 reenviar por plataforma" vão junto para o registro.
- **Reprovar:** o card é apagado e nasce um registro embed no `#reprovados` com título, nota, o motivo do admin e o link de origem.
- O registro não tem vídeo. O arquivo continua nas regras de limpeza que já existem.
- O id da mensagem do registro fica em `candidates.record_message_id`, ao lado de `approval_message_id`.

## Comportamento (etapa 3): agendar no YouTube (S1)

- O botão ✅ Aprovar abre um formulário com um campo opcional de horário, no fuso de São Paulo. Aceita `21:30`, `hoje 21:30`, `amanhã 18:00`, `12/12 18:00` e `12/12/2026 18:00`. Vazio publica na hora, como hoje.
- `21:30` sem dia vale para hoje; se já passou, para amanhã. O horário precisa estar a pelo menos 5 minutos no futuro; senão o formulário explica o erro e nada muda.
- O horário fica em `candidates.publish_at` (UTC). O envio acontece na aprovação, como hoje; só o YouTube recebe `publishAt` (vídeo privado até o horário). Instagram e TikTok ignoram o horário.
- O registro no `#aprovados` mostra "🕒 agendado para 12/12 18:00" no lugar do "na fila" e, depois do envio, "YouTube 🕒 agendado para 12/12 18:00 + link". Ele não vira "publicado" sozinho no horário.
- Série: todas as partes levam o mesmo horário.
- Risco a verificar com um vídeo real: projetos não auditados do YouTube sobem travados como privados e o `publishAt` pode não liberar o vídeo.

## Arquitetura

- **`control/embeds.py` (novo):** funções puras que devolvem um embed neutro (`EmbedData`: título, descrição, cor, campos, rodapé, url). Não importa o Discord e se testa sem ele.
- **Conversão no `discord_bot.py`:** `EmbedData` vira `discord.Embed` no transporte.
- **`Monitor`:**
  - aceita embed na fila de envio, com o canal de destino (`alertas` por padrão);
  - ganha `post_embed(channel, embed)` (devolve o id) e `edit_embed(channel, message_id, embed, buttons)`, com tempo limite, usados pelo cartão do job;
  - sem Discord, o `LogTransport` escreve o mesmo conteúdo no log do Docker.
- **`JobLogNotifier` (novo, ao lado do `DiscordJobNotifier`):** mantém o cartão do `#jobs`. O runner continua sem saber do Discord.
- **IA caiu ou voltou:** o pipeline já marca `ai_down`. A transição gera o aviso, com motivo e duração.
- **Chave sem cota:** `ai/gemini.py` avisa por um callback, com memória por chave e por dia.
- **Editor:** o job conta quantos cortes o editor não ajustou e manda o resumo no fim da etapa de cortes.
- **Fim honesto:** a mesa de aprovação, ao postar um card de clipe com `job_id`, verifica se falta algum promovido daquele job e então avisa o `#jobs`.
- **Canais (etapa 2):** `control/channel_spec.py` guarda a lista declarativa; `control/channels.py` aplica.

## Erros

- Nenhum aviso pode travar ou derrubar o pipeline, o job ou a publicação. Toda falha de envio vira um `log.warning`.
- Discord fora: os avisos ficam na fila, que tem limite e descarta os mais antigos. O conteúdo também vai para o log do Docker.
- Apagar a thread nunca falha o job: sem permissão, arquiva; erro de rede vira `log.warning`.

## Testes

- `embeds.py`: cor, título e campos para cada tipo de evento e para cada estado do job.
- `Monitor`: fila com embed, postar devolvendo id, editar, queda para o `LogTransport`.
- Cartão do job: posta no início, edita a cada etapa, mensagem nova no fim, recria se a edição falhar.
- IA caiu/voltou: avisa uma vez em cada transição.
- Chave sem cota: uma vez por chave por dia.
- Fim honesto: texto "indo para" e o aviso depois do último card.
- Thread apagada no fim, na falha e no cancelamento.
- Painel: os campos do embed batem com o estado.
- Canais: cria, renomeia, move, migra chave antiga, tolera falta de permissão.
- Aprovar e reprovar: o card sai, o registro nasce no canal certo, o motivo aparece, os botões de reenvio vão junto.

## Fora do escopo

- Pré-render dos clipes durante a avaliação (L4).
- Registro de cortes descartados pela IA no `#reprovados`.
- Uma linha por corte avaliado nos registros.
- Vídeo dentro dos registros do `#aprovados` e do `#reprovados`.
