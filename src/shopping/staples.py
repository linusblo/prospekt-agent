"""
Wocheneinkauf: feste Artikel, die jede Woche gebraucht werden ("Stammartikel").

Jeder Stammartikel nutzt das Matching eines Wishlist-Eintrags (z. B. "Milch")
und schränkt es zusätzlich ein — auf bestimmte Marken, Pflichtwörter
(z. B. "Glas") und Ausschlusswörter (z. B. "Kaffee"). Aus allen passenden
Angeboten im Zeitraum wird das günstigste gewählt: nach Grundpreis (€/kg, €/L),
sonst nach Stückpreis.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING

from pydantic import BaseModel

from src.config.markets import get_display_name
from src.utils.dates import end_of_day_utc, local_tz, start_of_day_utc
from src.utils.text_normalize import normalize_for_matching

if TYPE_CHECKING:
    from src.matching.matcher import MatchedProduct

# Einträge des Agenten in der HA-Einkaufsliste beginnen hiermit — so werden nur
# eigene Einträge ersetzt, nie die, die ihr selbst eingetragen habt.
HA_MARKER = "🛒 "

_WEEKDAYS = ["Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So."]


class StapleItem(BaseModel):
    name: str                          # Anzeige, z. B. "Milch"
    wishlist_item: str                 # Name des Wishlist-Eintrags fürs Matching
    brands: list[str] = []             # leer = Marken des Wishlist-Eintrags
    require_any: list[str] = []        # mind. eines muss vorkommen (z. B. "glas")
    exclude: list[str] = []            # keines darf vorkommen (z. B. "kaffee")
    active: bool = True


@dataclass
class StapleChoice:
    staple: StapleItem
    offer: dict | None                 # None = kein passendes Angebot im Zeitraum
    is_top_price: bool = False


# ---------------------------------------------------------------------------
# Auswahl
# ---------------------------------------------------------------------------

def shopping_window(today: date, days: int = 7) -> tuple[date, date]:
    """Zeitraum für den Einkauf ab heute (inklusive)."""
    return today, today + timedelta(days=days - 1)


def next_week_window(today: date) -> tuple[date, date]:
    """Kommender Montag bis Samstag — für die Zusammenfassung am Sonntag."""
    monday = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    return monday, monday + timedelta(days=5)


def build_weekly_list(
    staples: list[StapleItem],
    results_by_item: dict[str, list[MatchedProduct]],
    window: tuple[date, date],
) -> list[StapleChoice]:
    start_utc = start_of_day_utc(window[0])
    end_utc = end_of_day_utc(window[1])
    choices: list[StapleChoice] = []

    for staple in staples:
        if not staple.active:
            continue
        candidates: list[tuple[dict, bool]] = []
        for mp in results_by_item.get(staple.wishlist_item, []):
            top = bool(mp.price_rating and mp.price_rating.level == "green")
            for offer in [mp.primary_offer, *mp.alternative_offers]:
                is_primary = offer is mp.primary_offer
                if _fits(staple, offer) and _overlaps(offer, start_utc, end_utc):
                    candidates.append((offer, top and is_primary))
        if not candidates:
            choices.append(StapleChoice(staple, None))
            continue
        offer, top = min(candidates, key=lambda c: _price_key(c[0]))
        choices.append(StapleChoice(staple, offer, top))
    return choices


def _fits(staple: StapleItem, offer: dict) -> bool:
    text = normalize_for_matching(" ".join(str(offer.get(k) or "") for k in (
        "name", "brand", "short_description", "sales_unit_raw",
    )))
    brand_text = normalize_for_matching(f"{offer.get('brand') or ''} {offer.get('name') or ''}")
    if staple.brands and not any(_has_word(brand_text, b) for b in staple.brands):
        return False
    if staple.require_any and not any(_has_word(text, w) for w in staple.require_any):
        return False
    if any(_has_word(text, w) for w in staple.exclude):
        return False
    return True


def _has_word(text: str, word: str) -> bool:
    w = normalize_for_matching(word)
    return bool(w) and re.search(r"\b" + re.escape(w) + r"\b", text) is not None


def _overlaps(offer: dict, start_utc: datetime, end_utc: datetime) -> bool:
    vu = _dt(offer.get("valid_until"))
    vf = _dt(offer.get("valid_from"))
    if vu is not None and vu < start_utc:
        return False
    if vf is not None and vf > end_utc:
        return False
    return True


def _price_key(offer: dict) -> tuple[int, float, float]:
    bp = offer.get("base_price_value")
    price = offer.get("sale_price") or 0.0
    return (0, bp, price) if bp else (1, price, price)


def _dt(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value)
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


# ---------------------------------------------------------------------------
# Texte
# ---------------------------------------------------------------------------

def _eur(value: float) -> str:
    return f"{value:.2f} €".replace(".", ",")


def validity_hint(offer: dict, today: date) -> str:
    """"ab Mo." wenn das Angebot erst später beginnt, sonst "bis Sa."."""
    vf = _dt(offer.get("valid_from"))
    vu = _dt(offer.get("valid_until"))
    tz = local_tz()
    if vf is not None and vf.astimezone(tz).date() > today:
        return f"ab {_WEEKDAYS[vf.astimezone(tz).weekday()]}"
    if vu is not None:
        return f"bis {_WEEKDAYS[vu.astimezone(tz).weekday()]}"
    return ""


def choice_line(choice: StapleChoice, today: date, with_hint: bool = True) -> str:
    """"Butter: 0,85 € bei Kaufland (Weihenstephan, ab Mo.)" bzw. "… kein Angebot"."""
    if choice.offer is None:
        return f"{choice.staple.name}: diese Woche kein Angebot"
    o = choice.offer
    details = [o.get("brand") or ""]
    if with_hint:
        details.append(validity_hint(o, today))
    detail_txt = ", ".join(d for d in details if d)
    top = " 🟢" if choice.is_top_price else ""
    return (
        f"{choice.staple.name}: {_eur(o.get('sale_price') or 0.0)} bei "
        f"{get_display_name(o.get('source') or '')}"
        + (f" ({detail_txt})" if detail_txt else "") + top
    )


def ha_item_text(choice: StapleChoice, today: date) -> str:
    return HA_MARKER + choice_line(choice, today)


def weekly_push_text(
    choices: list[StapleChoice],
    extra_top: list[str],
    window: tuple[date, date],
    today: date,
) -> tuple[str, str]:
    title = f"🛒 Wocheneinkauf ab {_WEEKDAYS[window[0].weekday()]} {window[0]:%d.%m.}"
    lines = [choice_line(c, today, with_hint=False) for c in choices]
    if extra_top:
        lines.append("Außerdem Top-Preise: " + ", ".join(extra_top[:3]))
    return title, "\n".join(lines)
