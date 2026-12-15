"""Bot do Discord: avisos com botões e slash commands, só para o usuário admin."""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from pathlib import Path

import discord
from discord import app_commands

from ..ai.verdict import Verdict
from ..core.db import DB
from ..core.models import State
from ..core.timeutil import utcnow
from .approval import ApprovalDesk, approval_custom_id, parse_custom_id
from .channels import ensure_channels
from .embeds import EmbedData, thread_status
from .job_log import RESERVE_JOB_PREFIX
from .monitor import EMBED_TIMEOUT, Monitor
from .panel import PLATFORM_LABEL as PANEL_LABEL, SCORE_OPTIONS, TOP_OPTIONS, Panel, PanelState
from .schedule import (HINT as SCHEDULE_HINT, HOURS, MINUTES, ScheduleError, TZ,
                       day_options, picked_schedule)
from .streamers import StreamerDesk

log = logging.getLogger(__name__)

URL_RE = re.compile(r"https?://\S+")


def parse_link_message(text: str) -> tuple[str, str] | None:
    m = URL_RE.search(text or "")
    if not m:
        return None
    rest = (text[:m.start()].rstrip().removesuffix("<") + " " + text[m.end():]).strip()
    url = m.group(0).strip("<>").rstrip("),.>")
    return url, " ".join(rest.split())[:500]


def build_panel_view(s: PanelState) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="▶ Retomar" if s.paused else "⏸ Pausar",
                                    custom_id="panel:pause", style=discord.ButtonStyle.secondary,
                                    row=0))
    view.add_item(discord.ui.Select(
        custom_id="panel:score", row=1,
        options=[discord.SelectOption(label=f"nota mínima {v}", value=str(v),
                                      default=float(v) == s.min_score) for v in SCORE_OPTIONS]))
    view.add_item(discord.ui.Select(
        custom_id="panel:topn", row=2,
        options=[discord.SelectOption(label=f"até {v} clipes por live", value=str(v),
                                      default=v == s.top_n) for v in TOP_OPTIONS]))
    return view


def build_platforms_view(s: PanelState) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for name, enabled, configured in s.platforms:
        view.add_item(discord.ui.Button(
            label=f"{PANEL_LABEL[name]} {'✅' if enabled and configured else '⚪'}",
            custom_id=f"panel:plat-{name}", disabled=not configured,
            style=discord.ButtonStyle.success if enabled and configured
            else discord.ButtonStyle.secondary))
    return view


STREAMER_ADD_ID = "streamer:add"
STREAMER_PICK_ID = "streamer:pick"
STREAMER_EDIT_PREFIX = "streamer:edit:"
STREAMER_DEL_PREFIX = "streamer:del:"


def build_streamers_view(streamers: list[dict]) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="➕ Cadastrar streamer", custom_id=STREAMER_ADD_ID,
                                    style=discord.ButtonStyle.success, row=0))
    if streamers:  # o Discord não aceita seletor sem opções (e no máximo 25)
        view.add_item(discord.ui.Select(
            custom_id=STREAMER_PICK_ID, row=1, placeholder="Editar ou remover…",
            options=[discord.SelectOption(label=s["name"][:100], value=str(s["id"]))
                     for s in streamers[:25]]))
    return view


def streamer_actions_view(sid: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="✏️ Editar", style=discord.ButtonStyle.secondary,
                                    custom_id=f"{STREAMER_EDIT_PREFIX}{sid}"))
    view.add_item(discord.ui.Button(label="🗑️ Remover", style=discord.ButtonStyle.danger,
                                    custom_id=f"{STREAMER_DEL_PREFIX}{sid}"))
    return view


DISMISS_THREAD_ID = "job:dismiss"
CANCEL_JOB_PREFIX = "job:cancel:"


def cancel_view(job_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="🛑 Cancelar", style=discord.ButtonStyle.danger,
                                    custom_id=f"{CANCEL_JOB_PREFIX}{job_id}"))
    return view


async def remove_thread(thread) -> None:
    """Apaga a thread; sem "Gerenciar Tópicos", só arquiva."""
    try:
        await thread.delete()
    except discord.Forbidden:
        await thread.edit(archived=True)
    except discord.HTTPException as e:
        log.warning("thread não removida: %s", e)


def to_discord_embed(d: EmbedData) -> discord.Embed:
    e = discord.Embed(title=d.title[:256], description=d.description[:4000] or None,
                      colour=d.color, url=d.url or None)
    for name, value, inline in d.fields:
        e.add_field(name=name[:256], value=value[:1024] or "—", inline=inline)
    if d.footer:
        e.set_footer(text=d.footer[:2048])
    return e


def buttons_view(buttons: list[tuple[str, str]] | None) -> discord.ui.View | None:
    if not buttons:
        return None
    view = discord.ui.View(timeout=None)
    for label, custom_id in buttons:
        view.add_item(discord.ui.Button(label=label, custom_id=custom_id[:100],
                                        style=discord.ButtonStyle.secondary))
    return view


class DiscordBot:
    def __init__(self, token: str, channel_id: int, admin_user_id: int, db: DB,
                 channel_ids: dict[str, int] | None = None):
        self.channel_ids = channel_ids or {}
        self.token = token
        self.channel_id = channel_id
        self.admin_user_id = admin_user_id
        self.monitor: Monitor | None = None
        self._read_messages = True  # vira False se o Discord recusar o Message Content Intent
        self.db = db
        self.channels: dict = {}
        self.desk: ApprovalDesk | None = None
        self.panel: Panel | None = None
        self.streamers: StreamerDesk | None = None
        self._ready = asyncio.Event()
        self._channel: discord.abc.Messageable | None = None
        self._streamers_lock = asyncio.Lock()  # duas atualizações postariam a mensagem 2x
        self._panel_lock = asyncio.Lock()  # refresh_panel concorrente duplicaria a mensagem
        self._warned_no_channel: set[str] = set()
        self.ondemand = None
        self._build_client()

    def _build_client(self) -> None:
        """Cria um discord.Client novo (um client fechado não conecta de novo: a sessão
        HTTP dele fica fechada) e registra eventos e comandos nele."""
        intents = discord.Intents.default()
        intents.message_content = self._read_messages
        self.client = discord.Client(intents=intents)
        self.tree = app_commands.CommandTree(self.client)
        self.client.event(self.on_ready)
        self.client.event(self.on_interaction)
        self.client.event(self.on_message)
        if self.monitor is not None:
            self._register_commands()

    def attach_ondemand(self, runner) -> None:
        self.ondemand = runner

    async def on_message(self, message: discord.Message) -> None:
        links = self.channels.get("gerar-clipes")
        if (self.ondemand is None or links is None or message.author.bot
                or message.channel.id != links.id
                or message.author.id != self.admin_user_id):
            return
        parsed = parse_link_message(message.content)
        if parsed is None:
            return
        url, instructions = parsed
        job_id = self.ondemand.enqueue(url, instructions, message.channel.id, message.id)
        try:
            await message.add_reaction("⏳")
            thread = await message.create_thread(name=f"Cortes #{job_id}")
            pos = self.ondemand.queue_position(job_id)
            status = await thread.send(f"⏳ na fila (posição {pos})" if pos > 1
                                       else "⏳ começando…", view=cancel_view(job_id))
            self.db.update_job(job_id, thread_id=thread.id, status_message_id=status.id)
        except discord.HTTPException as e:
            log.warning("não deu para abrir a thread do job %s: %s", job_id, e)

    def attach(self, monitor: Monitor) -> None:
        self.monitor = monitor
        self._register_commands()

    def attach_desk(self, desk: ApprovalDesk) -> None:
        self.desk = desk

    def attach_panel(self, panel: Panel) -> None:
        self.panel = panel

    def attach_streamers(self, desk: StreamerDesk) -> None:
        self.streamers = desk

    async def refresh_streamers(self) -> None:
        if self.streamers is None:
            return
        await asyncio.wait_for(self._ready.wait(), timeout=120)
        async with self._streamers_lock:
            await self._panel_message("streamers:message_id", self.streamers.list_text(),
                                      build_streamers_view(self.db.list_streamers()),
                                      channel_name="streamers")

    async def _streamer_action(self, interaction: discord.Interaction, custom_id: str) -> None:
        desk = self.streamers
        if custom_id == STREAMER_ADD_ID:
            await interaction.response.send_modal(StreamerModal(desk, self.refresh_streamers))
            return
        if custom_id == STREAMER_PICK_ID:
            values = (interaction.data or {}).get("values") or ["0"]
            s = self.db.get_streamer(int(values[0]))
            if s is None:
                await interaction.response.send_message("Esse streamer não existe mais.",
                                                        ephemeral=True)
                return
            await interaction.response.send_message(f"**{s['name']}**",
                                                    view=streamer_actions_view(s["id"]),
                                                    ephemeral=True)
            return
        if custom_id.startswith(STREAMER_EDIT_PREFIX):
            s = self.db.get_streamer(int(custom_id.removeprefix(STREAMER_EDIT_PREFIX)))
            if s is None:
                await interaction.response.send_message("Esse streamer não existe mais.",
                                                        ephemeral=True)
                return
            await interaction.response.send_modal(StreamerModal(desk, self.refresh_streamers, s))
            return
        if custom_id.startswith(STREAMER_DEL_PREFIX):
            await interaction.response.defer(ephemeral=True)
            try:
                msg = desk.remove(int(custom_id.removeprefix(STREAMER_DEL_PREFIX)))
            except Exception as e:
                log.exception("remover o streamer falhou")
                msg = f"Erro: {e}"
            try:
                await self.refresh_streamers()
            except Exception:
                log.exception("lista de streamers não atualizada")
            await interaction.followup.send(msg[:2000], ephemeral=True)

    async def _panel_message(self, key: str, content: str, view: discord.ui.View,
                             channel_name: str = "painel",
                             embed: EmbedData | None = None) -> None:
        channel = self.channels.get(channel_name)
        if channel is None:
            if channel_name not in self._warned_no_channel:
                self._warned_no_channel.add(channel_name)
                log.warning("canal #%s não encontrado: mensagem não será publicada",
                            channel_name)
            return
        saved = self.db.kv_get(key)
        if saved:
            try:
                msg = await channel.fetch_message(int(saved))
                if embed is not None:
                    await msg.edit(content=None, embed=to_discord_embed(embed), view=view)
                else:
                    await msg.edit(content=content[:2000], view=view)
                return
            except discord.NotFound:
                pass  # apagaram a mensagem: cria de novo
        if embed is not None:
            msg = await channel.send(embed=to_discord_embed(embed), view=view)
        else:
            msg = await channel.send(content[:2000], view=view)
        self.db.kv_set(key, str(msg.id))

    async def refresh_panel(self) -> None:
        if self.panel is None:
            return
        await asyncio.wait_for(self._ready.wait(), timeout=120)
        async with self._panel_lock:
            s = self.panel.state()
            failed = None
            for key, content, build, embed in (
                    ("panel:message_id", s.text, build_panel_view, s.embed),
                    ("panel:platforms_message_id", "**Plataformas**", build_platforms_view, None)):
                try:  # um erro numa mensagem não impede a outra
                    await self._panel_message(key, content, build(s), embed=embed)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    log.exception("mensagem do painel %s não atualizada", key)
                    failed = failed or e
            if failed is not None:
                raise failed

    async def run_panel(self) -> None:
        while True:
            try:
                await self.refresh_panel()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("painel não atualizado")
            try:
                await self.refresh_streamers()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("lista de streamers não atualizada")
            await asyncio.sleep(60)

    # --- transporte -------------------------------------------------------
    async def _get_channel(self):
        await asyncio.wait_for(self._ready.wait(), timeout=120)
        return self._channel

    async def approval_channel(self):
        await asyncio.wait_for(self._ready.wait(), timeout=120)
        return self.channels.get("para-aprovar") or self._channel

    async def send(self, text: str, buttons: list[tuple[str, str]] | None = None) -> None:
        channel = await self._get_channel()
        await channel.send(text[:2000], view=buttons_view(buttons))

    async def send_file(self, path: Path, text: str) -> None:
        channel = await self._get_channel()
        await channel.send(text[:2000], file=discord.File(str(path)))

    async def _channel_named(self, name: str):
        await asyncio.wait_for(self._ready.wait(), timeout=120)
        return self.channels.get(name) or self._channel

    async def send_embed(self, embed: EmbedData, channel: str = "alertas",
                         buttons: list[tuple[str, str]] | None = None) -> int | None:
        target = await self._channel_named(channel)
        msg = await target.send(embed=to_discord_embed(embed), view=buttons_view(buttons))
        return msg.id

    async def edit_embed(self, channel: str, message_id: int, embed: EmbedData,
                         buttons: list[tuple[str, str]] | None = None) -> None:
        target = await self._channel_named(channel)
        msg = await target.fetch_message(message_id)
        await msg.edit(content=None, embed=to_discord_embed(embed), view=buttons_view(buttons))

    # --- eventos ----------------------------------------------------------
    async def on_ready(self) -> None:
        try:
            configured = (self.client.get_channel(self.channel_id)
                          or await self.client.fetch_channel(self.channel_id))
            self._channel = configured
            guild = getattr(configured, "guild", None)
            if guild is not None:
                try:
                    self.channels = await ensure_channels(guild, self.db, self.channel_ids)
                    self._channel = self.channels.get("alertas") or self._channel  # avisos vão para o #alertas
                except discord.Forbidden:
                    log.warning("sem permissão para criar canais: tudo fica em #%s",
                                getattr(configured, "name", self.channel_id))
                except discord.HTTPException as e:
                    log.error("falha ao criar os canais: %s", e)
                try:
                    self.tree.copy_global_to(guild=guild)
                    await self.tree.sync(guild=guild)
                except discord.HTTPException as e:
                    log.error("falha ao sincronizar os comandos: %s", e)
            log.info("Discord conectado como %s; canais: %s", self.client.user,
                     ", ".join(self.channels) or getattr(configured, "name", self.channel_id))
        except Exception:
            log.exception("on_ready falhou")
        finally:
            self._ready.set()  # nunca deixa cards e avisos esperando 120 s

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        if interaction.type is not discord.InteractionType.component:
            return  # modais e slash commands têm seus próprios handlers
        custom_id = (interaction.data or {}).get("custom_id", "")
        if interaction.user.id != self.admin_user_id:
            await interaction.response.send_message("Só o admin pode usar isso.",
                                                    ephemeral=True)
            return
        if custom_id == DISMISS_THREAD_ID:
            await interaction.response.defer()
            await remove_thread(interaction.channel)
            return
        if custom_id.startswith(CANCEL_JOB_PREFIX):
            await interaction.response.defer(ephemeral=True)
            try:
                msg = (self.ondemand.request_cancel(int(custom_id.removeprefix(CANCEL_JOB_PREFIX)))
                       if self.ondemand is not None else "Sob demanda indisponível.")
            except Exception as e:
                log.exception("cancelar job falhou")
                msg = f"Erro: {e}"
            await interaction.followup.send(msg[:2000], ephemeral=True)
            return
        if custom_id.startswith(RESERVE_JOB_PREFIX):
            await interaction.response.defer(ephemeral=True)
            try:
                msg = (self.ondemand.release_reserve(
                    int(custom_id.removeprefix(RESERVE_JOB_PREFIX)))
                    if self.ondemand is not None else "Sob demanda indisponível.")
            except Exception as e:
                log.exception("liberar reserva falhou")
                msg = f"Erro: {e}"
            await interaction.followup.send(msg[:2000], ephemeral=True)
            return
        if custom_id.startswith("streamer:") and self.streamers is not None:
            await self._streamer_action(interaction, custom_id)
            return
        if custom_id.startswith("panel:") and self.panel is not None:
            action = custom_id.removeprefix("panel:")
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                msg = await self.panel.handle(action, list((interaction.data or {}).get("values", [])))
            except Exception as e:
                log.exception("ação do painel %s falhou", action)
                msg = f"Erro: {e}"
            else:
                try:
                    await self.refresh_panel()
                except Exception:
                    log.exception("painel não atualizado após %s", action)
                    msg += " (painel não atualizado)"
            await interaction.followup.send(msg[:2000], ephemeral=True)
            return
        parsed = parse_custom_id(custom_id)
        if parsed is not None and self.desk is not None:
            action, cid = parsed
            if action == "edit":
                c = self.db.get(cid)
                if c is None or c.state is not State.AWAITING_APPROVAL:
                    await interaction.response.send_message(
                        "Esse clipe não está mais aguardando aprovação.", ephemeral=True)
                    return
                try:
                    v = Verdict.model_validate_json(c.ai_json)
                    await interaction.response.send_modal(
                        EditModal(self.desk, cid, v.title, v.caption))
                except Exception as e:
                    log.exception("editar clipe %s falhou", cid)
                    await interaction.response.send_message(f"Erro: {e}"[:2000],
                                                            ephemeral=True)
                return
            if action == "discard":
                await interaction.response.send_modal(DiscardModal(self.desk, cid))
                return
            if action == "approve":
                await interaction.response.send_modal(ApproveModal(self.desk, cid))
                return
            if action == "resched":
                if self.desk.current_schedule(cid) is None:
                    await interaction.response.send_message(
                        "Não há horário para mudar: o vídeo já saiu ou ainda está sendo "
                        "enviado.", ephemeral=True)
                    return
                await interaction.response.send_modal(RescheduleModal(self.desk, cid))
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                result = await self.desk.handle(action, cid)
            except Exception as e:
                log.exception("ação %s do clipe %s falhou", action, cid)
                result = f"Erro: {e}"
            await interaction.followup.send(result[:2000], ephemeral=True)
            return
        if self.monitor is None:
            return
        await interaction.response.defer(thinking=True)
        try:
            result = await self.monitor.handle_action(custom_id)
        except Exception as e:
            log.exception("ação %s falhou", custom_id)
            result = f"Erro: {e}"
        await interaction.followup.send(result[:2000])

    def _register_commands(self) -> None:
        bot = self

        async def reply(interaction: discord.Interaction, name: str, arg: str | None = None):
            if interaction.user.id != bot.admin_user_id:
                await interaction.response.send_message("Sem permissão.", ephemeral=True)
                return
            await interaction.response.send_message(bot.monitor.handle_command(name, arg)[:2000])

        @self.tree.command(name="pause", description="Pausa todas as publicações")
        async def pause(interaction: discord.Interaction):
            await reply(interaction, "pause")

        @self.tree.command(name="resume", description="Retoma as publicações")
        async def resume(interaction: discord.Interaction):
            await reply(interaction, "resume")

        @self.tree.command(name="status", description="Mostra o estado do sistema")
        async def status(interaction: discord.Interaction):
            await reply(interaction, "status")

        @self.tree.command(name="min_score", description="Define a nota mínima da IA (0 a 10)")
        @app_commands.describe(nota="ex.: 7.5")
        async def min_score(interaction: discord.Interaction, nota: float):
            await reply(interaction, "min_score", str(nota))

        @self.tree.command(name="plataforma", description="Liga ou desliga uma plataforma")
        @app_commands.describe(nome="instagram, youtube ou tiktok", estado="on ou off")
        async def plataforma(interaction: discord.Interaction, nome: str, estado: str):
            await reply(interaction, "plataforma", f"{nome} {estado}")

    async def run(self) -> None:
        if self.client.is_closed():  # o supervisor reiniciou depois de uma queda
            self._build_client()
        try:
            await self.client.start(self.token)
        except discord.PrivilegedIntentsRequired:
            log.error("ligue 'Message Content Intent' no Discord Developer Portal para usar "
                      "o #gerar-clipes; seguindo sem ler mensagens")
            try:
                await self.client.close()
            except Exception:
                pass
            self._read_messages = False
            self._build_client()
            await self.client.start(self.token)


class EditModal(discord.ui.Modal, title="Editar clipe"):
    def __init__(self, desk: ApprovalDesk, candidate_id: int, hook: str, caption: str):
        super().__init__(timeout=600)
        self.desk = desk
        self.candidate_id = candidate_id
        self.hook = discord.ui.TextInput(label="Título-gancho", default=hook[:100],
                                         max_length=100)
        self.caption_input = discord.ui.TextInput(label="Legenda", default=caption[:1000],
                                                  style=discord.TextStyle.paragraph,
                                                  max_length=1000, required=False)
        self.add_item(self.hook)
        self.add_item(self.caption_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            msg = await self.desk.edit(self.candidate_id, str(self.hook.value),
                                       str(self.caption_input.value))
        except Exception as e:
            log.exception("salvar edição do clipe %s falhou", self.candidate_id)
            msg = f"Erro ao salvar: {e}"
        await interaction.followup.send(msg[:2000], ephemeral=True)


class StreamerModal(discord.ui.Modal, title="Streamer"):
    """Cadastro (ou edição) de um streamer: nome, canal e o que gera os cortes."""

    def __init__(self, desk: StreamerDesk, refresh, streamer: dict | None = None):
        super().__init__(timeout=900)
        self.desk, self.refresh, self.streamer = desk, refresh, streamer
        s = streamer or {}
        para = discord.TextStyle.paragraph
        self.name_in = discord.ui.TextInput(label="Nome", default=s.get("name", "")[:80],
                                            max_length=80)
        self.handles_in = discord.ui.TextInput(
            label="Canal (@handle ou link, um por linha)",
            default=desk.handles_text(s)[:400] if s else "", style=para, max_length=400,
            required=False)
        self.humor_in = discord.ui.TextInput(
            label="O que gera os cortes nesse canal", default=s.get("humor", "")[:2000],
            style=para, max_length=2000, required=False)
        for item in (self.name_in, self.handles_in, self.humor_in):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            msg = self.desk.save(str(self.name_in.value), str(self.handles_in.value),
                                 str(self.humor_in.value),
                                 streamer_id=self.streamer["id"] if self.streamer else None)
        except Exception as e:
            log.exception("salvar o streamer falhou")
            msg = f"Erro ao salvar: {e}"
        else:
            try:
                await self.refresh()
            except Exception:
                log.exception("lista de streamers não atualizada")
                msg += " (lista não atualizada)"
        await interaction.followup.send(msg[:2000], ephemeral=True)


class DiscardModal(discord.ui.Modal, title="Descartar clipe"):
    """O motivo é opcional; quando escrito, a IA passa a usá-lo como regra."""

    def __init__(self, desk: ApprovalDesk, candidate_id: int):
        super().__init__(timeout=600)
        self.desk = desk
        self.candidate_id = candidate_id
        self.why = discord.ui.TextInput(
            label="Por quê? (opcional — a IA aprende com isso)",
            placeholder="ex.: precisa de contexto, começo parado, sem desfecho…",
            style=discord.TextStyle.paragraph, max_length=500, required=False)
        self.add_item(self.why)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            msg = await self.desk.handle("discard", self.candidate_id, note=str(self.why.value))
        except Exception as e:
            log.exception("descartar o clipe %s falhou", self.candidate_id)
            msg = f"Erro ao descartar: {e}"
        await interaction.followup.send(msg[:2000], ephemeral=True)


def _choices(values, chosen: str) -> list[discord.SelectOption]:
    return [discord.SelectOption(label=label, value=value, default=value == chosen)
            for label, value in values]


class ScheduleModal(discord.ui.Modal):
    """Listas de dia, hora e minuto (o Discord não tem campo de data nos formulários)."""

    now_wins = False  # "Agora" ignora a hora escolhida?

    def __init__(self, desk: ApprovalDesk, candidate_id: int, now: datetime,
                 days: list[tuple[str, str]], day: str, hour: str = "", minute: str = ""):
        super().__init__(timeout=600)
        self.desk = desk
        self.candidate_id = candidate_id
        label = getattr(desk, "schedule_label", lambda: "YouTube")()
        self.day = discord.ui.Select(options=_choices(days, day))
        self.hour = discord.ui.Select(
            options=_choices([(f"{h}h", h) for h in HOURS], hour),
            placeholder="Hora", required=False, min_values=0)
        self.minute = discord.ui.Select(
            options=_choices([(f":{m}", m) for m in MINUTES], minute),
            placeholder="Minuto (vazio = :00)", required=False, min_values=0)
        self.day_label = discord.ui.Label(text=f"Dia no {label}", component=self.day)
        for item in (self.day_label,
                     discord.ui.Label(text="Hora (São Paulo)", component=self.hour),
                     discord.ui.Label(text="Minuto", component=self.minute)):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        day, hour, minute = (s.values[0] if s.values else ""
                             for s in (self.day, self.hour, self.minute))
        try:
            schedule = picked_schedule(day, hour, minute, utcnow(), now_wins=self.now_wins)
        except ScheduleError as e:
            await interaction.followup.send(str(e)[:2000], ephemeral=True)
            return
        except (ValueError, OverflowError):  # valores inesperados não vazam
            await interaction.followup.send(SCHEDULE_HINT, ephemeral=True)
            return
        try:
            msg = await self.apply(schedule)
        except Exception as e:
            log.exception("horário do clipe %s falhou", self.candidate_id)
            msg = f"Erro: {e}"
        await interaction.followup.send(msg[:2000], ephemeral=True)

    async def apply(self, schedule: datetime | None) -> str:
        raise NotImplementedError


class ApproveModal(ScheduleModal, title="Aprovar clipe"):
    """YouTube e TikTok (Zernio) agendam; as outras plataformas saem na hora."""

    def __init__(self, desk: ApprovalDesk, candidate_id: int, now: datetime | None = None):
        now = now or utcnow()
        super().__init__(desk, candidate_id, now, day_options(now), day="now")

    async def apply(self, schedule: datetime | None) -> str:
        return await self.desk.handle("approve", self.candidate_id, schedule=schedule)


class RescheduleModal(ScheduleModal, title="Reagendar post"):
    """Começa no horário atual; "Agora" publica o vídeo programado na hora."""

    now_wins = True

    def __init__(self, desk: ApprovalDesk, candidate_id: int, now: datetime | None = None):
        now = now or utcnow()
        current = desk.current_schedule(candidate_id)
        local = current.astimezone(TZ) if current else None
        days = [("Agora (publicar já)", "now"), *day_options(now)[1:]]
        super().__init__(desk, candidate_id, now, days,
                         day=f"{local:%d/%m/%Y}" if local else "",
                         hour=f"{local:%H}" if local else "",
                         minute=f"{local:%M}" if local else "")

    async def apply(self, schedule: datetime | None) -> str:
        return await self.desk.reschedule(self.candidate_id, schedule)


_BUTTONS = (("✅ Aprovar", "approve", discord.ButtonStyle.success),
            ("✏️ Editar", "edit", discord.ButtonStyle.secondary),
            ("❌ Descartar", "discard", discord.ButtonStyle.danger))


class DiscordJobNotifier:
    """Progresso do sob demanda na thread da mensagem original."""

    def __init__(self, bot: DiscordBot):
        self.bot = bot
        self._last: dict[int, str] = {}

    async def _channel(self, channel_id):
        return (self.bot.client.get_channel(channel_id)
                or await self.bot.client.fetch_channel(channel_id))

    async def progress(self, job, text):
        if not job.get("thread_id") or not job.get("status_message_id"):
            return
        if self._last.get(job["id"]) == text:
            return
        await asyncio.wait_for(self.bot._ready.wait(), timeout=120)
        thread = await self._channel(job["thread_id"])
        msg = await thread.fetch_message(job["status_message_id"])
        await msg.edit(content=None, embed=to_discord_embed(thread_status(job["id"], text)),
                       view=cancel_view(job["id"]))
        self._last[job["id"]] = text

    async def cancelled(self, job):
        """Troca o ⏳ por 🛑 na mensagem do link e apaga a thread do job."""
        try:  # no arranque o sweep roda antes do login: espera o Discord conectar
            await asyncio.wait_for(self.bot._ready.wait(), timeout=120)
        except asyncio.TimeoutError:
            log.warning("Discord indisponível: job %s cancelado sem limpar a thread",
                        job.get("id"))
            return
        try:
            if job.get("channel_id") and job.get("message_id"):
                channel = await self._channel(job["channel_id"])
                msg = await channel.fetch_message(job["message_id"])
                try:
                    await msg.remove_reaction("⏳", self.bot.client.user)
                except discord.HTTPException:
                    pass
                await msg.add_reaction("🛑")
        except Exception as e:
            log.warning("reação do job %s não trocada: %s", job.get("id"), e)
        try:
            if job.get("thread_id"):
                await remove_thread(await self._channel(job["thread_id"]))
        except Exception as e:
            log.warning("thread do job %s não removida: %s", job.get("id"), e)
        self._last.pop(job["id"], None)

    async def finished(self, job, ok, text):
        """Apaga a thread e troca o ⏳ pelo resultado na mensagem do link: o resultado
        fica no cartão do #jobs."""
        try:
            await asyncio.wait_for(self.bot._ready.wait(), timeout=120)
        except asyncio.TimeoutError:
            log.warning("Discord indisponível: job %s terminou sem limpar a thread",
                        job.get("id"))
            return
        try:
            if job.get("thread_id"):
                await remove_thread(await self._channel(job["thread_id"]))
        except Exception as e:
            log.warning("thread do job %s não removida: %s", job.get("id"), e)
        try:
            if job.get("channel_id") and job.get("message_id"):
                channel = await self._channel(job["channel_id"])
                msg = await channel.fetch_message(job["message_id"])
                try:
                    await msg.remove_reaction("⏳", self.bot.client.user)
                except discord.HTTPException:
                    pass
                await msg.add_reaction("✅" if ok else "❌")
        except Exception as e:
            log.warning("reação do job %s não trocada: %s", job.get("id"), e)
        self._last.pop(job["id"], None)


class DiscordApprovalTransport:
    """Cards do #para-aprovar. Os botões são tratados em DiscordBot.on_interaction pelo
    custom_id, então continuam funcionando depois de um reinício do app."""

    def __init__(self, bot: DiscordBot, role_id: int = 0):
        self.bot = bot
        self.role_id = role_id  # cargo marcado em cada card novo (0 = ninguém)

    @staticmethod
    def _view(candidate_id: int) -> discord.ui.View:
        view = discord.ui.View(timeout=None)
        for label, action, style in _BUTTONS:
            view.add_item(discord.ui.Button(label=label, style=style,
                                            custom_id=approval_custom_id(action, candidate_id)))
        return view

    @staticmethod
    def _retry_view(candidate_id: int, platforms: tuple[str, ...]) -> discord.ui.View:
        view = discord.ui.View(timeout=None)
        for name in platforms:
            view.add_item(discord.ui.Button(
                label=f"🔁 {PANEL_LABEL.get(name, name)}", style=discord.ButtonStyle.secondary,
                custom_id=approval_custom_id(f"retry-{name}", candidate_id)))
        return view

    async def post(self, text, video, link, candidate_id, buttons):
        channel = await self.bot.approval_channel()
        body = (f"🔗 vídeo: {link}\n" if link else "") + text  # o link nunca é cortado
        kwargs = {}
        if video is not None:
            kwargs["file"] = discord.File(str(video))
        if buttons:
            kwargs["view"] = self._view(candidate_id)
        roles = []
        # na série, só o card com os botões marca
        if self.role_id and buttons:
            body = f"<@&{self.role_id}>\n{body}"
            roles = [discord.Object(id=self.role_id)]
        # o título vem do vídeo e da IA: nada nele pode notificar alguém
        kwargs["allowed_mentions"] = discord.AllowedMentions(
            everyone=False, users=False, roles=roles)
        msg = await channel.send(body[:2000], **kwargs)
        return msg.id

    async def edit(self, message_id, candidate_id, text, buttons, retry=()):
        channel = await self.bot.approval_channel()
        msg = await channel.fetch_message(message_id)
        if buttons:
            view = self._view(candidate_id)
        elif retry:
            view = self._retry_view(candidate_id, retry)
        else:
            view = None
        await msg.edit(content=text[:2000], view=view)

    @staticmethod
    def _record_view(candidate_id: int, retry, delete_button: bool,
                     reschedule_button: bool = False):
        buttons = []
        for n in retry:  # "plataforma" (clipe único) ou (id da parte, plataforma, nº da parte)
            if isinstance(n, tuple):
                pid, name, part = n
                buttons.append((f"🔁 P{part} {PANEL_LABEL.get(name, name)}",
                                approval_custom_id(f"retry-{name}", pid)))
            else:
                buttons.append((f"🔁 {PANEL_LABEL.get(n, n)}",
                                approval_custom_id(f"retry-{n}", candidate_id)))
        if reschedule_button:
            buttons.append(("🕒 Reagendar", approval_custom_id("resched", candidate_id)))
        if delete_button:
            buttons.append(("🗑️ Apagar post", f"del:{candidate_id}"))
        return buttons_view(buttons)

    async def delete_card(self, message_id):
        try:
            async def _do():
                channel = await self.bot.approval_channel()
                msg = await channel.fetch_message(message_id)
                await msg.delete()
            await asyncio.wait_for(_do(), EMBED_TIMEOUT)
        except discord.NotFound:
            pass
        except Exception as e:
            log.warning("card %s não apagado: %s", message_id, e)

    async def post_record(self, channel, embed, candidate_id, retry=(), delete_button=False):
        try:
            async def _do():
                target = await self.bot._channel_named(channel)
                msg = await target.send(
                    embed=to_discord_embed(embed),
                    view=self._record_view(candidate_id, retry, delete_button))
                return msg.id
            return await asyncio.wait_for(_do(), EMBED_TIMEOUT)
        except Exception as e:
            log.warning("registro #%s não postado em %s: %s", candidate_id, channel, e)
            return 0

    async def edit_record(self, channel, message_id, embed, candidate_id, retry=(),
                          delete_button=False, reschedule_button=False):
        try:
            async def _do():
                target = await self.bot._channel_named(channel)
                msg = await target.fetch_message(message_id)
                await msg.edit(content=None, embed=to_discord_embed(embed),
                               view=self._record_view(candidate_id, retry, delete_button,
                                                      reschedule_button))
            await asyncio.wait_for(_do(), EMBED_TIMEOUT)
        except Exception as e:
            log.warning("registro #%s não editado em %s: %s", candidate_id, channel, e)
