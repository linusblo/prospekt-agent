from __future__ import annotations

from datetime import datetime, date


def format_german_date(
    value: str | datetime | date | None,
    with_year: bool = True,
) -> str:
    """
    Konvertiert ein Datum in deutsches Format.

    "2026-05-27"                 → "27.05.2026"
    "2026-05-27T21:59:59+00:00"  → "27.05.2026"   (Zeitangaben in deutscher Zeit)
    with_year=False               → "27.05."
    datetime / date Objekt        → entsprechend formatiert
    None / leer / ungültig        → "—"
    """
    if value is None:
        return "—"

    if isinstance(value, datetime):
        d = _local_date(value)
    elif isinstance(value, date):
        d = value
    elif isinstance(value, str):
        s = value.strip()
        if not s:
            return "—"
        try:
            d = _local_date(datetime.fromisoformat(s)) if "T" in s else date.fromisoformat(s[:10])
        except ValueError:
            return "—"
    else:
        return "—"

    return d.strftime("%d.%m.%Y") if with_year else d.strftime("%d.%m.")


def is_uvp(offer: dict) -> bool:
    """True, wenn der Streichpreis nur eine Herstellerempfehlung (UVP) ist."""
    return (offer.get("original_price_label") or "").strip().upper() == "UVP"


def real_original_price(offer: dict) -> float | None:
    """
    Streichpreis, der als echter Normalpreis gilt — für Ersparnis-Rechnungen.
    UVP-Preise (z. B. bei Aldi) zählen nicht: sie liegen oft deutlich über
    dem tatsächlichen Regalpreis und würden die Ersparnis schönrechnen.
    """
    orig = offer.get("original_price")
    if not orig or is_uvp(offer):
        return None
    return orig


def _local_date(dt: datetime) -> date:
    """Kalendertag in deutscher Zeit (UTC-Zeitpunkte von Tagesgrenzen sonst um einen Tag verschoben)."""
    if dt.tzinfo is None:
        return dt.date()
    from src.utils.dates import local_tz
    return dt.astimezone(local_tz()).date()
