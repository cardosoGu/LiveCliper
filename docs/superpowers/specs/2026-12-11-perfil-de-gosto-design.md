# Perfil de gosto: o sistema aprende o padrão dos clipes que você aprova

**Status:** decisões fechadas com você no chat; implementado junto com esta spec.

## Objetivo

Cada ✅ e ❌ que você dá na aprovação ensina o sistema a achar clipes parecidos com os que você aprova e a evitar os que descarta.

## O que motivou

Feedback do job 26 (El Gato): de 5 clipes enviados para a aprovação, 3 foram postados e estavam muito bons. Os três têm o mesmo padrão: a IA faz algo de verdade no PC do streamer sem ele pedir (os 28 GB do Xerex, os ~6 mil prints do rato, o push de 153 arquivos) e ele descobre e reage.

Hoje o "gosto" (`ai/taste.py`) só cola os últimos 5 ✅ e 8 ❌ no prompt, como exemplos soltos (título, nota, 160 caracteres da fala). A IA recebe frases, não regras, e o motivo da nota (`ai_reason`) é guardado mas não é usado.

## Decisões

| # | Decisão | Motivo |
|---|---|---|
| G1 | **Perfil destilado.** O Gemini lê as decisões e escreve um texto curto (até ~150 palavras) com "o que o admin aprova" e "o que o admin descarta", em regras genéricas, sem nomes de pessoas. O texto fica no banco (`kv`, chave `taste_profile`). | Regra generaliza; exemplo solto não. |
| G2 | **Perfil global**, um só para todos os streamers (escolha sua). Cada decisão passa a guardar o canal (`feedback.channel_name`), para um perfil por streamer ser possível depois sem refazer o histórico. | Hoje o gosto é seu, não de cada canal. |
| G3 | **Só decisão explícita conta.** ✅ e ❌ entram. Clipe que ficou sem decisão não é rejeição. | Evita ensinar o sistema com ruído. |
| G4 | **Atualiza a cada 3 decisões novas**, em segundo plano, depois do clique. Se a chamada do Gemini falhar ou vier fora do formato, o perfil antigo continua valendo. | Poupa chamada e nunca trava a aprovação. |
| G5 | **Mínimo de 3 aprovações** para o perfil ser gerado e usado. Antes disso vale só a lista de exemplos de hoje. | Com pouco dado, o perfil seria chute. |
| G6 | **O prompt recebe o perfil + até 3 aprovados e 3 descartados recentes** como exemplos, com o motivo da nota da IA e o seu motivo escrito, quando existir. Os motivos escritos por você continuam valendo como regra. O avaliador e a IA que escolhe os momentos usam o mesmo bloco, como hoje. | Perfil dá a regra; exemplos mostram o caso. |
| G7 | **Você vê e corrige.** `/gosto` mostra o perfil atual; `/gosto_editar texto:...` substitui o perfil pelo seu texto. A próxima atualização recebe o perfil atual como ponto de partida e mantém o que as decisões novas não contradizem. | Se a IA concluir algo errado, você corrige em vez de esperar. |
| G8 | **Só ajusta a nota e a escolha pelo prompt.** Nenhuma regra descarta ou aprova clipe automaticamente. | Mantém você como quem decide. |

## Fluxo

1. Você clica ✅ ou ❌ → `ApprovalDesk._learn` guarda a decisão (agora com o canal).
2. Em seguida, uma tarefa em segundo plano chama `refresh_profile`: se houve ≥ 3 decisões desde a última atualização e já há ≥ 3 aprovações, pede ao Gemini um perfil novo e grava.
3. No próximo job, `taste_block` monta: perfil + exemplos recentes → prompt do avaliador e da escolha de momentos.

## Fora do escopo

Perfil por streamer, embeddings de similaridade, ajuste automático da nota mínima.

## Teste

- Unidade: bloco de gosto com e sem perfil; limite de exemplos; atualização só a cada 3 decisões e só com ≥ 3 aprovações; falha do Gemini mantém o perfil antigo; resposta vazia é ignorada; `/gosto` e `/gosto_editar`.
- Dados reais: gerar o perfil com as 5 aprovações e 1 descarte do banco e conferir se ele descreve o padrão acima.
