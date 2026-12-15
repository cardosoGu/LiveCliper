"""Horário escolhido pelo admin (fuso de São Paulo) para agendar o post."""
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


WEEKDAYS = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")
MINUTES = tuple(f"{m:02d}" for m in range(0, 60, 5))
HOURS = tuple(f"{h:02d}" for h in range(24))


def day_options(now: datetime) -> list[tuple[str, str]]:
    """(rótulo, valor) da lista de dia; 25 é o máximo de opções do Discord."""
    today = now.astimezone(TZ).date()
    options = [("Agora", "now")]
    for i in range(24):
        day = today + timedelta(days=i)
        name = ("Hoje" if i == 0 else "Amanhã" if i == 1 else WEEKDAYS[day.weekday()])
        label = f"{name} ({day:%d/%m})" if i < 2 else f"{name} {day:%d/%m}"
        options.append((label, f"{day:%d/%m/%Y}"))
    return options


def picked_schedule(day: str, hour: str, minute: str, now: datetime,
                    now_wins: bool = False) -> datetime | None:
    """Horário escolhido nas listas; None = agora. Sem `now_wins`, escolher hora com o dia
    em "Agora" é recusado: publicar na hora não tem volta."""
    if day in ("", "now"):
        if now_wins or not (hour or minute):
            return None
        raise ScheduleError('Você escolheu um horário com o dia em "Agora": escolha o dia, '
                            "ou deixe hora e minuto vazios.")
    if not hour:
        raise ScheduleError("Escolha a hora.")
    return parse_schedule(f"{day} {hour}:{minute or '00'}", now)


def fmt_local(dt: datetime) -> str:
    return dt.astimezone(TZ).strftime("%d/%m %H:%M")
