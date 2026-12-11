import asyncio

import pytest

from liveclips.ai.taste_profile import (PROFILE_KEY, ProfileAnswer, build_profile_prompt,
                                        get_profile, refresh_profile, set_profile)


def fb(db, n, decision="aprovado", **kw):
    for i in range(n):
        db.record_feedback(100 + db.last_feedback_id(), decision, f"T{i}", 9.0, "motivo", "fala", **kw)


def make_ask(text="APROVA: x", calls=None):
    async def ask(cfg, prompt, model_cls, db=None):
        if calls is not None:
            calls.append(prompt)
        return ProfileAnswer(perfil=text)
    return ask


def run(coro):
    return asyncio.run(coro)


def test_no_profile_before_three_approvals(db):
    fb(db, 2)
    fb(db, 3, "descartado")
    assert run(refresh_profile(None, db, ask=make_ask())) is False
    assert get_profile(db) == ""


def test_profile_created_then_updates_every_three(db):
    calls = []
    fb(db, 3)
    assert run(refresh_profile(None, db, ask=make_ask("v1", calls))) is True
    assert get_profile(db) == "v1"
    fb(db, 2)
    assert run(refresh_profile(None, db, ask=make_ask("v2", calls))) is False
    fb(db, 1, "descartado")
    assert run(refresh_profile(None, db, ask=make_ask("v2", calls))) is True
    assert get_profile(db) == "v2" and len(calls) == 2
    assert "v1" in calls[1]  # o perfil atual é o ponto de partida


def test_failure_or_empty_keeps_old_profile(db):
    fb(db, 3)
    run(refresh_profile(None, db, ask=make_ask("bom")))
    fb(db, 3)

    async def boom(cfg, prompt, model_cls, db=None):
        raise RuntimeError("cota")
    assert run(refresh_profile(None, db, ask=boom)) is False
    assert run(refresh_profile(None, db, ask=make_ask("  "))) is False
    assert get_profile(db) == "bom"
    # a falha não consome as decisões: a próxima tentativa ainda vale
    assert run(refresh_profile(None, db, ask=make_ask("novo"))) is True


def test_admin_edit_replaces_profile_and_restarts_counter(db):
    fb(db, 3)
    set_profile(db, "  minha regra  ")
    assert get_profile(db) == "minha regra"
    fb(db, 2)
    assert run(refresh_profile(None, db, ask=make_ask())) is False


def test_prompt_has_reasons_and_decisions(db):
    fb(db, 1)
    fb(db, 1, "descartado", )
    db.record_feedback(9, "descartado", "RUIM", 7.0, "r", "t", note="fora do enquadramento")
    p = build_profile_prompt(db.latest_feedback(), "")
    assert "APROVADOS" in p and "fora do enquadramento" in p and "nenhum ainda" in p


def test_feedback_stores_channel(db):
    db.record_feedback(1, "aprovado", "T", 9.0, "r", "x", channel_name="EL GATO")
    assert db.recent_feedback("aprovado", 1)[0]["channel_name"] == "EL GATO"
