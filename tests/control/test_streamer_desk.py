from liveclips.control.streamers import StreamerDesk


def test_save_new_streamer_normalizes_handles_and_adds_the_name(db):
    desk = StreamerDesk(db)
    msg = desk.save("El Gato", "@ElGato\nhttps://www.youtube.com/@ElGato/live\nyoutube.com/channel/UCabc",
                    "o chat zoa ele", "Xerex", "bastidor")
    assert "cadastrado" in msg
    s = db.list_streamers()[0]
    assert s["handles"].split("\n") == ["elgato", "channel/ucabc", "el gato"]
    assert s["humor"] == "o chat zoa ele"


def test_save_requires_a_name(db):
    assert "nome" in StreamerDesk(db).save("  ", "@x", "", "", "").lower()
    assert db.list_streamers() == []


def test_save_refuses_a_channel_already_used_by_another_streamer(db):
    desk = StreamerDesk(db)
    desk.save("El Gato", "@elgato", "", "", "")
    msg = desk.save("Outro", "@ElGato", "", "", "")
    assert "já está cadastrado" in msg and "El Gato" in msg
    assert len(db.list_streamers()) == 1


def test_edit_keeps_own_channel_and_shows_handles_without_the_name_key(db):
    desk = StreamerDesk(db)
    desk.save("El Gato", "@elgato", "a", "", "")
    s = db.list_streamers()[0]
    assert desk.handles_text(s) == "elgato"
    assert "atualizado" in desk.save("El Gato", "@elgato", "novo", "", "", streamer_id=s["id"])
    assert db.get_streamer(s["id"])["humor"] == "novo"


def test_edit_of_missing_streamer_and_remove(db):
    desk = StreamerDesk(db)
    assert "não existe" in desk.save("X", "@x", "", "", "", streamer_id=999)
    desk.save("El Gato", "@elgato", "", "", "")
    sid = db.list_streamers()[0]["id"]
    assert "removido" in desk.remove(sid)
    assert "não existe" in desk.remove(sid)


def test_list_text(db):
    desk = StreamerDesk(db)
    assert "Nenhum" in desk.list_text()
    desk.save("El Gato", "@elgato", "", "", "")
    assert "El Gato" in desk.list_text()
