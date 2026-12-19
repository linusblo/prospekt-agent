"""
Datums-Hilfen in deutscher Ortszeit.

Prospekte geben nur Kalendertage an ("gültig bis 19.12."). Gemeint ist der
ganze Tag in Deutschland — gespeichert wird aber in UTC. Wer "19.12." als
19.12. 00:00 UTC speichert, lässt das Angebot schon am Morgen des letzten
Tages verschwinden. Deshalb:

- Beginn  → 00:00 Uhr deutscher Zeit
- Ende    → 23:59:59 Uhr deutscher Zeit
"""
from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta, timezone

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]
    ZoneInfoNotFoundError = Exception  # type: ignore[assignment,misc]


def local_tz():
    """Zeitzone des Haushalts (TZ-Variable, sonst Europe/Berlin)."""
    name = os.getenv("TZ") or "Europe/Berlin"
    if ZoneInfo is not None:
        for candidate in (name, "Europe/Berlin"):
            try:
                return ZoneInfo(candidate)
            except (ZoneInfoNotFoundError, ValueError):
                continue
    return timezone(timedelta(hours=1))   # Notlösung ohne Zeitzonen-Daten (MEZ)


def local_now() -> datetime:
    return datetime.now(local_tz())


def start_of_day_utc(d: date) -> datetime:
    return datetime.combine(d, time(0, 0), tzinfo=local_tz()).astimezone(timezone.utc)


def end_of_day_utc(d: date) -> datetime:
    return datetime.combine(d, time(23, 59, 59), tzinfo=local_tz()).astimezone(timezone.utc)


def parse_hhmm(value: str | None) -> time | None:
    """"07:30" → time(7, 30); leer/ungültig → None."""
    if not value:
        return None
    try:
        hh, mm = value.strip().split(":")
        return time(int(hh), int(mm))
    except (ValueError, AttributeError):
        return None


def in_quiet_hours(now_local: datetime, start: time | None, end: time | None) -> bool:
    """True, wenn now_local im Ruhefenster liegt (auch über Mitternacht, z. B. 22:00–07:00)."""
    if start is None or end is None or start == end:
        return False
    t = now_local.time()
    if start < end:
        return start <= t < end
    return t >= start or t < end
