from datetime import timedelta

from factories import make_candidate
from liveclips.core.models import State
from liveclips.core.timeutil import utcnow


def test_insert_and_get_roundtrip(db):
    c = make_candidate()
    cid = db.insert_candidate(c)
    got = db.get(cid)
    assert got.id == cid
    assert got.created_at == c.created_at
    assert got.state is State.DETECTED
    assert got.channel == "gaules"


def test_duplicate_clip_id_returns_none(db):
    assert db.insert_candidate(make_candidate()) is not None
    assert db.insert_candidate(make_candidate()) is None


def test_by_state_orders_by_rank(db):
    db.insert_candidate(make_candidate(clip_id="a", rank=1))
    db.insert_candidate(make_candidate(clip_id="b", rank=9))
    db.insert_candidate(make_candidate(clip_id="c", rank=5, state=State.QUEUED))
    assert [c.clip_id for c in db.by_state(State.DETECTED)] == ["b", "a"]


def test_update_changes_state(db):
    c = make_candidate()
    db.insert_candidate(c)
    c.state = State.QUEUED
    c.ai_score = 8.0
    db.update(c)
    got = db.get(c.id)
    assert got.state is State.QUEUED and got.ai_score == 8.0


def test_last_publication_and_count(db):
    c1 = make_candidate(clip_id="a", channel="x")
    c2 = make_candidate(clip_id="b", channel="y")
    db.insert_candidate(c1)
    db.insert_candidate(c2)
    t = c1.created_at
    db.record_publication(c1.id, "instagram", "p1", "u1", t)
    db.record_publication(c2.id, "instagram", "p2", "u2", t + timedelta(minutes=50))
    db.record_publication(c2.id, "tiktok", "p3", "", t + timedelta(minutes=50))
    assert db.last_publication() == (t + timedelta(minutes=50), "y")
    assert db.publications_count_since(t) == 2
    assert len(db.publications_for(c2.id)) == 2


def test_kv_and_incr(db):
    assert db.kv_get("x") is None
    assert db.kv_get("x", "d") == "d"
    db.kv_set("x", "1")
    assert db.kv_get("x") == "1"
    db.kv_incr_float("spend", 0.5)
    assert db.kv_incr_float("spend", 0.25) == 0.75


def test_reset_processing(db):
    c = make_candidate(state=State.PROCESSING)
    db.insert_candidate(c)
    assert db.reset_processing() == 1
    assert db.get(c.id).state is State.DETECTED


def test_approval_fields_roundtrip(db):
    c = make_candidate(state=State.AWAITING_APPROVAL, approval_message_id=123, priority=1)
    db.insert_candidate(c)
    got = db.get(c.id)
    assert got.state is State.AWAITING_APPROVAL
    assert got.approval_message_id == 123 and got.priority == 1


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3

    from liveclips.core.db import DB

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE candidates (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " platform TEXT NOT NULL, source TEXT NOT NULL, clip_id TEXT NOT NULL UNIQUE,"
        " clip_url TEXT NOT NULL, channel TEXT NOT NULL, created_at TEXT NOT NULL,"
        " duration REAL NOT NULL, title TEXT NOT NULL, viewers INTEGER NOT NULL,"
        " view_count INTEGER NOT NULL, spike_score REAL NOT NULL, rank REAL NOT NULL,"
        " state TEXT NOT NULL, raw_path TEXT, vertical_path TEXT, transcript TEXT,"
        " ai_score REAL, ai_json TEXT, reason TEXT, updated_at TEXT NOT NULL)")
    conn.commit()
    conn.close()
    db = DB(str(path))
    c = make_candidate(priority=1, approval_message_id=7)
    db.insert_candidate(c)
    got = db.get(c.id)
    assert got.priority == 1 and got.approval_message_id == 7


def test_dry_run_publications_do_not_count(db):
    from datetime import datetime, timezone
    cid = db.insert_candidate(make_candidate())
    at = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
    db.record_publication(cid, "dry_run", "x", "", at)
    since = datetime(2026, 11, 19, 0, 0, tzinfo=timezone.utc)
    assert db.publications_count_since(since) == 0
    assert db.last_publication() is None
    db.record_publication(cid, "instagram", "y", "u", at)
    assert db.publications_count_since(since) == 1
    assert db.last_publication() is not None


def test_ondemand_fields_roundtrip(db):
    c = make_candidate(source="ondemand", job_id=3, start_s=12.5, end_s=60.0)
    db.insert_candidate(c)
    got = db.get(c.id)
    assert (got.job_id, got.start_s, got.end_s) == (3, 12.5, 60.0)
    assert [x.id for x in db.job_candidates(3)] == [c.id]


def test_jobs_queue(db):
    a = db.create_job("https://youtu.be/a", "foca no convidado", 10, 20)
    b = db.create_job("https://youtu.be/b", "", None, None)
    assert db.get_job(a)["state"] == "queued" and db.get_job(a)["instructions"] == "foca no convidado"
    assert db.next_job()["id"] == a
    db.update_job(a, state="running", step="audio", progress="baixando áudio…")
    assert db.next_job()["id"] == b
    assert [j["id"] for j in db.jobs_in(["running"])] == [a]
    assert db.reset_running_jobs() == 1 and db.get_job(a)["state"] == "queued"
    import pytest
    with pytest.raises(ValueError):
        db.update_job(a, url="x")  # campo não permitido


def test_protected_media_ids_covers_waiting_ondemand_cuts(db):
    from factories import make_candidate
    from liveclips.core.models import CUTTING_REASON, State
    ids = {}
    for name, state, reason in [("det", State.DETECTED, None),
                                ("proc", State.PROCESSING, None),
                                ("cut", State.FAILED, CUTTING_REASON),
                                ("bad", State.FAILED, "outro erro"),
                                ("rej", State.REJECTED_AI, "nota")]:
        c = make_candidate(clip_id=f"ondemand:{name}", source="ondemand", state=state,
                           reason=reason)
        ids[name] = db.insert_candidate(c)
    auto = make_candidate(clip_id="twitch:auto", source="legado", state=State.DETECTED)
    auto_id = db.insert_candidate(auto)
    prot = db.protected_media_ids()
    assert {ids["det"], ids["proc"], ids["cut"]} <= prot
    assert not ({ids["bad"], ids["rej"], auto_id} & prot)


def test_retire_legacy_candidates_discards_only_non_ondemand_open_ones(db):
    ids = {}
    for key, src, st in [("a", "chat_spike", State.DETECTED), ("b", "twitch_public", State.PROCESSING),
                         ("c", "chat_spike", State.AWAITING_APPROVAL), ("d", "ondemand", State.DETECTED)]:
        c = make_candidate(clip_id=key, source=src, state=st)
        ids[key] = db.insert_candidate(c)
    assert db.retire_legacy_candidates() == 3
    got = {k: db.get(i) for k, i in ids.items()}
    for k in "abc":
        assert got[k].state is State.DISCARDED and got[k].reason == "tempo real removido"
    assert got["d"].state is State.DETECTED


def test_series_fields_roundtrip_and_series_parts(db):
    for part in (3, 1, 2):
        db.insert_candidate(make_candidate(clip_id=f"s-{part}", series_id="abc", part=part,
                                           parts=3))
    db.insert_candidate(make_candidate(clip_id="outro", series_id="zzz", part=1, parts=2))
    db.insert_candidate(make_candidate(clip_id="solto"))
    got = db.series_parts("abc")
    assert [c.part for c in got] == [1, 2, 3]
    assert all(c.series_id == "abc" and c.parts == 3 for c in got)
    solto = db.get(db.conn.execute("SELECT id FROM candidates WHERE clip_id='solto'")
                   .fetchone()["id"])
    assert solto.series_id is None and solto.part is None and solto.parts is None


def test_old_database_gets_series_columns(tmp_path):
    import sqlite3

    from liveclips.core.db import DB

    path = tmp_path / "old2.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE candidates (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " platform TEXT NOT NULL, source TEXT NOT NULL, clip_id TEXT NOT NULL UNIQUE,"
        " clip_url TEXT NOT NULL, channel TEXT NOT NULL, created_at TEXT NOT NULL,"
        " duration REAL NOT NULL, title TEXT NOT NULL, viewers INTEGER NOT NULL,"
        " view_count INTEGER NOT NULL, spike_score REAL NOT NULL, rank REAL NOT NULL,"
        " state TEXT NOT NULL, raw_path TEXT, vertical_path TEXT, transcript TEXT,"
        " ai_score REAL, ai_json TEXT, reason TEXT, updated_at TEXT NOT NULL)")
    conn.commit()
    conn.close()
    db = DB(str(path))
    c = make_candidate(series_id="x", part=2, parts=3)
    db.insert_candidate(c)
    got = db.get(c.id)
    assert (got.series_id, got.part, got.parts) == ("x", 2, 3)
    idx = {r[1] for r in db.conn.execute("PRAGMA index_list(candidates)")}
    assert "idx_cand_series" in idx


def test_series_counts_as_one_publication(db):
    t = None
    for part in (1, 2):
        c = make_candidate(clip_id=f"s-{part}", series_id="abc", part=part, parts=2)
        db.insert_candidate(c)
        t = c.created_at
        db.record_publication(c.id, "instagram", f"p{part}", "u", t)
    solo = make_candidate(clip_id="solo")
    db.insert_candidate(solo)
    db.record_publication(solo.id, "instagram", "p9", "u", t)
    assert db.publications_count_since(t) == 2


def test_count_awaiting(db):
    from factories import make_candidate
    from liveclips.core.models import State

    assert db.count_awaiting() == 0
    db.insert_candidate(make_candidate(clip_id="a", state=State.AWAITING_APPROVAL))
    db.insert_candidate(make_candidate(clip_id="b", state=State.APPROVED))
    assert db.count_awaiting() == 1


def test_reserve_media_is_protected_and_old_reserve_expires(db):
    c = make_candidate(clip_id="ondemand:1:1", state=State.RESERVE, job_id=1)
    cid = db.insert_candidate(c)
    assert cid in db.protected_media_ids()
    assert db.expire_reserve(utcnow() - timedelta(days=7)) == 0  # ainda recente
    assert db.expire_reserve(utcnow() + timedelta(seconds=1)) == 1
    got = db.get(cid)
    assert got.state is State.DISCARDED and got.reason == "reserva expirada"


def test_old_database_without_channel_name_is_migrated(tmp_path):
    import sqlite3
    from liveclips.core.db import DB, SCHEMA
    path = tmp_path / "old.db"
    old = SCHEMA.replace(", channel_name TEXT", "")
    assert old != SCHEMA
    conn = sqlite3.connect(path)
    conn.executescript(old)
    conn.execute(
        "INSERT INTO candidates (platform,source,clip_id,clip_url,channel,created_at,duration,"
        "title,viewers,view_count,spike_score,rank,state,updated_at) VALUES "
        "('twitch','ondemand','x','u','c','2026-01-01T00:00:00+00:00',1,'t',0,0,0,0,'detected',"
        "'2026-01-01T00:00:00+00:00')")
    conn.commit()
    conn.close()
    db = DB(str(path))
    [c] = db.by_state(State.DETECTED)
    assert c.channel_name is None  # linha antiga continua igual a antes
    c.channel_name = "El Gato"
    db.update(c)
    assert db.get(c.id).channel_name == "El Gato"


def test_job_has_log_message_id(db):
    jid = db.create_job("u", "", None, None)
    assert db.get_job(jid)["log_message_id"] is None
    db.update_job(jid, log_message_id=77)
    assert db.get_job(jid)["log_message_id"] == 77


def test_record_message_id_roundtrip(db):
    from factories import make_candidate
    c = make_candidate()
    db.insert_candidate(c)
    assert db.get(c.id).record_message_id is None
    c.record_message_id = 99
    db.update(c)
    assert db.get(c.id).record_message_id == 99


def test_publish_at_roundtrip(db):
    from datetime import datetime, timezone
    c = make_candidate()
    db.insert_candidate(c)
    assert db.get(c.id).publish_at is None
    at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    c.publish_at = at
    db.update(c)
    assert db.get(c.id).publish_at == at


def test_publish_at_column_migrates_old_db(tmp_path):
    import sqlite3

    from liveclips.core.db import DB
    p = str(tmp_path / "old.db")
    DB(p).conn.close()
    conn = sqlite3.connect(p)
    conn.execute("ALTER TABLE candidates DROP COLUMN publish_at")
    conn.commit()
    conn.close()
    db2 = DB(p)
    assert "publish_at" in {r[1] for r in db2.conn.execute("PRAGMA table_info(candidates)")}
