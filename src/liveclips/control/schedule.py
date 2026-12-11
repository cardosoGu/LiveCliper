"""Horário digitado pelo admin (fuso de São Paulo) para agendar o post no YouTube."""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone

from ..core.timeutil import TZ

MIN_AHEAD = timedelta(minutes=5)
MAX_AHEAD = timedelta(days=365)
HINT = "Horário inválido. Exemplos: 21:30 · hoje 21:30 · amanhã 18:00 · 12/12 18:00"


class ScheduleError(Exception):
    pass


def parse_schedule(text: str, now: datetime) -> datetime | None:
    s = unicodedata.normalize("NFC", text or "").lower()
    s = " ".join(re.sub(r"(?<!\S)(?:às|as)(?!\S)", " ", s).split())  # "às 21:30", "amanhã às 18h"
    if not s:
        return None
    m_time = re.search(r"(\d{1,2})[:h](\d{2})", s)
    if not m_time:
        raise ScheduleError(HINT)
    hh, mm = int(m_time[1]), int(m_time[2])
    if hh > 23 or mm > 59:
        raise ScheduleError(HINT)
    rest = (s[:m_time.start()] + " " + s[m_time.end():]).strip()
    local = now.astimezone(TZ)
    day = local.date()
    if rest in ("", "hoje"):
        pass
    elif rest in ("amanhã", "amanha"):
        day += timedelta(days=1)
    else:
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", rest)
        if not m:
            raise ScheduleError(HINT)
        year = int(m[3]) if m[3] else local.year
        try:
            day = date(year, int(m[2]), int(m[1]))
            if not m[3] and day < local.date():
                day = day.replace(year=year + 1)
        except ValueError:  # 31/02, ou 29/02 que não existe no ano seguinte
            raise ScheduleError(HINT) from None
    at = datetime(day.year, day.month, day.day, hh, mm, tzinfo=TZ)
    if rest == "" and at <= local:
        at += timedelta(days=1)  # só "19:00" e o horário já passou: amanhã
    # (dentro dos próximos 5 min não vira amanhã em silêncio: cai no erro abaixo)
    at_utc = at.astimezone(timezone.utc)
    if at_utc < now + MIN_AHEAD:
        raise ScheduleError("Esse horário já passou: precisa ser daqui a pelo menos 5 minutos.")
    if at_utc > now + MAX_AHEAD:
        raise ScheduleError("Esse horário está longe demais: no máximo 365 dias à frente.")
    return at_utc


def fmt_local(dt: datetime) -> str:
    return dt.astimezone(TZ).strftime("%d/%m %H:%M")
