from datetime import datetime, timezone

from liveclips.ai import gemini


def setup_function(_):
    gemini._quota_warned.clear()
    gemini.set_quota_hook(None)


def test_quota_error_warns_once_per_key_per_day(monkeypatch):
    seen = []
    gemini.set_quota_hook(seen.append)
    day1 = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(gemini, "utcnow", lambda: day1)
    gemini.note_failure(2, RuntimeError("429 RESOURCE_EXHAUSTED: quota"))
    gemini.note_failure(2, RuntimeError("429 again"))
    gemini.note_failure(3, RuntimeError("429 RESOURCE_EXHAUSTED"))
    assert seen == [2, 3]
    monkeypatch.setattr(gemini, "utcnow", lambda: datetime(2026, 12, 12, 15, 0, tzinfo=timezone.utc))
    gemini.note_failure(2, RuntimeError("429 RESOURCE_EXHAUSTED"))
    assert seen == [2, 3, 2]


def test_other_errors_do_not_warn():
    seen = []
    gemini.set_quota_hook(seen.append)
    gemini.note_failure(1, RuntimeError("503 UNAVAILABLE"))
    assert seen == []


def test_hook_failure_is_swallowed():
    def boom(n):
        raise RuntimeError("x")

    gemini.set_quota_hook(boom)
    gemini.note_failure(1, RuntimeError("429"))  # não lança


def test_no_hook_is_fine():
    gemini.note_failure(1, RuntimeError("429"))
