"""
Entscheidet, welche Wishlist-Treffer eine Push-Benachrichtigung auslösen.

Ein Push kommt, wenn ein aktuell gültiges Angebot zu einem aktiven Wishlist-Eintrag
- historisch ein Top-Preis ist (Ampel 🟢 „Sehr gut“: günstiger als die meisten
  Preise der letzten 90 Tage), oder
- unter einer selbst gesetzten Alarm-Schwelle des Eintrags liegt.

Jedes Angebot wird pro Gültigkeitszeitraum nur einmal gemeldet (Tabelle alerts_sent).
Bei mehr als MAX_SINGLE_PUSHES Treffern kommt eine Sammel-Nachricht.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from src.config.markets import get_display_name
from src.utils.formatting import format_german_date

if TYPE_CHECKING:
    from src.db.repository import OfferRepository
    from src.matching.matcher import MatchedProduct
    from src.notifications.push_sender import HomeAssistantPush

log = logging.getLogger(__name__)

MAX_SINGLE_PUSHES = 3

ALERT_TYPE_TOP = "push_top"
ALERT_TYPE_THRESHOLD = "push_threshold"


@dataclass
class PushCandidate:
    item_name: str
    offer: dict
    reason: str          # ALERT_TYPE_TOP oder ALERT_TYPE_THRESHOLD
    rating_text: str


def find_push_candidates(
    matched_products: list[MatchedProduct],
    repository: OfferRepository,
    now: datetime | None = None,
) -> list[PushCandidate]:
    now = now or datetime.now(timezone.utc)
    candidates: list[PushCandidate] = []

    for mp in matched_products:
        item = mp.wishlist_item
        offer = mp.primary_offer
        if not item.active or not _is_current(offer, now):
            continue

        reason = None
        rating = mp.price_rating
        if rating is not None and rating.level == "green":
            reason = ALERT_TYPE_TOP
        elif item.alert_enabled and _below_threshold(item, offer):
            reason = ALERT_TYPE_THRESHOLD
        if reason is None:
            continue

        source = offer.get("source") or ""
        slug = offer.get("product_slug") or ""
        if repository.has_alert_been_sent(item.name, source, slug, reason, offer.get("valid_from")):
            continue

        candidates.append(PushCandidate(
            item_name=item.name,
            offer=offer,
            reason=reason,
            rating_text=rating.explanation if rating else "",
        ))

    # Beste Rabatte zuerst
    candidates.sort(key=lambda c: -(c.offer.get("discount_percent") or 0))
    return candidates


def send_push_notifications(
    matched_products: list[MatchedProduct],
    repository: OfferRepository,
    pusher: HomeAssistantPush,
    dashboard_url: str | None = None,
) -> int:
    """Sendet Pushs für neue Top-Angebote. Gibt die Anzahl gemeldeter Angebote zurück."""
    candidates = find_push_candidates(matched_products, repository)
    if not candidates:
        return 0

    if len(candidates) <= MAX_SINGLE_PUSHES:
        delivered_any = False
        for c in candidates:
            title, message = format_single(c)
            if pusher.send(title, message, url=dashboard_url,
                           tag=f"prospekt-{c.offer.get('source')}-{c.offer.get('product_slug')}"):
                _mark_sent(repository, c, pusher.services)
                delivered_any = True
        return len(candidates) if delivered_any else 0

    title, message = format_summary(candidates)
    if pusher.send(title, message, url=dashboard_url, tag="prospekt-sammel"):
        for c in candidates:
            _mark_sent(repository, c, pusher.services)
        return len(candidates)
    return 0


# ---------------------------------------------------------------------------
# Texte
# ---------------------------------------------------------------------------

def format_single(c: PushCandidate) -> tuple[str, str]:
    o = c.offer
    price = o.get("sale_price") or 0.0
    market = get_display_name(o.get("source") or "")
    icon = "🟢" if c.reason == ALERT_TYPE_TOP else "🔔"
    title = f"{icon} {c.item_name}: {_eur(price)} bei {market}"

    parts = [" ".join(p for p in (o.get("name"), o.get("brand")) if p)]
    orig = o.get("original_price")
    if orig and orig > price:
        disc = o.get("discount_percent")
        label = "UVP" if (o.get("original_price_label") or "").upper() == "UVP" else "statt"
        parts.append(f"{label} {_eur(orig)}" + (f" (−{disc:.0f} %)" if disc else ""))
    bp = o.get("base_price_value")
    if bp:
        parts.append(f"{_eur(bp)}/{o.get('base_price_unit') or '?'}")
    until = format_german_date(o.get("valid_until"))
    if until:
        parts.append(f"gültig bis {until}")
    message = " · ".join(parts)
    if c.reason == ALERT_TYPE_TOP:
        message += "\nTop-Preis im Vergleich zu den letzten Wochen."
    else:
        message += "\nUnter deinem Wunschpreis."
    return title, message


def format_summary(candidates: list[PushCandidate]) -> tuple[str, str]:
    title = f"🟢 {len(candidates)} Top-Angebote auf deiner Wishlist"
    lines = []
    for c in candidates[:6]:
        o = c.offer
        lines.append(
            f"{c.item_name}: {_eur(o.get('sale_price') or 0.0)} "
            f"bei {get_display_name(o.get('source') or '')}"
        )
    if len(candidates) > 6:
        lines.append(f"… und {len(candidates) - 6} weitere")
    return title, "\n".join(lines)


def _eur(value: float) -> str:
    return f"{value:.2f} €".replace(".", ",")


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _is_current(offer: dict, now: datetime) -> bool:
    vf = offer.get("valid_from")
    if not vf:
        return True
    try:
        return datetime.fromisoformat(vf) <= now
    except (TypeError, ValueError):
        return True


def _below_threshold(item, offer: dict) -> bool:
    if item.alert_max_total_price is not None:
        if (offer.get("sale_price") or 0.0) < item.alert_max_total_price:
            return True
    if item.alert_max_base_price is not None:
        bp = offer.get("base_price_value")
        if bp is not None and bp < item.alert_max_base_price:
            return True
    return False


def _mark_sent(repository: OfferRepository, c: PushCandidate, services: list[str]) -> None:
    repository.save_alert_sent(
        c.item_name,
        c.offer.get("source") or "",
        c.offer.get("product_slug") or "",
        c.reason,
        c.offer.get("valid_from"),
        [f"notify.{s}" for s in services],
    )
