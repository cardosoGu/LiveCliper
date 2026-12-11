from datetime import datetime, timedelta, timezone

from factories import make_candidate
from liveclips.ai.verdict import Verdict
from liveclips.control import embeds as E
from liveclips.publishing.platforms import PostResult

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
JOB = {"id": 7, "url": "https://youtu.be/x", "title": "Live do Fulano",
       "created_at": (NOW - timedelta(minutes=5, seconds=3)).isoformat()}
V = Verdict(score=8, safe=True, reason="caos", title="Explodiu", caption="c", hashtags=[])


def fields(e):
    return {n: v for n, v, _ in e.fields}


def test_duration_formats():
    assert E.fmt_duration(7) == "7 s"
    assert E.fmt_duration(303) == "5 min 03 s"
    assert E.fmt_duration(3 * 3600 + 120) == "3 h 02 min"
    assert E.fmt_duration(-5) == "0 s"


def test_job_card_running():
    e = E.job_card(JOB, "running", "✂️ recortando 3/10…", NOW)
    assert e.color == E.BLUE and e.title == "Live do Fulano" and e.url == JOB["url"]
    assert e.footer == "job #7"
    f = fields(e)
    assert f["Etapa"] == "✂️ recortando 3/10…" and f["Duração"] == "5 min 03 s"
    assert f["Início"].startswith("<t:") and "Resultado" not in f


def test_job_card_states_and_result():
    assert E.job_card(JOB, "done", "concluído", NOW, "5 cortes").color == E.GREEN
    assert E.job_card(JOB, "failed", "falhou", NOW, "erro").color == E.RED
    assert E.job_card(JOB, "cancelled", "cancelado", NOW).color == E.GRAY
    assert fields(E.job_card(JOB, "done", "concluído", NOW, "5 cortes"))["Resultado"] == "5 cortes"


def test_job_card_title_falls_back_to_url_and_is_cut():
    job = {**JOB, "title": ""}
    assert E.job_card(job, "running", "x", NOW).title == JOB["url"]
    assert len(E.job_card({**JOB, "title": "a" * 400}, "running", "x", NOW).title) == 256


def test_notice_levels():
    assert E.notice("error", "t", "d").color == E.RED
    assert E.notice("warn", "t", "d").color == E.YELLOW
    assert E.notice("ok", "t", "d").color == E.GREEN
    assert E.notice("info", "t", "d").color == E.BLUE
    assert E.notice("off", "t", "d").color == E.GRAY
    assert E.notice("ok", "t", "x" * 5000).description == "x" * 4000


def test_thread_status():
    e = E.thread_status(7, "🧠 avaliando 3/16")
    assert e.color == E.BLUE and e.description == "🧠 avaliando 3/16" and e.footer == "job #7"


def test_published_complete_partial_and_failed():
    c = make_candidate(ai_score=8.0)
    ok = E.published_embed(c, V, [PostResult("instagram", "m1", "https://ig/m1")], [],
                           "twitch.tv/gaules")
    assert ok.color == E.GREEN and ok.title == "✅ Publicado" and ok.description == "Explodiu"
    assert "[Reels](https://ig/m1)" in fields(ok)["Reels"] or "https://ig/m1" in fields(ok)["Reels"]
    assert fields(ok)["Nota"] == "8.0" and ok.footer == "twitch.tv/gaules"
    partial = E.published_embed(c, V, [PostResult("instagram", "m1", "https://ig/m1")],
                                ["youtube: cota"], "twitch.tv/gaules")
    assert partial.color == E.YELLOW and "youtube: cota" in fields(partial)["Falhas"]
    failed = E.published_embed(c, V, [], ["instagram: erro"], "twitch.tv/gaules")
    assert failed.color == E.RED and failed.title == "❌ Falhou ao publicar"


def test_published_tiktok_draft_is_explained():
    c = make_candidate(ai_score=8.0)
    e = E.published_embed(c, V, [PostResult("tiktok", "v_inbox_file~abc", "")], [], "x")
    assert fields(e)["TikTok"] == "📥 na caixa de entrada do app"
    private = E.published_embed(c, V, [PostResult("youtube", "yid", "")], [], "x")
    assert fields(private)["Shorts"] == "🔒 enviado (privado)"


def test_panel_embed():
    e = E.panel_embed(False, ["Reels", "TikTok"], 7.0, 5, [("📥 Fila de aprovação", "2 aguardando")])
    f = fields(e)
    assert e.color == E.GREEN and f["Publicação"] == "▶️ ativa"
    assert f["Plataformas"] == "Reels, TikTok" and f["Nota mínima"] == "7"
    assert f["Clipes por live"] == "5" and f["📥 Fila de aprovação"] == "2 aguardando"
    paused = E.panel_embed(True, [], 7.5, 3, [])
    assert paused.color == E.YELLOW and fields(paused)["Plataformas"] == "nenhuma"
    assert fields(paused)["Nota mínima"] == "7.5"


def test_approved_record_shows_status_and_links():
    c = make_candidate(ai_score=8.5, title="Podcast", start_s=125.0)
    e = E.approved_record(c, V, ["Reels ✅ https://ig/m1"], "🔗 Podcast · 02:05")
    assert e.color == E.GREEN and e.title == "✅ Explodiu" and e.footer.startswith("nota 8.5")
    assert "Reels ✅" in fields(e)["Publicação"] and fields(e)["Origem"] == "🔗 Podcast · 02:05"
    waiting = E.approved_record(c, V, [], "o")
    assert waiting.color == E.BLUE and fields(waiting)["Publicação"] == "na fila de publicação"
    failed = E.approved_record(c, V, ["Reels ✅ x"], "o", failures="Shorts: cota")
    assert failed.color == E.YELLOW and fields(failed)["Falhas"] == "Shorts: cota"


def test_rejected_record_shows_the_reason():
    c = make_candidate(ai_score=6.0)
    e = E.rejected_record(c, V, "sem contexto", "🔗 Podcast · 02:05")
    assert e.color == E.RED and e.title == "❌ Explodiu"
    assert fields(e)["Motivo"] == "sem contexto" and fields(e)["Origem"] == "🔗 Podcast · 02:05"
    assert fields(E.rejected_record(c, V, "", "o"))["Motivo"] == "sem motivo informado"
    assert len(fields(E.rejected_record(c, V, "x" * 2000, "o"))["Motivo"]) == 1000


def test_approved_record_shows_the_schedule():
    c = make_candidate(ai_score=8.0)
    waiting = E.approved_record(c, V, [], "o", scheduled="12/12 18:00")
    assert fields(waiting)["Publicação"] == "🕒 agendado para 12/12 18:00" and waiting.color == E.BLUE
