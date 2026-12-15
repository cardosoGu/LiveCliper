# Rodando o LiveCliper no seu PC

## 1. Pré-requisitos
- **Docker Desktop** instalado e aberto.
- Para vídeos longos: desative a suspensão do Windows (Configurações → Sistema → Energia → "Nunca") para o app não parar no meio.

## 2. Configurar
```bash
cp .env.example .env
```
Abra o `.env` e preencha as chaves (cada uma está comentada no arquivo). O mínimo para rodar o fluxo de aprovação é:
- `GEMINI_API_KEY1` e `GROQ_API_KEY`
- `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID`, `DISCORD_ADMIN_USER_ID`

Com `DRY_RUN=1`, todas as plataformas começam desligadas; depois, ligue pelo `#painel` ou com `/plataforma`.

## 3. Subir
```bash
docker compose up -d --build
```
Acompanhar os logs:
```bash
docker compose logs -f app
```
Em ~1 minuto chega a mensagem "liveclips iniciado" no Discord. Teste com `/status`.

Parar: `docker compose down`. Banco e vídeos ficam em `./data` e sobrevivem a reinícios.

Atalhos, se você tiver o yarn: `yarn dev` (sobe e mostra os logs), `yarn stop`, `yarn logs`, `yarn restart`, `yarn test`.

O túnel da Cloudflare, usado para o Instagram baixar o vídeo, sobe junto no `docker-compose.yml`.

## 4. Como obter cada credencial

### Discord
1. <https://discord.com/developers/applications> → New Application → aba **Bot** → Reset Token → copie para `DISCORD_BOT_TOKEN`.
2. Na mesma aba, ligue o **Message Content Intent**. Sem ele o bot não lê os links.
3. Aba **OAuth2 → URL Generator**: marque `bot` e `applications.commands`; em permissões marque *Send Messages*, *Attach Files*, *Use Slash Commands*, *Manage Channels* (Gerenciar canais) e *Manage Threads* (Gerenciar threads), para o bot criar os canais e as threads. Abra a URL gerada e adicione o bot ao seu servidor.
4. No Discord: Configurações → Avançado → **Modo Desenvolvedor**. Clique com o botão direito num canal → *Copiar ID* (`DISCORD_CHANNEL_ID`, que será o `#alertas`) e no seu usuário → *Copiar ID* (`DISCORD_ADMIN_USER_ID`).

Os outros canais o bot cria sozinho. Para usar canais seus, informe os IDs nas variáveis `DISCORD_*_CHANNEL_ID`.

Cartão "Seguir" nos vídeos (opcional): `FOLLOW_HANDLE` com o nome do canal e a foto em `data/logo.png`.

### IA
- Gemini: <https://aistudio.google.com/apikey>
- Groq: <https://console.groq.com/keys>

### Twitch (opcional)
Só para cortar live em andamento da Twitch: em <https://dev.twitch.tv/console/apps> crie um app e coloque o Client ID e o Client Secret em `TWITCH_CLIENT_ID` e `TWITCH_CLIENT_SECRET`.

### Plataformas
| Plataforma | Situação sem auditoria | Variáveis |
|---|---|---|
| Instagram Reels | publica público (conta Profissional ligada a uma Página) | `IG_USER_ID`, `IG_ACCESS_TOKEN` |
| TikTok | `TIKTOK_MODE=draft`: vai como **rascunho** no app, sem legenda | `TIKTOK_MODE`, `TIKTOK_CLIENT_KEY`, `_SECRET`, `_REFRESH_TOKEN` |
| TikTok pelo Zernio | `TIKTOK_MODE=zernio`: publica **público, com legenda** | `TIKTOK_MODE`, `ZERNIO_API_KEY` |
| YouTube Shorts | `YT_MODE=private`: sobe como privado | `YT_MODE`, `YT_CLIENT_ID`, `_SECRET`, `_REFRESH_TOKEN` |

### Instagram
1. A conta precisa ser **Business ou Creator** e estar ligada a uma **Página do Facebook**.
2. Em <https://developers.facebook.com> crie um app (tipo *Business*), adicione o produto **Instagram** e garanta as permissões `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`. Sua conta precisa ter papel no app (modo desenvolvimento não exige revisão).
3. No **Graph API Explorer**, gere um token de usuário com essas permissões e troque por um **token longo (60 dias)**:
   ```bash
   curl "https://graph.facebook.com/v23.0/oauth/access_token?grant_type=fb_exchange_token&client_id=APP_ID&client_secret=APP_SECRET&fb_exchange_token=TOKEN_CURTO"
   ```
4. Descubra o `IG_USER_ID`:
   ```bash
   curl "https://graph.facebook.com/v23.0/me/accounts?fields=instagram_business_account&access_token=TOKEN_LONGO"
   ```
   Use o `instagram_business_account.id`. Coloque o token longo em `IG_ACCESS_TOKEN`.
   > O token vence em 60 dias: anote para renovar.

### TikTok / YouTube
Ficam em `off` por padrão. Para usar, configure as chaves e escolha o modo (`TIKTOK_MODE`, `YT_MODE`); `public` só depois das auditorias.

Refresh tokens: `yarn tiktok` (com `TIKTOK_REDIRECT_URI` no `.env`, ou `yarn tiktok --redirect-uri URL`) e `yarn youtube` (precisam de `*_CLIENT_*` no `.env`). O rascunho do TikTok precisa do scope `video.upload`.

### TikTok pelo Zernio

O [Zernio](https://zernio.com) é um serviço de terceiro que publica no TikTok por você (grátis até
2 contas, sem cartão, na data desta documentação). Ele passa a ter permissão para postar na sua
conta, e os vídeos passam pelos servidores dele. Teste antes com uma conta secundária.

1. Crie a conta no Zernio e ligue o **login em duas etapas**.
2. Conecte o TikTok no painel. **Conectando pelo painel, o Zernio recebe todas as permissões,
   inclusive mensagens e comentários.** Recusá-las só é possível iniciando a conexão pela API, com o
   parâmetro `scopes` ([documentação deles](https://docs.zernio.com/guides/connecting-accounts)).
3. Crie uma chave de API e coloque no `.env`:
   ```
   TIKTOK_MODE=zernio
   ZERNIO_API_KEY=sua_chave
   ```
   Com mais de uma conta do TikTok no Zernio, informe também `ZERNIO_TIKTOK_ACCOUNT_ID`.
4. Suba de novo: `docker compose up -d --build`.

Para voltar ao rascunho, troque para `TIKTOK_MODE=draft` e suba de novo. Para cortar o acesso,
remova o app dentro do próprio TikTok, além de desconectar no Zernio.

## 5. Vídeos com restrição de idade (ou "confirme que não é um robô")

Alguns vídeos do YouTube (muita gameplay de GTA, por exemplo) exigem login. Para esses:

1. Num navegador logado numa conta do YouTube (de preferência uma conta secundária), instale
   uma extensão que exporte cookies no formato Netscape (ex.: "Get cookies.txt LOCALLY").
2. Abra youtube.com, exporte os cookies e salve como `data/youtube-cookies.txt`.
3. Mande o link de novo. Não precisa reiniciar o app.

O arquivo dá acesso à conta: não compartilhe e não suba para o Git (a pasta `data/` já é ignorada).

## 6. Calibrar antes de publicar
1. Com `DRY_RUN=1`, mande alguns links e avalie os cards no `#para-aprovar`.
2. Calibre a IA com ~30 clipes rotulados (inclua spoiler, conteúdo impróprio, inglês e clipes chatos):
   ```bash
   uv run --env-file .env python scripts/calibrate_ai.py ./calibracao ./calibracao/labels.csv
   ```
   O objetivo é **zero falsos "publicar"**.
3. Ajuste a nota mínima pelo `#painel` ou com `/min_score`.

## 7. Publicar de verdade
- Ligue uma plataforma no `#painel` (ou com `/plataforma`), aprove 1 corte e confira o post. Para apagar, use o botão **🗑️ Apagar post**.
- Emergência: `/pause` no Discord.
