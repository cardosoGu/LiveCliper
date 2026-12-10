from liveclips.control.streamers import StreamerDesk


def test_save_new_streamer_normalizes_handles_without_storing_the_name(db):
    desk = StreamerDesk(db)
    msg = desk.save("El Gato", "@ElGato\nhttps://www.youtube.com/@ElGato/live\nyoutube.com/channel/UCabc",
                    "o chat zoa ele", "Xerex", "bastidor")
    assert "cadastrado" in msg
    s = db.list_streamers()[0]
    assert s["handles"].split("\n") == ["elgato", "channel/ucabc"]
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


def test_edit_keeps_own_channel_and_shows_only_what_was_typed(db):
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


def test_rename_keeps_the_real_handle_when_it_equals_the_old_name_key(db):
    desk = StreamerDesk(db)
    desk.save("Gaules", "@gaules", "", "", "")
    s = db.list_streamers()[0]
    desk.save("Gaules Oficial", desk.handles_text(s), "", "", "", streamer_id=s["id"])
    assert db.find_streamer(["gaules"]) is not None
    assert db.get_streamer(s["id"])["handles"] == "gaules"  # sem chave velha do nome


def test_save_warns_when_only_the_name_key_exists(db):
    desk = StreamerDesk(db)
    assert "sem @handle" in desk.save("Gaules", "", "", "", "")
    assert "sem @handle" not in desk.save("El Gato", "@elgato", "", "", "")


def test_list_text_stays_within_discord_limit_with_footer(db):
    desk = StreamerDesk(db)
    for i in range(60):
        desk.save(f"Streamer numero {i} com nome comprido", f"@handle_comprido_{i}", "", "", "")
    text = desk.list_text()
    assert len(text) <= 2000
    assert "A IA usa esse contexto" in text and "e mais" in text


def test_warning_only_when_no_handle_was_typed_even_if_handle_equals_the_name(db):
    desk = StreamerDesk(db)
    assert "sem @handle" not in desk.save("Gaules", "@gaules", "", "", "")


def test_rename_leaves_no_stale_name_key_and_does_not_block_the_old_name(db):
    desk = StreamerDesk(db)
    desk.save("El Gato", "@elgato", "", "", "")
    s = db.list_streamers()[0]
    desk.save("Gato", desk.handles_text(s), "", "", "", streamer_id=s["id"])
    assert "já está cadastrado" not in desk.save("El Gato", "@outro", "", "", "")


def test_name_with_comma_does_not_create_junk_keys(db):
    desk = StreamerDesk(db)
    desk.save("Foo, Bar", "@foobar", "", "", "")
    s = db.list_streamers()[0]
    assert s["handles"] == "foobar"
    assert "já está cadastrado" not in desk.save("Foo", "@foo", "", "", "")


def test_name_collision_between_streamers_is_refused(db):
    desk = StreamerDesk(db)
    desk.save("El Gato", "@elgato", "", "", "")
    assert "já está cadastrado" in desk.save("el gato", "@outro", "", "", "")
