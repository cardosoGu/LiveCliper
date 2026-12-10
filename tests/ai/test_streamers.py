import pytest

from liveclips.ai.streamers import channel_key


@pytest.mark.parametrize("text,key", [
    ("@ElGato", "elgato"),
    ("ElGato", "elgato"),
    ("https://www.youtube.com/@ElGato/live", "elgato"),
    ("youtube.com/channel/UCabc123", "channel/ucabc123"),
    ("https://twitch.tv/ElGato", "elgato"),
    ("El Gato", "el gato"),
    ("https://www.youtube.com/watch?v=xyz", ""),
    ("", ""),
])
def test_channel_key_normalizes_handles_and_links(text, key):
    assert channel_key(text) == key


def test_streamer_crud_and_lookup(db):
    sid = db.add_streamer(name="El Gato", handles="elgato\nel gato", humor="o chat zoa ele",
                          rivals="Xerex", avoid="papo de bastidor")
    assert db.get_streamer(sid)["name"] == "El Gato"
    assert db.find_streamer(["outro", "elgato"])["id"] == sid
    assert db.find_streamer(["ninguem", ""]) is None
    db.update_streamer(sid, humor="novo humor")
    assert db.get_streamer(sid)["humor"] == "novo humor"
    assert [s["name"] for s in db.list_streamers()] == ["El Gato"]
    db.delete_streamer(sid)
    assert db.get_streamer(sid) is None and db.list_streamers() == []


def test_list_streamers_is_sorted_by_name_ignoring_case(db):
    db.add_streamer(name="yuri22", handles="yuri22")
    db.add_streamer(name="Bistecone", handles="bistecone")
    assert [s["name"] for s in db.list_streamers()] == ["Bistecone", "yuri22"]
