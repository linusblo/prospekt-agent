"""Wocheneinkauf berechnen, an Home Assistant übergeben und als Push zusammenfassen."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from src.config.markets import get_display_name
from src.pipeline import match_products
from src.shopping.ha_todo import HomeAssistantTodo
from src.shopping.staples import (
    StapleChoice,
    build_weekly_list,
    ha_item_text,
    next_week_window,
    weekly_push_text,
)
from src.utils.dates import end_of_day_utc, local_now, start_of_day_utc

if TYPE_CHECKING:
    from src.config.settings import Settings
    from src.db.repository import OfferRepository
    from src.matching.matcher import MatchedProduct

log = logging.getLogger(__name__)


@dataclass
class WeeklyResult:
    window: tuple[date, date]
    choices: list[StapleChoice]
    pushed: int = 0
    ha_added: int | None = None     # None = kein Abgleich (aus oder Fehler)
    ha_error: str | None = None


def compute_choices(
    repository: OfferRepository,
    db_path: str,
    window: tuple[date, date],
    results_by_item: dict[str, list[MatchedProduct]] | None = None,
) -> list[StapleChoice]:
    if results_by_item is None:
        results_by_item = match_products(repository, db_path)
    return build_weekly_list(repository.get_staples(), results_by_item, window)


def sync_ha_list(choices: list[StapleChoice], cfg: Settings, today: date | None = None) -> int:
    """Überträgt den Wocheneinkauf in die HA-Einkaufsliste. Gibt die Anzahl Einträge zurück."""
    todo = HomeAssistantTodo.from_settings(cfg)
    if todo is None:
        raise RuntimeError("Home-Assistant-Einkaufsliste ist nicht eingerichtet.")
    today = today or local_now().date()
    _, added = todo.replace_agent_items([ha_item_text(c, today) for c in choices])
    return added


def _extra_top_prices(
    results_by_item: dict[str, list[MatchedProduct]],
    choices: list[StapleChoice],
    window: tuple[date, date],
) -> list[str]:
    """Weitere Top-Preise (🟢) der Wishlist im Zeitraum, die nicht schon im Einkauf stehen."""
    chosen = {(c.offer.get("source"), c.offer.get("product_slug")) for c in choices if c.offer}
    start, end = start_of_day_utc(window[0]).isoformat(), end_of_day_utc(window[1]).isoformat()
    out: list[str] = []
    for item_name, products in results_by_item.items():
        for mp in products:
            o = mp.primary_offer
            if not (mp.price_rating and mp.price_rating.level == "green"):
                continue
            if (o.get("source"), o.get("product_slug")) in chosen:
                continue
            if (o.get("valid_until") or "9999") < start or (o.get("valid_from") or "") > end:
                continue
            price = f"{(o.get('sale_price') or 0.0):.2f} €".replace(".", ",")
            out.append(f"{item_name} {price} ({get_display_name(o.get('source') or '')})")
            break   # ein Top-Preis je Wishlist-Eintrag reicht
    return out


def send_weekly_summary(
    repository: OfferRepository,
    db_path: str,
    cfg: Settings,
    today: date | None = None,
) -> WeeklyResult:
    """Sonntags-Zusammenfassung: Wocheneinkauf für Mo.–Sa. als Push + in die HA-Einkaufsliste."""
    today = today or local_now().date()
    window = next_week_window(today)
    results_by_item = match_products(repository, db_path)
    choices = compute_choices(repository, db_path, window, results_by_item)
    result = WeeklyResult(window=window, choices=choices)

    if cfg.push_configured and choices:
        from src.notifications.push_sender import HomeAssistantPush

        title, message = weekly_push_text(
            choices, _extra_top_prices(results_by_item, choices, window), window, today,
        )
        result.pushed = HomeAssistantPush.from_settings(cfg).send(
            title, message, url=cfg.DASHBOARD_URL or None, tag="prospekt-woche",
        )

    if cfg.SHOPPING_LIST_ENTITY and cfg.ha_configured and choices:
        try:
            result.ha_added = sync_ha_list(choices, cfg, today)
        except Exception as exc:     # HA nicht erreichbar o. Ä. — Push ist trotzdem raus
            result.ha_error = str(exc)
            log.warning("HA-Einkaufsliste nicht aktualisiert: %s", exc)
    return result
