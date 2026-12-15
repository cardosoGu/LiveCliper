from datetime import timedelta

from liveclips.core.models import State
from liveclips.core.timeutil import utcnow
from tests.factories import make_candidate


def _published(db, clip_id, reason, days_ago=0):
    c = make_candidate(state=State.PUBLISHED, clip_id=clip_id, reason=reason,
                       updated_at=utcnow() - timedelta(days=days_ago))
    db.insert_candidate(c)
    if days_ago:  # o insert pode carimbar a data de agora
        db.conn.execute("UPDATE candidates SET updated_at=? WHERE id=?",
                        ((utcnow() - timedelta(days=days_ago)).isoformat(), c.id))
    return c.id


def test_failed_platform_keeps_the_video_for_the_retry_button(db):
    failed = _published(db, "a", "tiktok: limite de rascunhos")
    assert failed in db.protected_media_ids()


def test_fully_published_or_old_failure_can_be_cleaned(db):
    ok = _published(db, "b", None)
    note = _published(db, "c", "o YouTube publicou na hora (o horário agendado já tinha passado)")
    old = _published(db, "d", "tiktok: erro", days_ago=8)
    assert not {ok, note, old} & db.protected_media_ids()
