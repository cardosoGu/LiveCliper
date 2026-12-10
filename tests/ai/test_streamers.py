import pytest

from liveclips.ai.streamers import BLOCK_CAP, channel_key, streamer_block


@pytest.mark.parametrize("text,key", [
    ("@ElGato", "elgato"),
    ("https://www.youtube.com/@Gaul%C3%AAs", "gaulês"),
    ("ElGato", "elgato"),
    ("https://www.youtube.com/@ElGato/live", "elgato"),
    ("youtube.com/channel/UCabc123", "channel/ucabc123"),
    ("https://twitch.tv/ElGato", "elgato"),
    ("El Gato", "el gato"),
    ("https://www.youtube.com/watch?v=xyz", ""),
    ("", ""),
    ("https://www.youtube.com/c/GatoCanal", "gatocanal"),
    ("https://www.youtube.com/user/GatoUser", "gatouser"),
    ("https://www.youtube.com/channel", ""),
    ("https://twitch.tv/videos/123", ""),
    ("https://youtu.be/abc123", ""),
    ("m.youtube.com/@ElGato", "elgato"),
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


def test_block_for_registered_channel(db):
    db.add_streamer(name="El Gato", handles="elgato", humor="o chat vive zoando ele",
                    rivals="Xerex é o amigo de treta", avoid="papo de bastidor")
    block = streamer_block(db, "elgato")
    assert "CONTEXTO DO CANAL — El Gato" in block
    assert "o chat vive zoando ele" in block and "Xerex" in block and "bastidor" in block
    assert "regras de segurança" in block  # o cadastro nunca afrouxa a segurança


def test_block_matches_any_hint_and_ignores_none(db):
    db.add_streamer(name="El Gato", handles="el gato", humor="x")
    assert "El Gato" in streamer_block(db, None, "El Gato")


def test_block_is_empty_without_registration_or_without_fields(db):
    assert streamer_block(db, "ninguem") == ""
    assert streamer_block(None, "elgato") == ""
    db.add_streamer(name="Vazio", handles="vazio")
    assert streamer_block(db, "vazio") == ""


def test_block_is_capped(db):
    db.add_streamer(name="Longo", handles="longo", humor="a" * 5000, rivals="b" * 5000,
                    avoid="c" * 5000)
    assert len(streamer_block(db, "longo")) <= BLOCK_CAP


def test_block_matches_the_registered_name_even_without_handles(db):
    db.add_streamer(name="El Gato", handles="", humor="o chat zoa ele")
    assert "El Gato" in streamer_block(db, "El Gato")
    assert streamer_block(db, "outro") == ""
