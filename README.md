# LiveCliper

Cole no Discord o link de um vídeo ou live (YouTube, Twitch ou Kick). O app corta os melhores
momentos, avalia cada um com IA, monta o vídeo vertical e publica no Instagram Reels, YouTube
Shorts e TikTok **só o que você aprovar**.

```
link no #gerar-clipes ─► transcrição ─► IA escolhe e avalia os cortes ─► #para-aprovar (✅ ✏️ ❌)
        ─► fila ─► Reels / Shorts / TikTok
```

## Como usar

1. Cole no `#gerar-clipes` o link e, se quiser, uma instrução (só as mensagens do admin contam):
   ```
   https://www.youtube.com/watch?v=XXXXXXXXXXX foca nas histórias do convidado
   ```
2. Acompanhe o progresso na thread **"Cortes #N"**, onde também há o botão **🛑 Cancelar**. Ao
   terminar, a thread é apagada e o resumo fica no cartão do `#jobs`.
3. Decida cada corte que chegar no `#para-aprovar`:
   - **✅ Aprovar**: entra na fila e sai nas plataformas ligadas. Se o YouTube estiver em modo
     `public`, dá para informar um horário para agendar o Shorts (as outras saem na hora);
   - **✏️ Editar**: troca o título e a legenda, e o vídeo é refeito;
   - **❌ Descartar**: pergunta o motivo (opcional).

Suas decisões viram exemplo para a IA, que aos poucos passa a cortar do seu jeito.

## Instalação

Requisito: **Docker** (Docker Desktop no Windows).

```bash
cp .env.example .env
docker compose up -d --build
docker compose logs -f app   # deve aparecer "Discord conectado como ..."
```

Antes de subir, preencha no `.env` pelo menos:

- `GEMINI_API_KEY1` e `GROQ_API_KEY` (IA e transcrição)
- `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID` e `DISCORD_ADMIN_USER_ID`

No Discord Developer Portal, ligue o **Message Content Intent** do bot. Sem ele o bot não lê os
links.

## Documentação

- [Rodar e configurar](docs/run-local.md): credenciais, plataformas, cookies do YouTube e calibração.
- [Como funciona](docs/como-funciona.md): escolha dos cortes, lives, painel, comandos e código.

## Desenvolvimento

```bash
uv sync
uv run pytest -q
```

Os testes não usam rede. Specs e planos ficam em `docs/superpowers/`.
