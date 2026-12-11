from liveclips.control.panel import Panel
from liveclips.control.runtime import RuntimeSettings
from liveclips.core.config import load_settings


def make(db, configured=("instagram", "tiktok"), **env):
    rt = RuntimeSettings(db, load_settings(env))
    panel = Panel(rt, list(configured), lambda: [("📥 Fila de aprovação", "2 aguardando")])
    return panel, rt


def test_state_has_an_embed_with_the_same_numbers(db):
    panel, rt = make(db)
    s = panel.state()
    fields = {n: v for n, v, _ in s.embed.fields}
    assert fields["Publicação"] == "▶️ ativa" and fields["Plataformas"] == "Reels, TikTok"
    assert fields["Nota mínima"] == "7" and fields["Clipes por live"] == "5"
    assert fields["📥 Fila de aprovação"] == "2 aguardando"
    assert "2 aguardando" in s.text and "5 por live" in s.text


def test_state_reflects_runtime(db):
    panel, rt = make(db)
    s = panel.state()
    assert not s.paused
    assert s.min_score == 7.0
    assert ("youtube", True, False) in s.platforms and ("tiktok", True, True) in s.platforms
    assert "Automático" not in s.text and "2 aguardando" in s.text


async def test_toggle_pause(db):
    panel, rt = make(db)
    await panel.handle("pause", [])
    assert rt.paused() is True
    await panel.handle("pause", [])
    assert rt.paused() is False


async def test_score_and_platforms(db):
    panel, rt = make(db)
    await panel.handle("score", ["7"])
    await panel.handle("plat-tiktok", [])
    assert rt.min_score() == 7.0
    assert rt.platform_enabled("tiktok") is False
    assert "não configurado" in await panel.handle("plat-youtube", [])
    assert rt.platform_enabled("youtube") is True  # não mexe no que não está configurado


async def test_bad_values_are_explained(db):
    panel, rt = make(db)
    assert "Ação desconhecida" in await panel.handle("explode", [])
    assert "Ação desconhecida" in await panel.handle("auto", [])
    assert "inválid" in (await panel.handle("score", ["muito"])).lower()


async def test_top_n_is_shown_and_changed(db):
    panel, rt = make(db)
    assert panel.state().top_n == 5 and "5 por live" in panel.state().text
    assert "8" in await panel.handle("topn", ["8"])
    assert rt.top_n() == 8
    assert "inválid" in (await panel.handle("topn", ["0"])).lower()
