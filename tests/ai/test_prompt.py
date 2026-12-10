from liveclips.ai.prompt import SYSTEM_PROMPT


def test_rewards_streamer_getting_hurt_and_community_context():
    assert "SE DÁ MAL" in SYSTEM_PROMPT
    assert "piada interna" in SYSTEM_PROMPT and "setup" in SYSTEM_PROMPT
    assert "piada interna que precisa de contexto" not in SYSTEM_PROMPT


def test_no_longer_anchors_on_sixty_seconds_or_extra_harshness():
    assert "~60" not in SYSTEM_PROMPT
    assert "EXIGENTE" not in SYSTEM_PROMPT
    assert "Na dúvida, dê a nota menor" not in SYSTEM_PROMPT


def test_dead_time_is_penalised():
    assert "Tempo morto" in SYSTEM_PROMPT


def test_new_safety_rules():
    assert "automutilação" in SYSTEM_PROMPT and "CVV" in SYSTEM_PROMPT
    assert "deficiência" in SYSTEM_PROMPT
