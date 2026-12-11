# Logs sistemáticas no #logs e mensagens com embed

Status: desenho aprovado em 2026-12-11.

## Objetivo

O admin fica sabendo de tudo o que acontece sem abrir os logs do Docker. Isso inclui cada job, a IA cair ou voltar, uma chave sem cota e falhas de publicação. As mensagens do bot ficam mais fáceis de ler com embeds.

## Motivação

Hoje o `#logs` só recebe quatro avisos: "liveclips iniciado", falha ao publicar, falha de render e post publicado. Outros eventos só aparecem no log do Docker:
- o andamento dos jobs;
- a cota esgotada;
- a IA fora do ar e a volta dela;
- o editor de áudio sem resposta.

Na live do job 26, a thread ficou 39 minutos parada em "a IA está avaliando 16 corte(s)…" sem dizer que faltava cota. Depois o job disse "5 corte(s) enviado(s) para o #aprovação" quando os clipes ainda estavam renderizando, a uns 3 minutos cada, um de cada vez.

## Decisões

| # | Decisão |
|---|---------|
| L1 | Nível de detalhe do `#logs`: marcos e problemas, sem uma linha por corte. |
| L2 | Cada job tem um cartão (embed) no `#logs`, editado a cada etapa. Problemas e o fim do job saem como mensagens novas, para notificar. |
| L3 | Ganham embed o painel, o `#logs`, o aviso de "Publicado" e o status da thread do job. Os cards do `#aprovação` não mudam, porque o vídeo não toca dentro de um embed. |
| L4 | A mensagem do fim do job diz a verdade sobre a aprovação: "indo para o #aprovação (renderizando, ~3 min cada)". Quando o último card sai, a thread avisa. Não há pré-render. |

## Comportamento

### Cartão do job no #logs (L2)

- Quando um job começa, o bot posta um embed no `#logs` e guarda o id da mensagem. Cada etapa depois disso edita esse embed.
- **Título:** o nome da live, com link para a URL.
- **Cor:**

  | Estado | Cor |
  |---|---|
  | rodando | azul |
  | terminou | verde |
  | falhou | vermelho |
  | cancelado | cinza |

- **Campos:**
  - **Etapa:** baixando, transcrevendo, achando momentos, cortando, avaliando `n/total` ou renderizando para a aprovação.
  - **Início.**
  - **Duração até agora.**
  - **Resultado, no fim:** quantos foram para o `#aprovação`, quantos ficaram na reserva e quantos a IA descartou.
- **Rodapé:** `job #<id>`.
- **Fim, falha ou cancelamento:** sai também uma mensagem nova curta no `#logs`, com o resultado e o link do cartão. É ela que gera a notificação.
- **Se a edição do cartão falhar** (mensagem apagada, Discord fora): posta um cartão novo na etapa seguinte. Nunca trava o job.

### Avisos de problema e de sucesso

Cada aviso é uma mensagem nova com embed colorido. Avisos com o mesmo texto não se repetem dentro de 10 minutos, como já é hoje no `Monitor.alert`.

| Cor | Evento | Quando avisa | Conteúdo |
|---|---|---|---|
| vermelho | IA fora do ar | uma vez, na transição de no ar para fora do ar | motivo (cota esgotada nas N chaves, sobrecarga etc.) e quantos cortes esperam |
| vermelho | job falhou | ao falhar | motivo |
| vermelho | render falhou | ao falhar | motivo |
| vermelho | nenhuma plataforma aceitou o post | ao falhar | motivo |
| amarelo | chave do Gemini sem cota | no máximo uma vez por chave por dia local | número da chave |
| amarelo | editor de áudio não ajustou cortes | uma vez por job | resumo: "não ajustou X de Y cortes, usei o corte de texto" |
| amarelo | publicação parcial | ao publicar | onde publicou e onde falhou |
| verde | IA voltou | uma vez, na transição de fora do ar para no ar | quanto tempo ficou fora |
| verde | publicado | ao publicar | embed com título, nota e link de cada plataforma |

No aviso de publicado, o TikTok em modo rascunho aparece como "📥 na caixa de entrada do app", em vez do id `v_inbox_file~…`.

### Thread do job e fim honesto (L3, L4)

- O status da thread do job vira um embed editado, com a mesma etapa e o mesmo progresso do cartão.
- **No fim do job, com clipes promovidos:** a thread diz "N indo para o #aprovação (renderizando, ~3 min cada)".
  - Quando todos os promovidos daquele job tiverem card (`approval_message_id` preenchido), sai uma mensagem nova na thread: "✅ os N já estão no #aprovação".
  - Quem percebe isso é a mesa de aprovação, ao postar o último card de um job.
- **Sem clipes promovidos:** a mensagem continua como hoje.

### Painel em embed (L3)

- O texto do painel vira um embed com campos fixos:
  - publicação (ativa ou pausada);
  - plataformas ligadas;
  - nota mínima;
  - clipes por live;
  - IA hoje (avaliações/limite e se está no ar);
  - fila de aprovação.
- Os botões e os menus continuam iguais.

## Arquitetura

- **Novo módulo `control/embeds.py`:** funções puras que recebem dados e devolvem um embed neutro (título, descrição, cor, campos, rodapé, url). Não importa o Discord e dá para testar sem ele.
- **Conversão no `discord_bot.py`:** o embed neutro vira `discord.Embed` aqui, no transporte.
- **`Monitor` (`control/monitor.py`):**
  - aceita mensagens com embed na fila de envio que já existe, a mesma que nunca trava quem avisa;
  - ganha "postar e devolver o id" e "editar a mensagem de id X", usados pelo cartão do job;
  - sem Discord, o `LogTransport` escreve o mesmo conteúdo no log do Docker.
- **Notificador de job:** o runner sob demanda já fala com um `JobNotifier` (`progress`, `finished`, `cancelled`). Um notificador que mantém o cartão do `#logs` é ligado ao lado do `DiscordJobNotifier` da thread. O runner continua sem saber do Discord.
- **IA caiu ou voltou:** o pipeline já marca `ai_down`. A transição (estava no ar e caiu, ou estava fora e voltou) gera um aviso, com o motivo e a duração.
- **Chave sem cota:** `ai/gemini.py` já registra a falha por chave. Ele passa a avisar, com memória por chave e por dia para não repetir.
- **Editor:** o job conta quantos cortes o editor não ajustou e manda um resumo no fim da etapa de cortes.
- **Fim honesto:** a mesa de aprovação, ao postar um card de clipe com `job_id`, verifica se ainda falta algum promovido daquele job. Se não faltar, avisa a thread.

## Erros

- Nenhum aviso pode travar ou derrubar o pipeline, o job ou a publicação. Toda falha de envio vira um `log.warning`, como já acontece na fila do `Monitor`.
- Discord fora: os avisos ficam na fila, que tem limite e descarta os mais antigos. O conteúdo também vai para o log do Docker.

## Testes

- `embeds.py`: cor, título e campos para cada tipo de evento e para cada estado do job.
- `Monitor`: fila com embed, postar devolvendo id, editar e queda para o `LogTransport`.
- Cartão do job: posta no início, edita a cada etapa, manda mensagem nova no fim e recria o cartão se a edição falhar.
- IA caiu/voltou: avisa uma vez em cada transição, nunca a cada tentativa.
- Chave sem cota: avisa uma vez por chave por dia.
- Fim honesto: a mensagem de "indo para" e o aviso de "já estão no #aprovação" depois do último card.
- Painel: os campos do embed batem com o estado.

## Fora do escopo

- Pré-render dos clipes durante a avaliação. A opção foi considerada e recusada (L4).
- Cards do `#aprovação` em embed.
- Uma linha por corte avaliado no `#logs`.
