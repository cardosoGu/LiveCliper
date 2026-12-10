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


def test_title_and_caption_ask_for_gen_z_voice_with_good_and_bad_examples():
    assert "Gen Z" in SYSTEM_PROMPT
    assert "O CHAT NÃO PERDOOU" in SYSTEM_PROMPT       # exemplo bom
    assert "A REAÇÃO DO" in SYSTEM_PROMPT              # exemplo ruim, proibido
    assert "~35 caracteres" not in SYSTEM_PROMPT       # limite antigo


def test_prompt_explains_screen_relevant():
    assert "screen_relevant" in SYSTEM_PROMPT and "live pix" in SYSTEM_PROMPT
