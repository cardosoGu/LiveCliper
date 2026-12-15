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


def test_title_tells_the_scene_with_names_in_caps():
    assert "CONTE O QUE ESTÁ ACONTECENDO" in SYSTEM_PROMPT
    assert "[STREAMER] COLOCANDO AS IAS" in SYSTEM_PROMPT   # no jeito do admin
    assert "serve em outro clipe" in SYSTEM_PROMPT          # nada de título genérico
    assert "O CHAT NÃO PERDOOU" not in SYSTEM_PROMPT        # exemplo antigo, a IA copiava


def test_prompt_explains_screen_relevant():
    assert "screen_relevant" in SYSTEM_PROMPT and "live pix" in SYSTEM_PROMPT


def test_safety_list_embarrassment_is_narrowed_and_zoacao_is_content():
    assert "streamer em situação constrangedora fora do jogo" not in SYSTEM_PROMPT
    assert "constrangimento sério e real fora da live" in SYSTEM_PROMPT
    assert "NÃO torna o clipe inseguro" in SYSTEM_PROMPT


def test_dead_time_rule_has_series_exception():
    assert "Em série" in SYSTEM_PROMPT and "abertura/contexto de cada parte" in SYSTEM_PROMPT


def test_facecam_wording_reserves_null_for_camera_as_whole_frame():
    assert "a câmera sobreposta à tela: jogo, vídeo, navegador ou live pix" in SYSTEM_PROMPT
    assert "se a câmera for o quadro inteiro (sem tela separada)" in SYSTEM_PROMPT
    assert "sobreposto ao jogo" not in SYSTEM_PROMPT


def test_build_prompt_puts_channel_context_before_taste():
    from liveclips.ai.prompt import build_prompt
    p = build_prompt({"channel": "elgato"}, "GOSTO DO ADMIN — x", "CONTEXTO DO CANAL — El Gato")
    assert p.index("CONTEXTO DO CANAL") < p.index("GOSTO DO ADMIN")
    assert "CONTEXTO DO CANAL" not in build_prompt({"channel": "elgato"})


def test_general_prompt_never_names_a_streamer():
    for name in ("El Gato", "Grok", "Claude", "craude", "rato", "Xerex", "Sherex", "8 mil prints", "yuri"):
        assert name.lower() not in SYSTEM_PROMPT.lower()


def test_score_criteria_and_ruler_are_explicit():
    p = SYSTEM_PROMPT
    assert "Sobe a nota" in p and "Desce a nota" in p
    assert "consequência" in p and "detalhe concreto" in p
    assert "45 s sem acontecer nada novo" in p
    assert "frase solta" in p
    assert "Régua" in p


def test_hashtags_and_speaker_rules():
    p = SYSTEM_PROMPT
    assert "NÃO use hashtag de plataforma" in p
    assert "não invente quem disse o quê" in p.lower()


def test_screen_relevant_example_is_generic():
    assert "conversa com a IA)" not in SYSTEM_PROMPT
    assert "quando é o assunto do clipe" in SYSTEM_PROMPT
