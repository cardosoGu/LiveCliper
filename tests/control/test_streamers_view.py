from liveclips.control.channels import CHANNELS
from liveclips.control.discord_bot import (STREAMER_ADD_ID, STREAMER_PICK_ID,
                                           build_streamers_view, streamer_actions_view)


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
    assert "streamers" in CHANNELS
