# LiveCliper

LiveCliper é um serviço que transforma lives e vídeos longos em clipes curtos para serem postados em
redes sociais.

O app é gerenciado por um bot no Discord. Você envia o link de um vídeo ou live (YouTube, Twitch ou
Kick). O app corta os melhores momentos, avalia cada um com IA, enquadra, legenda e edita o vídeo, e
publica no Instagram Reels, YouTube Shorts e TikTok **só o que você aprovar**.

```
Link do vídeo/live no #gerar-clipes
  ─► Baixa o áudio e transcreve (Whisper/Groq)
  ─► Acha os picos (volume; no YouTube gravado, também trechos mais vistos e chat)
  ─► IA de texto escolhe os melhores picos pelo contexto da transcrição
  ─► Gemini decide onde começa e termina cada corte
  ─► Gemini avalia em vídeo (nota, segurança, título, legenda, enquadramento)
  ─► Edita: enquadra, legenda, põe o título, os créditos do criador e o cartão "Seguir"
  ─► #para-aprovar, só os melhores (✅ ✏️ ❌)
     ✅ ─► fila ─► Reels / Shorts / TikTok, com registro no #aprovados
     ✏️ ─► edita o título e a legenda, e o vídeo é refeito
     ❌ ─► pergunta o motivo (opcional), descarta e registra no #reprovados
```

## Como usar

1. Cole no canal `#gerar-clipes` o link de uma live ou vídeo (YouTube, Twitch ou Kick). Se quiser,
   junte uma instrução (só as mensagens do admin contam):
   ```
   https://www.youtube.com/watch?v=XXXXXXXXXXX foca nas histórias do convidado
   ```
2. Acompanhe o progresso na thread **"Cortes #N"**, onde também há o botão **🛑 Cancelar**. Ao
   terminar, a thread é apagada e o resumo fica no cartão do `#jobs`.
3. Decida cada corte que chegar no `#para-aprovar`:
   - **✅ Aprovar**: entra na fila e sai nas plataformas ligadas. Dá para informar um horário e
     agendar o Shorts (YouTube em modo `public`) e o TikTok (modo `zernio`). Depois dá para
     **🕒 Reagendar** ou publicar na hora pelo card do `#aprovados`;
   - **✏️ Editar**: troca o título e a legenda, e o vídeo é refeito;
   - **❌ Descartar**: pergunta o motivo (opcional).

Suas decisões viram exemplo para a IA sobre o que é um bom corte e o que não é: o bot aprende com
você.

## Instalação

Requisito: **Docker** (Docker Desktop no Windows).

```bash
cp .env.example .env
docker compose up -d --build   # ou `yarn up`, se você tiver o yarn
```

Antes de subir, preencha no `.env` pelo menos:

- `GEMINI_API_KEY1` e `GROQ_API_KEY` (IA e transcrição)
- `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID` e `DISCORD_ADMIN_USER_ID`

No Discord Developer Portal, ligue o **Message Content Intent** do bot. Sem ele o bot não lê os
links.

O cartão "Seguir" só aparece se `FOLLOW_HANDLE` estiver preenchido no `.env`.

## Documentação

- [Rodar e configurar](docs/run-local.md): credenciais, plataformas, cookies do YouTube e calibração.
- [Como funciona](docs/como-funciona.md): escolha dos cortes, lives, painel, comandos e código.

## Contribuir

Veja o [guia de contribuição](CONTRIBUTING.md) e a [política de segurança](SECURITY.md).

## Licença

© 2026 Cardoso. [PolyForm Noncommercial 1.0.0](LICENSE.md): você pode usar, estudar, modificar e
compartilhar para fins **não comerciais**. Uso comercial (vender o app, oferecê-lo como serviço,
canal monetizado ou uso em empresa) precisa de autorização do autor. Componentes de terceiros têm
[licença própria](THIRD_PARTY_NOTICES.md).

Este é só um resumo: em caso de dúvida, vale o texto do [LICENSE.md](LICENSE.md).
