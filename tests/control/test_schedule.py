from datetime import datetime, timezone

import pytest

from liveclips.control.schedule import ScheduleError, fmt_local, parse_schedule

NOW = datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc)  # 20:00 em São Paulo


def utc(d, h, m):
    return datetime(2026, 12, d, h, m, tzinfo=timezone.utc)


def test_empty_means_publish_now():
    assert parse_schedule("", NOW) is None
    assert parse_schedule("   ", NOW) is None


def test_time_only_today_or_tomorrow_if_already_passed():
    assert parse_schedule("21:30", NOW) == utc(12, 0, 30)  # hoje 21:30 SP
    assert parse_schedule("19:00", NOW) == utc(12, 22, 0)  # já passou: amanhã 19:00 SP


def test_words_and_dates():
    assert parse_schedule("hoje 22h00", NOW) == utc(12, 1, 0)
    assert parse_schedule("amanhã 18:00", NOW) == utc(12, 21, 0)
    assert parse_schedule("amanha às 18:00", NOW) == utc(12, 21, 0)
    assert parse_schedule("12/12 18:00", NOW) == utc(12, 21, 0)
    assert parse_schedule("1/1/2027 09:00", NOW) == datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_date_without_year_that_passed_goes_to_next_year():
    assert parse_schedule("10/12 09:00", NOW) == datetime(2027, 12, 10, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("bad", ["amanhã", "25:00", "21:61", "32/12 10:00", "banana 10:00",
                                 "12-12 10:00"])
def test_invalid_text_is_explained(bad):
    with pytest.raises(ScheduleError) as e:
        parse_schedule(bad, NOW)
    assert "21:30" in str(e.value) or "inválid" in str(e.value)


def test_too_soon_or_past_is_refused():
    with pytest.raises(ScheduleError) as e:
        parse_schedule("hoje 20:02", NOW)
    assert "5 minutos" in str(e.value)
    with pytest.raises(ScheduleError):
        parse_schedule("11/12/2026 10:00", NOW)


def test_fmt_local():
    assert fmt_local(utc(12, 21, 0)) == "12/12 18:00"
