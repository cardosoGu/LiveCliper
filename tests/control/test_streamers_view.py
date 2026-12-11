from unittest.mock import AsyncMock, MagicMock

from liveclips.control.channel_spec import CHANNEL_KEYS
from liveclips.control.discord_bot import (STREAMER_ADD_ID, STREAMER_PICK_ID,
                                           StreamerModal, build_streamers_view, streamer_actions_view)


def streamers(n):
    return [{"id": i, "name": f"S{i}"} for i in range(1, n + 1)]


def test_view_without_streamers_has_only_the_add_button():
    view = build_streamers_view([])
    assert [c.custom_id for c in view.children] == [STREAMER_ADD_ID]


def test_view_lists_streamers_in_a_select_capped_at_25():
    view = build_streamers_view(streamers(30))
    assert [c.custom_id for c in view.children] == [STREAMER_ADD_ID, STREAMER_PICK_ID]
    assert len(view.children[1].options) == 25
    assert view.children[1].options[0].value == "1"


def test_actions_view_has_edit_and_remove_for_that_streamer():
    ids = [c.custom_id for c in streamer_actions_view(7).children]
    assert ids == ["streamer:edit:7", "streamer:del:7"]


def test_streamers_channel_is_created_with_the_others():
    assert "streamers" in CHANNEL_KEYS


async def test_refresh_failure_after_a_good_save_is_not_reported_as_save_error():
    desk = MagicMock()
    desk.handles_text.return_value = ""
    desk.save.return_value = "✅ X cadastrado."
    refresh = AsyncMock(side_effect=RuntimeError("boom"))
    modal = StreamerModal(desk, refresh)
    for f in (modal.name_in, modal.handles_in, modal.humor_in):
        f._value = "x"
    interaction = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    await modal.on_submit(interaction)
    sent = interaction.followup.send.call_args.args[0]
    assert "cadastrado" in sent and "lista não atualizada" in sent and "Erro" not in sent


def test_modal_has_only_three_fields_name_channel_and_what_makes_the_clips():
    desk = MagicMock()
    desk.handles_text.return_value = ""
    modal = StreamerModal(desk, AsyncMock())
    assert [c.label for c in modal.children] == [
        "Nome", "Canal (@handle ou link, um por linha)", "O que gera os cortes nesse canal"]
