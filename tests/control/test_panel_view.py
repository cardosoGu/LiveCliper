from liveclips.control.discord_bot import build_panel_view, build_platforms_view
from liveclips.control.panel import PanelState


def state(**kw):
    base = dict(text="t", paused=False, min_score=6.0, top_n=5,
                platforms=[("instagram", True, True), ("youtube", True, False),
                           ("tiktok", False, True)])
    base.update(kw)
    return PanelState(**base)


def test_panel_view_has_controls_with_current_values():
    view = build_panel_view(state())
    ids = [c.custom_id for c in view.children]
    assert ids == ["panel:pause", "panel:score", "panel:topn"]
    score = view.children[1]
    assert next(o for o in score.options if o.default).value == "6"


def test_platforms_view_marks_state_and_disables_unconfigured():
    view = build_platforms_view(state())
    by_id = {c.custom_id: c for c in view.children}
    assert by_id["panel:plat-instagram"].label == "Reels ✅"
    assert by_id["panel:plat-tiktok"].label == "TikTok ⚪"
    assert by_id["panel:plat-youtube"].disabled is True


def test_topn_select_marks_current_value():
    view = build_panel_view(state(top_n=8))
    topn = next(c for c in view.children if c.custom_id == "panel:topn")
    assert next(o for o in topn.options if o.default).value == "8"


def test_finished_view_offers_the_reserve_only_when_there_is_one():
    from liveclips.control.discord_bot import RESERVE_JOB_PREFIX, finished_view
    ids = [c.custom_id for c in finished_view(12, reserve=3).children]
    assert f"{RESERVE_JOB_PREFIX}12" in ids and "job:dismiss" in ids
    assert [c.custom_id for c in finished_view(12, reserve=0).children] == ["job:dismiss"]
