"""
Angebots-Feed fürs iPhone-Widget.

Das Widget kann den Home-Assistant-Server von unterwegs nicht erreichen. Darum
legt der Agent nach jedem Lauf eine kleine JSON-Datei mit den besten Angeboten
der nächsten 7 Tage in ein (unlistetes) GitHub-Gist; das Widget liest sie dort.

Inhalt: nur öffentliche Angebotspreise und die Namen der Wishlist-/Einkaufs-
Artikel — keine Zugangsdaten, keine Orte, keine persönlichen Daten.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING

import requests

from src.config.markets import get_display_name
from src.shopping.staples import StapleChoice, validity_hint
from src.utils.dates import end_of_day_utc, local_now, start_of_day_utc
from src.utils.formatting import real_original_price
from src.utils.source_urls import get_overview_url

if TYPE_CHECKING:
    from src.config.settings import Settings
    from src.matching.matcher import MatchedProduct

log = logging.getLogger(__name__)

FEED_FILENAME = "prospekt-deals.json"
MAX_DEALS = 12
_TIMEOUT_SECONDS = 15


def _deal_entry(item_name: str, mp: MatchedProduct, today: date) -> dict:
    o = mp.primary_offer
    price = o.get("sale_price") or 0.0
    was = real_original_price(o)
    pct = round((1 - price / was) * 100) if was and was > price else None
    return {
        "item": item_name,
        "name": " ".join(p for p in (o.get("brand"), o.get("name")) if p)[:60],
        "price": round(price, 2),
        "was": round(was, 2) if was else None,
        "pct": pct,
        "unit": (o.get("sales_unit_raw") or "")[:30],
        "market": get_display_name(o.get("source") or ""),
        "hint": validity_hint(o, today),
        "top": bool(mp.price_rating and mp.price_rating.level == "green"),
        "url": get_overview_url(o.get("source") or "") or "",
    }


def build_feed(
    results_by_item: dict[str, list[MatchedProduct]],
    choices: list[StapleChoice],
    window: tuple[date, date],
    now: datetime | None = None,
) -> dict:
    now = now or local_now()
    today = now.date()
    start = start_of_day_utc(window[0]).isoformat()
    end = end_of_day_utc(window[1]).isoformat()

    deals: list[tuple[tuple, dict]] = []
    for item_name, products in results_by_item.items():
        for mp in products:
            o = mp.primary_offer
            if (o.get("valid_until") or "9999") < start or (o.get("valid_from") or "") > end:
                continue
            entry = _deal_entry(item_name, mp, today)
            # Top-Preise zuerst, dann echter Rabatt, dann Preis
            key = (0 if entry["top"] else 1, -(entry["pct"] or 0), entry["price"])
            deals.append((key, entry))
    deals.sort(key=lambda d: d[0])

    staples = []
    for c in choices:
        if c.offer is None:
            staples.append({"name": c.staple.name, "price": None})
            continue
        o = c.offer
        staples.append({
            "name": c.staple.name,
            "price": round(o.get("sale_price") or 0.0, 2),
            "brand": (o.get("brand") or "")[:24],
            "market": get_display_name(o.get("source") or ""),
            "hint": validity_hint(o, today),
            "top": c.is_top_price,
            "url": get_overview_url(o.get("source") or "") or "",
        })

    return {
        "updated": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "from": window[0].isoformat(),
        "to": window[1].isoformat(),
        "staples": staples,
        "deals": [d[1] for d in deals[:MAX_DEALS]],
    }


def publish_feed(feed: dict, cfg: Settings, session: requests.Session | None = None) -> bool:
    """Schreibt den Feed ins Gist. False, wenn nicht eingerichtet oder fehlgeschlagen."""
    if not (cfg.WIDGET_GIST_ID and cfg.WIDGET_GITHUB_TOKEN):
        return False
    session = session or requests.Session()
    try:
        resp = session.patch(
            f"https://api.github.com/gists/{cfg.WIDGET_GIST_ID}",
            json={"files": {FEED_FILENAME: {"content": json.dumps(feed, ensure_ascii=False, indent=1)}}},
            headers={
                "Authorization": f"Bearer {cfg.WIDGET_GITHUB_TOKEN}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        log.warning("Widget-Feed nicht hochgeladen: %s", exc)
        return False
    if resp.status_code >= 400:
        log.warning("Widget-Feed abgelehnt: HTTP %d (Gist-ID oder Schlüssel prüfen)", resp.status_code)
        return False
    log.info("Widget-Feed aktualisiert (%d Angebote, %d Einkaufs-Artikel).",
             len(feed["deals"]), len(feed["staples"]))
    return True
