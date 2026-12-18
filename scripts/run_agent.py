#!/usr/bin/env python3
"""Einstiegspunkt: Angebote laden, speichern, gegen Wunschliste abgleichen."""
from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("run_agent")

from src.adapters.aldi_nord import AldiNordAdapter
from src.adapters.kaufland import KauflandAdapter
from src.adapters.trinkgut import TrinkgutAdapter
from src.adapters.edeka import EdekaAdapter
from src.adapters.combi import CombiAdapter
from src.adapters.base import SupermarketAdapter
from src.http_client import FetchBlocked, FetchError, RobotsDisallowed
from src.config.settings import settings
from src.db.repository import (
    OfferRepository,
    SCRAPE_STATUS_BLOCKED,
    SCRAPE_STATUS_EMPTY,
    SCRAPE_STATUS_ERROR,
    SCRAPE_STATUS_OK,
    SCRAPE_STATUS_ROBOTS,
    SCRAPE_STATUS_SUSPICIOUS,
)
from src.matching.matcher import Matcher
from src.matching.wishlist import Wishlist

ADAPTERS: list[SupermarketAdapter] = [
    AldiNordAdapter(),
    KauflandAdapter(store_id=settings.KAUFLAND_STORE_ID),
    TrinkgutAdapter(market_id=settings.TRINKGUT_MARKET_ID),
]

# Edeka nur wenn Filial-ID konfiguriert
if settings.EDEKA_MARKET_ID:
    ADAPTERS.append(EdekaAdapter(settings.EDEKA_MARKET_ID))

if settings.COMBI_STORE_ID:
    ADAPTERS.append(CombiAdapter(settings.COMBI_STORE_ID, settings.COMBI_PUBLISHER_ID))


# Ein Abruf gilt als verdächtig, wenn er weniger als diesen Anteil der
# üblichen Angebotsanzahl liefert (z. B. halbe Seite geladen, Layout geändert).
SUSPICIOUS_RATIO = 0.3


def _run_adapter(
    adapter: SupermarketAdapter,
    repo: OfferRepository,
    sources_without_dates: set[str],
) -> int:
    """
    Führt einen Adapter aus, speichert die Angebote ausfallsicher und
    protokolliert den Status. Gibt die Anzahl gespeicherter Angebote zurück.
    """
    source = adapter.source_name
    started = datetime.now(timezone.utc)
    log.info("Lade Angebote von %s …", source)

    try:
        offers = adapter.fetch_offers()
    except RobotsDisallowed as exc:
        # robots.txt ist ein dauerhaftes "Nein": alte Angebote dieses Markts lassen
        # sich nie mehr aktualisieren und würden veraltet weiter angezeigt.
        # Erst beim zweiten Mal in Folge löschen — ein einmaliger Ausreißer
        # (z. B. kurzzeitig fehlerhafte robots.txt) kostet so keine Daten.
        previous = {r["source"]: r["status"] for r in repo.get_latest_scrape_runs()}.get(source)
        removed = 0
        if previous == SCRAPE_STATUS_ROBOTS:
            removed = repo.delete_all_offers_for_source(source)
        log.warning("  %s übersprungen: %s (%d alte Angebote entfernt)", source, exc, removed)
        repo.record_scrape_run(source, SCRAPE_STATUS_ROBOTS, 0, started, str(exc))
        return 0
    except FetchBlocked as exc:
        log.warning("  %s blockiert den Abruf (HTTP %d) – alter Stand bleibt erhalten",
                    source, exc.status_code)
        repo.record_scrape_run(source, SCRAPE_STATUS_BLOCKED, 0, started, str(exc))
        return 0
    except FetchError as exc:
        log.error("  %s nicht erreichbar: %s – alter Stand bleibt erhalten", source, exc)
        repo.record_scrape_run(source, SCRAPE_STATUS_ERROR, 0, started, str(exc))
        return 0
    except Exception as exc:
        log.error("  Fehler bei %s – alter Stand bleibt erhalten", source, exc_info=True)
        repo.record_scrape_run(source, SCRAPE_STATUS_ERROR, 0, started,
                               f"{type(exc).__name__}: {exc}")
        return 0

    if not offers:
        log.warning("  Keine Angebote gefunden – alter Stand bleibt erhalten")
        repo.record_scrape_run(source, SCRAPE_STATUS_EMPTY, 0, started)
        return 0

    typical = repo.get_typical_offer_count(source)
    suspicious = typical is not None and typical >= 10 and len(offers) < typical * SUSPICIOUS_RATIO

    try:
        if source in sources_without_dates and not suspicious:
            saved = repo.replace_offers_for_source(source, offers)
        else:
            # Bei verdächtig wenigen Angeboten wird nichts gelöscht, nur ergänzt.
            saved = repo.upsert_many(offers)
        repo.save_price_history_batch(offers)
    except Exception as exc:
        log.error("  Speichern für %s fehlgeschlagen – alter Stand bleibt erhalten",
                  source, exc_info=True)
        repo.record_scrape_run(source, SCRAPE_STATUS_ERROR, 0, started,
                               f"Speichern fehlgeschlagen: {type(exc).__name__}: {exc}")
        return 0

    if suspicious:
        msg = f"nur {len(offers)} statt üblicherweise ~{typical} Angebote"
        log.warning("  %s: %s – vorhandene Angebote wurden nicht gelöscht", source, msg)
        repo.record_scrape_run(source, SCRAPE_STATUS_SUSPICIOUS, saved, started, msg)
    else:
        log.info("  %d Angebote gespeichert", saved)
        repo.record_scrape_run(source, SCRAPE_STATUS_OK, saved, started)
    return saved


def main() -> None:
    log.info("Prospekt-Agent gestartet")

    db_path = os.getenv("DB_PATH", "data/offers.db")
    repo = OfferRepository(db_path)

    # ── Abgelaufene Angebote bereinigen ──
    cleaned = repo.cleanup_expired_offers()
    if cleaned:
        log.info("Bereinigt: %d abgelaufene Angebote gelöscht", cleaned)

    # ── Angebote von allen Adaptern laden ──
    # Adapter ohne Datums-Felder: alte Angebote werden ERST NACH einem
    # erfolgreichen Abruf ersetzt (Trinkgut hat kein valid_until).
    _SOURCES_WITHOUT_DATES = {"trinkgut"}

    total_offers = 0
    for adapter in ADAPTERS:
        total_offers += _run_adapter(adapter, repo, _SOURCES_WITHOUT_DATES)

    repo.cleanup_old_scrape_runs()

    if total_offers == 0:
        log.error("Keine Angebote von keinem Adapter – Abbruch.")
        sys.exit(1)

    log.info("Gesamt: %d Angebote in DB (%d gesamt)", total_offers, repo.count())

    # ── Wishlist laden ──
    wishlist = Wishlist.from_db(db_path)
    if not wishlist.items:
        log.warning("Keine Wishlist-Einträge in DB. Bitte 'python scripts/migrate_wishlist.py' ausführen.")
        return
    log.info("%d aktive Wunschlisten-Einträge", len(wishlist.active_items))

    # ── Matching über alle aktiven Angebote ──
    active_offers = repo.get_active_offers()
    # Ausgeblendete Produkte (Dashboard „✕“) auch hier berücksichtigen → keine Pushs dafür
    matcher = Matcher(
        wishlist, food_only=True, repository=repo,
        excluded=repo.get_all_excludes_as_matcher_dict(),
    )
    results_by_item = matcher.match_all(active_offers)

    any_match = False
    for item_name, products in results_by_item.items():
        if not products:
            continue
        any_match = True
        print(f"\n{'='*62}")
        print(f"  {item_name}  —  {len(products)} Treffer")
        print(f"{'='*62}")
        for mp in products:
            _print_offer(mp.primary_offer, mp.primary_market_count, mp.alternative_offers)

    if not any_match:
        print("\nKeine Wunschlisten-Treffer in den aktuellen Angeboten.")

    # ── Push-Benachrichtigungen (Home Assistant) ──
    if settings.push_configured:
        from src.notifications.push_checker import send_push_notifications
        from src.notifications.push_sender import HomeAssistantPush

        all_products = [mp for prods in results_by_item.values() for mp in prods]
        pushed = send_push_notifications(
            all_products, repo, HomeAssistantPush.from_settings(settings),
            dashboard_url=settings.DASHBOARD_URL or None,
        )
        log.info("%d Angebot(e) per Push gemeldet.", pushed)
    else:
        log.info("Push nicht konfiguriert → übersprungen.")

    # ── E-Mail-Alarme prüfen ──
    if settings.email_configured:
        from src.notifications.email_sender import EmailSender
        from src.notifications.alert_checker import check_and_send_alerts

        all_products = [mp for prods in results_by_item.values() for mp in prods]
        sender = EmailSender(settings)
        sent = check_and_send_alerts(
            all_products, repo, sender, settings.DEFAULT_ALERT_RECIPIENTS
        )
        if sent:
            log.info("%d Alarm-E-Mail(s) versendet.", sent)
        else:
            log.info("Keine Alarme ausgelöst.")
    else:
        log.info("E-Mail nicht konfiguriert → Alarm-Prüfung übersprungen.")

    log.info("Fertig.")


def _print_offer(o: dict, duplicate_count: int = 1, alternatives: list[dict] | None = None) -> None:
    name       = o.get("name") or "?"
    brand      = o.get("brand") or ""
    source     = o.get("source") or ""
    price      = o.get("sale_price") or 0.0
    original   = o.get("original_price")
    base_val   = o.get("base_price_value")
    base_unit  = o.get("base_price_unit") or ""
    unit_raw   = o.get("sales_unit_raw") or ""
    valid_until = (o.get("valid_until") or "")[:10] or "?"
    card_price = o.get("card_price")

    header = f"  • [{source}] {name}"
    if duplicate_count > 1:
        header += f"  ({duplicate_count}x im Sortiment)"
    print(header)

    price_str = f"{price:.2f} €"
    if original:
        savings  = original - price
        discount = o.get("discount_percent") or 0.0
        price_str += f"  (statt {original:.2f} €  |  -{discount:.0f}%  |  spare {savings:.2f} €)"
    if card_price:
        price_str += f"  |  Card: {card_price:.2f} €"
    print(f"    Preis:      {price_str}")

    if unit_raw:
        content_str = unit_raw
        if base_val and base_unit:
            content_str += f"   →   {base_val:.2f} € / {base_unit}"
        print(f"    Inhalt:     {content_str}")

    print(f"    Gültig bis: {valid_until}")
    if brand:
        print(f"    Marke:      {brand}")
    if alternatives:
        from src.config.markets import get_display_name
        for alt in alternatives:
            alt_price = alt.get("sale_price") or 0.0
            alt_market = get_display_name(alt.get("source") or "")
            print(f"    Auch bei:   {alt_market} — {alt_price:.2f} €")


if __name__ == "__main__":
    main()
