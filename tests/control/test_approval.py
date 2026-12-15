from datetime import timedelta
from pathlib import Path

from factories import make_candidate
from liveclips.ai.verdict import Verdict
from liveclips.control.approval import ApprovalDesk, approval_custom_id, parse_custom_id
from liveclips.control.runtime import RuntimeSettings
from liveclips.core.config import load_settings
from liveclips.core.models import State

V = Verdict(score=7.5, safe=True, reason="reação absurda", title="ELE CAIU?",
            caption="olha isso", hashtags=["#twitch"])


class FakeTransport:
    def __init__(self):
        self.posts = []
        self.edits = []
        self.deleted = []
        self.records = []
        self.record_edits = []
        self.reschedule_buttons = []

    async def delete_card(self, message_id):
        self.deleted.append(message_id)

    async def post_record(self, channel, embed, candidate_id, retry=(), delete_button=False):
        self.records.append((channel, embed, candidate_id, retry, delete_button))
        return 2000 + len(self.records)

    async def edit_record(self, channel, message_id, embed, candidate_id, retry=(),
                          delete_button=False, reschedule_button=False):
        self.reschedule_buttons.append(reschedule_button)
        self.record_edits.append((channel, message_id, embed, candidate_id, retry, delete_button))

    async def post(self, text, video, link, candidate_id, buttons):
        self.posts.append((candidate_id, text, video, link, buttons))
        return 1000 + len(self.posts)

    async def edit(self, message_id, candidate_id, text, buttons, retry=()):
        self.edits.append((message_id, candidate_id, text, buttons, retry))


def make_desk(db, tmp_path, size=10, limit_mb=10.0, render_ok=True, shrink_size=5, **env):
    cfg = load_settings(env)
    rt = RuntimeSettings(db, cfg)
    t = FakeTransport()
    renders = []

    async def render(c, verdict):
        renders.append(verdict.title)
        if not render_ok:
            c.state = State.FAILED
            db.update(c)
            return False
        final = tmp_path / str(c.id) / "final.mp4"
        final.parent.mkdir(parents=True, exist_ok=True)
        final.write_bytes(b"x" * size)
        c.vertical_path = str(final)
        db.update(c)
        return True

    async def shrink(src, dst):
        dst.write_bytes(b"s" * shrink_size)
        return dst

    async def expose(path):
        return "https://tunel.example/media/final.mp4"

    desk = ApprovalDesk(db, rt, t, render, shrink, expose, ["instagram", "tiktok"],
                        upload_limit_mb=limit_mb)
    desk.renders = renders
    return desk, t, rt


def awaiting(db, **kw):
    c = make_candidate(state=State.AWAITING_APPROVAL, ai_score=7.5, ai_json=V.model_dump_json(),
                       **kw)
    db.insert_candidate(c)
    return c


def test_custom_ids_roundtrip():
    assert parse_custom_id(approval_custom_id("approve", 42)) == ("approve", 42)
    assert parse_custom_id("del:42") is None
    assert parse_custom_id("appr:explode:42") is None


async def test_tick_posts_card_once_with_video_and_buttons(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    assert await desk.tick() == 1
    assert await desk.tick() == 0  # não posta de novo
    cid, text, video, link, buttons = t.posts[0]
    assert cid == c.id and buttons and link is None and video.name == "final.mp4"
    assert "ELE CAIU?" in text and "7.5" in text and "reação absurda" in text
    assert "Reels" in text and "TikTok" in text
    assert db.get(c.id).approval_message_id == 1001


async def test_big_video_is_shrunk_then_linked(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path, size=3 * 1024 * 1024, limit_mb=1.0,
                           shrink_size=2 * 1024 * 1024)
    awaiting(db)
    await desk.tick()
    _, _, video, link, _ = t.posts[0]
    assert video is None and link == "https://tunel.example/media/final.mp4"


async def test_shrunk_video_is_attached_when_it_fits(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path, size=3 * 1024 * 1024, limit_mb=1.0, shrink_size=10)
    awaiting(db)
    await desk.tick()
    assert t.posts[0][2].name == "discord.mp4"


async def test_render_failure_posts_nothing(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path, render_ok=False)
    c = awaiting(db)
    assert await desk.tick() == 0 and t.posts == []
    assert db.get(c.id).state is State.FAILED


async def test_approve_and_discard(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    a, d = awaiting(db, clip_id="a"), awaiting(db, clip_id="d")
    await desk.tick()
    assert "fila" in await desk.handle("approve", a.id)
    assert db.get(a.id).state is State.APPROVED
    assert "Descartado" in await desk.handle("discard", d.id)
    assert db.get(d.id).state is State.DISCARDED
    assert not (tmp_path / str(d.id)).exists()  # arquivos apagados
    assert "já foi decidido" in await desk.handle("approve", a.id)
    # cada decisão vira exemplo para a IA (a série conta uma vez)
    fb = {r["candidate_id"]: r for r in db.recent_feedback("aprovado", 10)}
    assert set(fb) == {a.id} and fb[a.id]["title"] == V.title
    assert [r["candidate_id"] for r in db.recent_feedback("descartado", 10)] == [d.id]
    # o card sai do #para-aprovar e a decisão vira registro
    assert len(t.deleted) == 2
    assert {r[0] for r in t.records} == {"aprovados", "reprovados"}


async def test_edit_rerenders_with_new_title(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    msg = await desk.edit(c.id, "  caiu de novo?  ", "nova legenda")
    assert "Salvo" in msg
    got = db.get(c.id)
    assert Verdict.model_validate_json(got.ai_json).title == "CAIU DE NOVO?"
    assert got.approval_message_id is None and got.vertical_path is None
    assert t.edits[-1][3] is False and "Editado" in t.edits[-1][2]
    await desk.tick()  # novo card com o vídeo refeito
    assert desk.renders[-1] == "CAIU DE NOVO?" and len(t.posts) == 2
    assert "O título não pode ficar vazio." == await desk.edit(c.id, "   ", "x")


async def test_status_after_publication_lists_platforms(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    db.record_publication(c.id, "instagram", "ig1", "https://ig/p/1", got.created_at)
    db.record_publication(c.id, "tiktok", "tt1", "", got.created_at)
    got.state = State.PUBLISHED
    db.update(got)
    await desk.on_status(got)
    text = desk.status_line(db.get(c.id))
    assert "Reels ✅ https://ig/p/1" in text and "TikTok 📥 rascunho" in text
    fields = str(t.record_edits[-1][2].fields)
    assert "https://ig/p/1" in fields and "caixa de entrada" in fields


async def test_one_broken_card_does_not_block_the_others(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    broken = set()

    async def post(text, video, link, candidate_id, buttons):
        if candidate_id in broken:
            raise RuntimeError("discord fora do ar")
        return await FakeTransport.post(t, text, video, link, candidate_id, buttons)

    t.post = post
    bad, good = awaiting(db, clip_id="bad"), awaiting(db, clip_id="good")
    broken.add(bad.id)
    assert await desk.tick() == 1
    assert db.get(good.id).approval_message_id == 1001
    assert db.get(bad.id).approval_message_id is None
    assert db.get(bad.id).state is State.AWAITING_APPROVAL


async def test_new_card_posted_even_with_many_pending_cards(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    for i in range(60):
        c = awaiting(db, clip_id=f"twitch:{i}")
        c.approval_message_id = 500 + i
        db.update(c)
    new = awaiting(db, clip_id="twitch:novo", rank=0)
    assert await desk.tick() == 1
    assert t.posts[0][0] == new.id


async def test_failed_platform_gets_retry_button(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    calls = []

    async def retry(c, platform):
        calls.append((c.id, platform))
        return "🔁 reenviado"

    desk.retry = retry
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    db.record_publication(c.id, "instagram", "ig1", "https://ig/p/1", got.created_at)
    got.state, got.reason = State.PUBLISHED, "tiktok: token vencido"
    db.update(got)
    await desk.on_status(got)
    _, _, embed, cid, retry_btns, _ = t.record_edits[-1]
    assert "TikTok: token vencido" in str(embed.fields) and retry_btns == ("tiktok",)
    assert desk.failed_platforms(got) == ["tiktok"]
    assert await desk.handle("retry-tiktok", c.id) == "🔁 reenviado"
    assert calls == [(c.id, "tiktok")]


async def test_retry_only_for_published_clips(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    assert "não foi publicado" in await desk.handle("retry-tiktok", c.id)


def _published_with_failure(db, desk):
    c = awaiting(db)
    got = db.get(c.id)
    got.state, got.reason = State.PUBLISHED, "tiktok: token vencido"
    db.update(got)
    return c


async def test_retry_for_platform_not_failed_is_refused(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    calls = []

    async def retry(c, platform):
        calls.append(platform)
        return "ok"

    desk.retry = retry
    c = _published_with_failure(db, desk)
    assert "não está com falha" in await desk.handle("retry-instagram", c.id)
    assert calls == []


async def test_concurrent_retry_is_refused(db, tmp_path):
    import asyncio
    desk, t, _ = make_desk(db, tmp_path)
    gate, calls = asyncio.Event(), []

    async def retry(c, platform):
        calls.append(platform)
        await gate.wait()
        return "ok"

    desk.retry = retry
    c = _published_with_failure(db, desk)
    first = asyncio.create_task(desk.handle("retry-tiktok", c.id))
    await asyncio.sleep(0)
    second = await asyncio.wait_for(desk.handle("retry-tiktok", c.id), timeout=2)
    assert "já em andamento" in second
    gate.set()
    assert await first == "ok"
    assert calls == ["tiktok"]


async def test_ondemand_card_shows_video_and_time(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    awaiting(db, source="ondemand", title="Podpah #1049", start_s=5020.0, platform="youtube",
             channel="Podpah")
    await desk.tick()
    text = t.posts[0][1]
    assert "🔗 Podpah #1049 · 1:23:40" in text and "Automático" not in text


async def test_card_never_shows_age_warning(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db, title="Podpah #1049", start_s=60.0)
    desk.now_fn = lambda: c.created_at + timedelta(hours=5)
    await desk.tick()
    assert "⏰" not in t.posts[0][1] and "🔗 Podpah #1049 · " in t.posts[0][1]


# --- séries ---------------------------------------------------------------
RECAP = Verdict(score=7.5, safe=True, reason="r", title="PARTE 2", caption="leg2",
                hashtags=["#x"], series_recap="Até aqui: ele caiu")


def series(db, n=2, states=None):
    parts = []
    for i in range(1, n + 1):
        st = (states or {}).get(i, State.AWAITING_APPROVAL)
        v = V if i == 1 else RECAP
        c = make_candidate(state=st, ai_score=7.5, ai_json=v.model_dump_json(),
                           clip_id=f"s:{i}", series_id="ser1", part=i, parts=n)
        db.insert_candidate(c)
        parts.append(c)
    return parts


async def test_series_posts_one_card_and_parts_without_buttons(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    p1, p2 = series(db)
    assert await desk.tick() == 2
    assert await desk.tick() == 0
    assert [(p[0], p[4]) for p in t.posts] == [(p1.id, True), (p2.id, False)]
    assert "Série em 2 partes" in t.posts[0][1]
    assert t.posts[1][1].startswith("🎞️ Parte 2/2")
    assert db.get(p1.id).approval_message_id == 1001
    assert db.get(p2.id).approval_message_id == 1002


async def test_series_waits_for_all_parts(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    series(db, states={2: State.DETECTED})
    assert await desk.tick() == 0 and t.posts == []


async def test_series_render_failure_fails_whole_series(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path, render_ok=False)
    p1, p2 = series(db)
    assert await desk.tick() == 0 and t.posts == []
    assert db.get(p1.id).state is State.FAILED and db.get(p2.id).state is State.FAILED


async def test_series_approve_applies_to_all(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    p1, p2 = series(db)
    await desk.tick()
    await desk.handle("approve", p1.id)
    assert db.get(p1.id).state is State.APPROVED and db.get(p2.id).state is State.APPROVED
    assert len(t.deleted) == 2 and len(t.records) == 1


async def test_series_discard_applies_to_all(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    p1, p2 = series(db)
    await desk.tick()
    await desk.handle("discard", p2.id)
    assert db.get(p1.id).state is State.DISCARDED and db.get(p2.id).state is State.DISCARDED
    assert not (tmp_path / str(p1.id)).exists() and not (tmp_path / str(p2.id)).exists()
    assert len(t.deleted) == 2 and [r[0] for r in t.records] == ["reprovados"]


async def test_series_edit_resets_all_and_reposts(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    p1, p2 = series(db)
    await desk.tick()
    assert "Salvo" in await desk.edit(p1.id, "NOVO", "nova leg")
    g1, g2 = db.get(p1.id), db.get(p2.id)
    assert g1.approval_message_id is None and g2.approval_message_id is None
    assert g1.vertical_path is None and g2.vertical_path is None
    v1 = Verdict.model_validate_json(g1.ai_json)
    v2 = Verdict.model_validate_json(g2.ai_json)
    assert v1.title == "NOVO" and v2.title == "PARTE 2" and v2.series_recap == "Até aqui: ele caiu"
    assert v1.caption == v2.caption == "nova leg"
    assert sum("Editado" in e[2] for e in t.edits) == 2
    assert await desk.tick() == 2 and len(t.posts) == 4


async def test_series_status_line_tiktok_hint(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    p1, p2 = series(db)
    await desk.tick()
    for p in (p1, p2):
        db.record_publication(p.id, "tiktok", "tt", "", p.created_at)
        g = db.get(p.id)
        g.state = State.PUBLISHED
        db.update(g)
    assert "TikTok: publique as partes do app na ordem 2 → 1" in desk.status_line(db.get(p1.id))
    assert "publique as partes" not in desk.status_line(db.get(p2.id))


async def test_series_edit_survives_discord_failure(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    p1, p2 = series(db)
    await desk.tick()

    async def boom(*a, **k):
        raise RuntimeError("404 mensagem apagada")

    t.edit = boom
    await desk.edit(p1.id, "NOVO", "leg")
    assert db.get(p1.id).approval_message_id is None and db.get(p2.id).approval_message_id is None
    assert await desk.tick() == 2 and len(t.posts) == 4


async def test_series_orphan_part_is_reposted_alone_without_buttons(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    p1, p2 = series(db)
    fail = {"on": True}

    async def post(text, video, link, candidate_id, buttons):
        if candidate_id == p2.id and fail["on"]:
            raise RuntimeError("discord fora do ar")
        return await FakeTransport.post(t, text, video, link, candidate_id, buttons)

    t.post = post
    await desk.tick()
    assert db.get(p1.id).approval_message_id is not None
    assert db.get(p2.id).approval_message_id is None
    fail["on"] = False
    assert await desk.tick() == 1
    assert t.posts[-1][0] == p2.id and t.posts[-1][4] is False
    assert [p[0] for p in t.posts].count(p1.id) == 1


async def test_series_approve_from_part_2_approves_all(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    p1, p2 = series(db)
    await desk.tick()
    await desk.handle("approve", p2.id)
    assert db.get(p1.id).state is State.APPROVED and db.get(p2.id).state is State.APPROVED


async def test_discard_with_reason_is_saved_for_the_ai(db, tmp_path):
    desk, _, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    assert "Descartado" in await desk.handle("discard", c.id, note="  sem desfecho  ")
    assert db.get(c.id).reason == "descartado no Discord: sem desfecho"
    (row,) = db.recent_feedback("descartado", 10)
    assert row["note"] == "sem desfecho" and row["ai_score"] == 7.5


async def test_job_ready_is_announced_once_when_the_last_card_is_posted(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    ready = []

    async def on_ready(job_id, n):
        ready.append((job_id, n))

    desk.on_job_ready = on_ready
    jid = db.create_job("u", "", None, None)
    awaiting(db, clip_id="a", job_id=jid)
    awaiting(db, clip_id="b", job_id=jid)
    await desk.tick()
    assert ready == [(jid, 2)]
    await desk.tick()
    assert ready == [(jid, 2)]  # nunca duas vezes


async def test_job_ready_waits_while_a_promoted_cut_has_no_card(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path, render_ok=True)
    ready = []

    async def on_ready(job_id, n):
        ready.append((job_id, n))

    desk.on_job_ready = on_ready
    jid = db.create_job("u", "", None, None)
    awaiting(db, clip_id="a", job_id=jid)
    awaiting(db, clip_id="b", job_id=jid)
    original = desk.render
    calls = []

    async def render_once(c, verdict):
        calls.append(c.id)
        if len(calls) == 2:
            raise RuntimeError("render quebrou")
        return await original(c, verdict)

    desk.render = render_once
    await desk.tick()
    assert ready == []  # o segundo ainda não tem card
    desk.render = original
    await desk.tick()
    assert ready == [(jid, 2)]


async def test_clip_without_a_job_never_announces(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    ready = []

    async def on_ready(job_id, n):
        ready.append(job_id)

    desk.on_job_ready = on_ready
    awaiting(db, clip_id="solo")
    await desk.tick()
    assert ready == []


async def test_job_ready_failure_does_not_break_the_tick(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)

    async def boom(job_id, n):
        raise RuntimeError("Discord fora")

    desk.on_job_ready = boom
    jid = db.create_job("u", "", None, None)
    awaiting(db, clip_id="a", job_id=jid)
    assert await desk.tick() == 1


# --- registros em #aprovados / #reprovados -----------------------------------
async def test_approve_removes_the_card_and_posts_a_record(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    card = db.get(c.id).approval_message_id
    assert await desk.handle("approve", c.id) == "✅ Aprovado: entrou na fila."
    assert t.deleted == [card]
    [(channel, embed, cid, retry, delete)] = t.records
    assert channel == "aprovados" and cid == c.id and embed.title.startswith("✅")
    got = db.get(c.id)
    assert got.record_message_id == 2001 and got.approval_message_id is None


async def test_discard_posts_a_record_with_the_reason(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("discard", c.id, note="precisa de contexto")
    [(channel, embed, *_)] = t.records
    assert channel == "reprovados"
    assert "precisa de contexto" in str(embed.fields)
    assert t.deleted and db.get(c.id).record_message_id == 2001


async def test_discard_without_reason_says_so(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("discard", c.id)
    assert "sem motivo informado" in str(t.records[0][1].fields)


async def test_series_approve_makes_one_record_and_deletes_every_card(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    sid = "s1"
    for n in (1, 2):
        awaiting(db, clip_id=f"p{n}", series_id=sid, part=n, parts=2)
    await desk.tick()
    ids = [p.approval_message_id for p in db.series_parts(sid)]
    await desk.handle("approve", db.series_parts(sid)[0].id)
    assert sorted(t.deleted) == sorted(ids) and len(t.records) == 1
    assert {p.record_message_id for p in db.series_parts(sid)} == {2001}


async def test_publication_status_edits_the_record(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    got.state = State.PUBLISHED
    db.update(got)
    db.record_publication(c.id, "instagram", "m1", "https://ig/m1", got.created_at)
    await desk.on_status(got)
    [(channel, mid, embed, cid, retry, delete)] = t.record_edits
    assert channel == "aprovados" and mid == 2001 and delete is True
    assert "https://ig/m1" in str(embed.fields) and retry == ()


async def test_failed_platform_gets_retry_button_on_the_record(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    got.state, got.reason = State.PUBLISHED, "tiktok: erro"
    db.update(got)
    db.record_publication(c.id, "instagram", "m1", "https://ig/m1", got.created_at)
    await desk.on_status(got)
    assert t.record_edits[-1][4] == ("tiktok",)
    assert "TikTok" in str(t.record_edits[-1][2].fields)


async def test_discord_failure_does_not_undo_the_decision(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()

    async def boom(*a, **k):
        raise RuntimeError("Discord fora")

    t.post_record = boom
    assert "Aprovado" in await desk.handle("approve", c.id)
    assert db.get(c.id).state is State.APPROVED
    assert t.deleted == [] and db.get(c.id).approval_message_id is not None


async def test_record_not_posted_keeps_the_card(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()

    async def lost(*a, **k):
        return 0

    t.post_record = lost
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    assert t.deleted == [] and got.approval_message_id == 1001 and got.record_message_id is None


async def test_double_click_on_approve_posts_one_record(db, tmp_path):
    import asyncio
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    r = await asyncio.gather(desk.handle("approve", c.id), desk.handle("approve", c.id))
    assert sorted(x.startswith("✅") for x in r) == [False, True]
    assert len(t.records) == 1 and len(t.deleted) == 1


async def test_old_card_without_record_is_still_edited_in_place(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    got = db.get(c.id)
    got.state = State.PUBLISHED
    db.update(got)
    await desk.on_status(got)
    assert t.edits and not t.record_edits


async def _approved_series(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    p1, p2 = series(db)
    await desk.tick()
    await desk.handle("approve", p1.id)
    return desk, t, p1, p2


def _publish(db, p, url=None, reason=None, platform="instagram"):
    g = db.get(p.id)
    g.state, g.reason = State.PUBLISHED, reason
    db.update(g)
    if url:
        db.record_publication(p.id, platform, f"m{p.id}", url, g.created_at)
    return g


async def test_series_record_lists_every_part(db, tmp_path):
    desk, t, p1, p2 = await _approved_series(db, tmp_path)
    await desk.on_status(_publish(db, p1, "https://ig/1"))
    await desk.on_status(_publish(db, p2, "https://ig/2"))
    _, _, embed, cid, retry, delete = t.record_edits[-1]
    fields = str(embed.fields)
    assert "Parte 1: Reels ✅ https://ig/1" in fields and "Parte 2: Reels ✅ https://ig/2" in fields
    assert cid == p1.id and retry == () and delete is True


async def test_series_part_two_failure_shows_on_record_with_its_retry(db, tmp_path):
    desk, t, p1, p2 = await _approved_series(db, tmp_path)
    await desk.on_status(_publish(db, p1, "https://ig/1"))
    await desk.on_status(_publish(db, p2, reason="instagram: token vencido"))
    _, _, embed, cid, retry, _ = t.record_edits[-1]
    assert "Parte 2: Reels: token vencido" in str(embed.fields)
    assert retry == ((p2.id, "instagram", 2),)
    assert embed.color == approved_record_color_failed()


def approved_record_color_failed():
    from liveclips.control.embeds import YELLOW
    return YELLOW


async def test_retry_from_the_record_updates_it(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)

    async def retry(cand, platform):
        g = db.get(cand.id)
        g.reason = None
        db.update(g)
        db.record_publication(cand.id, platform, "m2", "https://ig/ok", g.created_at)
        await desk.on_status(g)
        return "🔁 reenviado"

    desk.retry = retry
    await desk.on_status(_publish(db, c, reason="instagram: erro"))
    assert t.record_edits[-1][4] == ("instagram",)
    assert await desk.handle("retry-instagram", c.id) == "🔁 reenviado"
    _, mid, embed, _, rbtn, delete = t.record_edits[-1]
    assert mid == 2001 and rbtn == () and delete and "https://ig/ok" in str(embed.fields)


async def test_record_shows_last_failure_before_publication(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    g = db.get(c.id)
    g.reason = "sem vídeo no disco"
    db.update(g)
    await desk.on_status(g)
    embed = t.record_edits[-1][2]
    assert "sem vídeo no disco" in str(embed.fields) and t.record_edits[-1][4] == ()


async def test_discarded_clip_never_edits_the_approved_record(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    g = db.get(c.id)
    g.state = State.DISCARDED
    db.update(g)
    await desk.on_status(g)
    assert t.record_edits == [] and t.edits == []


async def test_record_line_for_a_scheduled_youtube_post(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    got.state = State.PUBLISHED
    got.publish_at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    db.update(got)
    db.record_publication(c.id, "youtube", "yid", "https://youtube.com/shorts/yid", got.created_at)
    await desk.on_status(got)
    text = str(t.record_edits[-1][2].fields)
    assert "🕒 agendado para 12/12 18:00" in text and "https://youtube.com/shorts/yid" in text


async def test_approve_with_schedule_saves_publish_at_and_says_so(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    msg = await desk.handle("approve", c.id, schedule=at)
    assert db.get(c.id).publish_at == at
    assert msg == "✅ Aprovado: YouTube agendado para 12/12 18:00; as outras plataformas saem agora."
    assert "agendado para 12/12 18:00" in str(t.records[0][1].fields)


async def test_series_approve_with_schedule_sets_every_part(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    for n in (1, 2):
        awaiting(db, clip_id=f"p{n}", series_id="s1", part=n, parts=2)
    await desk.tick()
    at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    await desk.handle("approve", db.series_parts("s1")[0].id, schedule=at)
    assert {p.publish_at for p in db.series_parts("s1")} == {at}


async def test_discard_ignores_schedule(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("discard", c.id, schedule=datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc))
    assert db.get(c.id).publish_at is None


async def test_approve_race_with_scheduler_snapshot_keeps_record_id(db, tmp_path):
    """O tick do scheduler durante o post do registro não pode apagar o id do registro."""
    import asyncio
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    snaps = []
    orig = t.post_record

    async def slow_post(*a, **k):
        snaps.append(db.by_state(State.APPROVED))  # o scheduler só enxerga APPROVED
        await asyncio.sleep(0)
        return await orig(*a, **k)

    t.post_record = slow_post
    await desk.handle("approve", c.id)
    assert snaps == [[]]  # durante o post o clipe ainda aguarda aprovação
    got = db.get(c.id)
    assert got.state is State.APPROVED
    assert got.record_message_id == 2001 and got.approval_message_id is None
    got.state = State.PUBLISHED  # _on_success do scheduler, depois
    db.update(got)
    assert db.get(c.id).record_message_id == 2001


async def test_double_approve_click_during_post_is_refused(db, tmp_path):
    import asyncio
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    orig = t.post_record
    second = []

    async def slow_post(*a, **k):
        second.append(await desk.handle("approve", c.id))
        await asyncio.sleep(0)
        return await orig(*a, **k)

    t.post_record = slow_post
    await desk.handle("approve", c.id)
    assert "já foi decidido" in second[0] and len(t.records) == 1


async def test_failed_record_post_still_changes_state_and_keeps_card(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()

    async def boom(*a, **k):
        raise RuntimeError("discord fora")

    t.post_record = boom
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    assert got.state is State.APPROVED and got.approval_message_id == 1001
    assert got.record_message_id is None and t.deleted == []


async def test_discard_saves_state_and_record_id_in_one_go(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("discard", c.id)
    got = db.get(c.id)
    assert got.state is State.DISCARDED and got.record_message_id == 2001
    assert got.approval_message_id is None and t.deleted == [1001]


async def test_scheduled_line_only_while_publish_at_is_in_the_future(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    got.state = State.PUBLISHED
    got.publish_at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    db.update(got)
    # publicado DEPOIS do horário: o YouTube publicou na hora, sem 🕒
    db.record_publication(c.id, "youtube", "yid", "https://youtube.com/shorts/yid",
                          datetime(2026, 12, 12, 22, 0, tzinfo=timezone.utc))
    await desk.on_status(got)
    text = str(t.record_edits[-1][2].fields)
    assert "🕒" not in text and "✅ https://youtube.com/shorts/yid" in text


async def test_no_agendado_when_youtube_cannot_schedule(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    desk.youtube_schedules = False
    c = awaiting(db)
    await desk.tick()
    at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    msg = await desk.handle("approve", c.id, schedule=at)
    assert "agendado" not in msg and "agendado" not in str(t.records[0][1].fields)
    assert "agendado" not in desk.status_line(db.get(c.id))
