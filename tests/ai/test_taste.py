from liveclips.ai.prompt import build_prompt
from liveclips.ai.verdict import Verdict
from liveclips.core.models import State
from liveclips.ai.taste import taste_block, titles_block
from liveclips.ondemand.topics import build_topics_prompt
from factories import make_candidate


def test_empty_db_gives_no_block(db):
    assert taste_block(db) == ""


def test_block_lists_approved_and_discarded_with_reason(db):
    db.record_feedback(1, "aprovado", "ELE VAI CONSEGUIR?", 7.5, "caos", "olha o carro voando")
    db.record_feedback(2, "descartado", "ESPERA O FINAL", 8.0, "reação", "bla " * 200,
                       note="precisa de contexto, ninguém entende")
    db.record_feedback(3, "descartado", "SEM MOTIVO", 6.0, "ok", "x")
    block = taste_block(db)
    assert "ELE VAI CONSEGUIR?" in block and "olha o carro voando" in block
    assert "precisa de contexto, ninguém entende" in block
    # descartes com motivo vêm antes dos sem motivo; trecho longo é cortado
    assert block.index("ESPERA O FINAL") < block.index("SEM MOTIVO")
    assert len(block) < 2000


def test_limits_how_many_examples(db):
    for i in range(30):
        db.record_feedback(i, "descartado", f"T{i}", 5.0, "r", "x", note=f"motivo {i}")
    block = taste_block(db, discarded=4)
    assert block.count("motivo do admin") == 4 and "motivo 29" in block  # os mais recentes


def test_prompts_include_taste():
    assert "GOSTO" in build_prompt({"transcript": "oi"}, taste="GOSTO DO ADMIN")
    assert "GOSTO" in build_topics_prompt("v", [], [], "", taste="GOSTO DO ADMIN")
    assert "GOSTO" not in build_prompt({"transcript": "oi"})


def _titled(db, n, title, state=State.RESERVE, channel="gaules", part=None):
    v = Verdict(score=8, safe=True, reason="", title=title, caption="", hashtags=[])
    db.insert_candidate(make_candidate(clip_id=f"c{n}", channel=channel, state=state, part=part,
                                       ai_json=v.model_dump_json()))


def test_recent_titles_of_the_channel_newest_first(db):
    assert titles_block(db, "gaules") == ""
    _titled(db, 1, "PRIMEIRO")
    _titled(db, 2, "SEGUNDO", State.PUBLISHED)
    _titled(db, 3, "DE OUTRO CANAL", channel="outro")
    _titled(db, 4, "REJEITADO PELA IA", State.REJECTED_AI)
    _titled(db, 5, "RECAP DA PARTE 2", part=2)
    block = titles_block(db, "gaules")
    assert block.index("SEGUNDO") < block.index("PRIMEIRO")
    assert not any(t in block for t in ("OUTRO", "REJEITADO", "RECAP"))


def test_recent_titles_are_limited(db):
    for i in range(30):
        _titled(db, i, f"T{i:02}")
    block = titles_block(db, "gaules", limit=15)
    assert "T29" in block and "T15" in block and "T14" not in block
