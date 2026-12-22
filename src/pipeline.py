"""
Gemeinsame Bausteine für alle Läufe des Agenten.

Der tägliche Lauf (scripts/run_agent.py), der „Aktualisieren“-Button im
Dashboard, das morgendliche Nachholen von Pushs und die Wochen-Zusammenfassung
nutzen dieselben Funktionen — so verhalten sich alle Wege gleich.
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Iterator

from src.utils.dates import in_quiet_hours, local_now, parse_hhmm

if TYPE_CHECKING:
    from src.config.settings import Settings
    from src.db.repository import OfferRepository
    from src.matching.matcher import MatchedProduct

log = logging.getLogger(__name__)

# Alle Märkte, für die es einen Adapter gibt.
KNOWN_SOURCES: tuple[str, ...] = ("aldi_nord", "kaufland", "trinkgut", "edeka", "combi")


def active_sources(cfg: "Settings") -> set[str]:
    """Märkte, die laut Einstellungen abgerufen werden (Edeka/Combi nur mit Filial-ID)."""
    sources = {"aldi_nord", "kaufland", "trinkgut"}
    if cfg.EDEKA_MARKET_ID:
        sources.add("edeka")
    if cfg.COMBI_STORE_ID:
        sources.add("combi")
    return sources


# ---------------------------------------------------------------------------
# Lauf-Sperre: nie zwei Abrufe gleichzeitig (Zeitplan + Button)
# ---------------------------------------------------------------------------

@contextmanager
def run_lock(db_path: str) -> Iterator[bool]:
    """
    Exklusive Sperre neben der Datenbank. Liefert True, wenn dieser Lauf die
    Sperre bekommen hat, sonst False (ein anderer Lauf ist gerade aktiv).
    Auf Systemen ohne fcntl (Windows) gibt es keine Sperre.
    """
    try:
        import fcntl
    except ImportError:          # pragma: no cover — Windows-Entwicklung
        yield True
        return

    lock_path = f"{db_path}.lock"
    os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
    fh = open(lock_path, "w")    # noqa: SIM115
    try:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
    finally:
        fh.close()


# ---------------------------------------------------------------------------
# Abgeschaltete Märkte
# ---------------------------------------------------------------------------

def purge_inactive_sources(repository: OfferRepository, active_sources: set[str]) -> dict[str, int]:
    """
    Entfernt Angebote von Märkten, deren Adapter abgeschaltet ist — sie würden
    sonst bis zu ihrem Ablaufdatum veraltet weiter angezeigt.
    Die Preis-Historie bleibt erhalten.
    """
    removed: dict[str, int] = {}
    for source in KNOWN_SOURCES:
        if source in active_sources:
            continue
        n = repository.delete_all_offers_for_source(source)
        if n:
            removed[source] = n
            log.info("Markt %s ist abgeschaltet — %d alte Angebote entfernt.", source, n)
    return removed


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

def match_products(repository: OfferRepository, db_path: str) -> dict[str, list[MatchedProduct]]:
    """Gleicht alle aktiven Angebote mit der Wishlist ab (inkl. ausgeblendeter Produkte)."""
    from src.matching.matcher import Matcher
    from src.matching.wishlist import Wishlist

    wishlist = Wishlist.from_db(db_path)
    if not wishlist.items:
        return {}
    matcher = Matcher(
        wishlist, food_only=True, repository=repository,
        excluded=repository.get_all_excludes_as_matcher_dict(),
    )
    return matcher.match_all(repository.get_active_offers())


def flatten(results_by_item: dict[str, list[MatchedProduct]]) -> list[MatchedProduct]:
    return [mp for products in results_by_item.values() for mp in products]


# ---------------------------------------------------------------------------
# Pushs
# ---------------------------------------------------------------------------

def quiet_now(cfg: Settings, now_local: datetime | None = None) -> bool:
    return in_quiet_hours(
        now_local or local_now(),
        parse_hhmm(cfg.PUSH_QUIET_START),
        parse_hhmm(cfg.PUSH_QUIET_END),
    )


def push_new_deals(
    repository: OfferRepository,
    products: list[MatchedProduct],
    cfg: Settings,
    now_local: datetime | None = None,
) -> int | None:
    """
    Meldet neue Top-Angebote per Push. Gibt die Anzahl gemeldeter Angebote zurück,
    oder None, wenn nichts gesendet werden darf (Push aus oder Ruhezeit).
    In der Ruhezeit wird nichts als „gesendet“ markiert — der nächste Lauf
    außerhalb der Ruhezeit holt die Meldung nach.
    """
    if not cfg.push_configured:
        return None
    if quiet_now(cfg, now_local):
        log.info("Ruhezeit (%s–%s) — Pushs werden später nachgeholt.",
                 cfg.PUSH_QUIET_START, cfg.PUSH_QUIET_END)
        return None

    from src.notifications.push_checker import send_push_notifications
    from src.notifications.push_sender import HomeAssistantPush

    return send_push_notifications(
        products, repository, HomeAssistantPush.from_settings(cfg),
        dashboard_url=cfg.DASHBOARD_URL or None,
    )


# ---------------------------------------------------------------------------
# iPhone-Widget
# ---------------------------------------------------------------------------

def update_widget_feed(
    repository: OfferRepository,
    results_by_item: dict[str, list[MatchedProduct]],
    cfg: Settings,
) -> bool:
    """Aktualisiert den Angebots-Feed des Widgets (nächste 7 Tage), falls eingerichtet."""
    if not (cfg.WIDGET_GIST_ID and cfg.WIDGET_GITHUB_TOKEN):
        return False
    from src.export.widget_feed import build_feed, publish_feed
    from src.shopping.staples import build_weekly_list, shopping_window

    window = shopping_window(local_now().date())
    choices = build_weekly_list(repository.get_staples(), results_by_item, window)
    try:
        return publish_feed(build_feed(results_by_item, choices, window), cfg)
    except Exception:            # das Widget darf nie den Lauf kaputt machen
        log.warning("Widget-Feed fehlgeschlagen.", exc_info=True)
        return False


# ---------------------------------------------------------------------------
# Wandtablet (TileBoard)
# ---------------------------------------------------------------------------

def update_board_feed(
    repository: OfferRepository,
    results_by_item: dict[str, list[MatchedProduct]],
) -> bool:
    """Legt alle aktuellen Angebote als JSON fürs Wandtablet im Heimnetz ab."""
    from src.export.board_feed import build_board_feed, write_board_feed

    try:
        write_board_feed(build_board_feed(repository.get_active_offers(), results_by_item))
        return True
    except Exception:            # das Tablet darf nie den Lauf kaputt machen
        log.warning("Angebots-Liste fürs Wandtablet fehlgeschlagen.", exc_info=True)
        return False
