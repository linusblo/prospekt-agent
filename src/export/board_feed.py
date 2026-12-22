"""
Angebots-Liste fürs Wandtablet (TileBoard).

Nach jedem Lauf landet eine kompakte JSON-Datei mit ALLEN aktuellen Angeboten im
Static-Ordner des Dashboards. Streamlit liefert sie im Heimnetz aus unter
    http://<HA-IP>:8501/app/static/angebote.json

Inhalt: nur öffentliche Angebotsdaten und die Markierung, was auf der Wishlist
steht — keine Zugangsdaten, keine persönlichen Daten.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from src.config.markets import get_display_name
from src.utils.dates import local_now, local_tz
from src.utils.formatting import real_original_price

if TYPE_CHECKING:
    from src.matching.matcher import MatchedProduct

log = logging.getLogger(__name__)

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "dashboard" / "static" / "angebote.json"


def feed_path() -> Path:
    return Path(os.getenv("BOARD_FEED_PATH") or DEFAULT_PATH)


def _local_day(value: str | None) -> str | None:
    """Zeitpunkt aus der DB (UTC) → Kalendertag in deutscher Zeit, "2026-12-24"."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (dt.astimezone(local_tz()) if dt.tzinfo else dt).date().isoformat()


def _base_price(o: dict) -> str:
    value, unit = o.get("base_price_value"), o.get("base_price_unit")
    if not value or not unit:
        return ""
    prefix = "ab " if o.get("base_price_has_prefix") or o.get("base_price_value_max") else ""
    return f"{prefix}{value:.2f} €/{unit}".replace(".", ",")


def _entry(o: dict, wanted: bool, top: bool) -> dict:
    price = o.get("sale_price") or 0.0
    was = real_original_price(o)
    entry = {
        "m": o.get("source") or "",
        "n": " ".join((o.get("name") or "").split())[:70],
        "k": " ".join((o.get("brand") or "").split())[:30],
        "p": round(price, 2),
        "s": round((1 - price / was) * 100) if was and was > price else None,
        "c": round(o["card_price"], 2) if o.get("card_price") else None,
        "e": " ".join((o.get("sales_unit_raw") or "").split())[:30],
        "g": _base_price(o),
        "v": _local_day(o.get("valid_from")),
        "b": _local_day(o.get("valid_until")),
        "w": 1 if wanted else None,
        "t": 1 if top else None,
    }
    return {k: v for k, v in entry.items() if v not in (None, "")}


def build_board_feed(
    offers: list[dict],
    results_by_item: dict[str, list[MatchedProduct]],
    now: datetime | None = None,
) -> dict:
    now = now or local_now()
    today: date = now.date()

    wanted: set[tuple] = set()
    top: set[tuple] = set()
    for products in results_by_item.values():
        for mp in products:
            primary = mp.primary_offer
            for o in (primary, *mp.alternative_offers):
                wanted.add((o.get("source"), o.get("product_slug")))
            if mp.price_rating and mp.price_rating.level == "green":
                top.add((primary.get("source"), primary.get("product_slug")))

    entries: dict[tuple, dict] = {}
    for o in offers:
        if not o.get("sale_price"):
            continue
        key = (o.get("source"), o.get("product_slug"))
        e = _entry(o, key in wanted, key in top)
        if e.get("b") and e["b"] < today.isoformat():
            continue
        # Aldi führt denselben Artikel manchmal mehrfach: nur einmal zeigen.
        same = (e["m"], e["n"].lower(), e.get("k", "").lower(), e["p"], e.get("e"), e.get("v"))
        if same in entries:
            for flag in ("w", "t"):
                if e.get(flag):
                    entries[same][flag] = 1
            continue
        entries[same] = e

    # Größte echte Ersparnis zuerst, danach alphabetisch
    result = sorted(entries.values(), key=lambda e: (-e.get("s", 0), e["n"].lower()))
    return {
        "stand": now.isoformat(timespec="minutes"),
        "maerkte": {m: get_display_name(m) for m in sorted({e["m"] for e in result})},
        "angebote": result,
    }


def write_board_feed(feed: dict, path: Path | None = None) -> Path:
    """Schreibt die Datei in einem Rutsch, damit das Tablet nie eine halbe Datei liest."""
    path = path or feed_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(feed, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)
    log.info("Angebots-Liste fürs Wandtablet: %d Angebote.", len(feed["angebote"]))
    return path
