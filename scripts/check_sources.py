#!/usr/bin/env python3
"""
Prüft alle Märkte einmal live, OHNE etwas in die Datenbank zu schreiben.

Aufruf:  python scripts/check_sources.py

Zeigt pro Markt, ob der Abruf erlaubt ist (robots.txt), ob der Server den
Abruf zulässt und wie viele Angebote der Parser findet.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.WARNING, format="%(levelname)s  %(name)s  %(message)s")

from src.adapters.aldi_nord import AldiNordAdapter
from src.adapters.combi import CombiAdapter
from src.adapters.edeka import EdekaAdapter
from src.adapters.kaufland import KauflandAdapter
from src.adapters.trinkgut import TrinkgutAdapter
from src.config.settings import settings
from src.http_client import USER_AGENT, FetchBlocked, FetchError, RobotsDisallowed


def main() -> int:
    adapters = [
        AldiNordAdapter(),
        KauflandAdapter(store_id=settings.KAUFLAND_STORE_ID),
        TrinkgutAdapter(market_id=settings.TRINKGUT_MARKET_ID),
    ]
    if settings.EDEKA_MARKET_ID:
        adapters.append(EdekaAdapter(settings.EDEKA_MARKET_ID))
    if settings.COMBI_STORE_ID:
        adapters.append(CombiAdapter(settings.COMBI_STORE_ID, settings.COMBI_PUBLISHER_ID))

    print(f"User-Agent: {USER_AGENT}\n")
    problems = 0
    for adapter in adapters:
        name = adapter.source_name
        try:
            offers = adapter.fetch_offers()
        except RobotsDisallowed as exc:
            print(f"{name:10s}  ROBOTS     {exc}")
            problems += 1
        except FetchBlocked as exc:
            print(f"{name:10s}  BLOCKIERT  HTTP {exc.status_code}")
            problems += 1
        except FetchError as exc:
            print(f"{name:10s}  FEHLER     {exc}")
            problems += 1
        except Exception as exc:  # Parser- oder sonstige Fehler
            print(f"{name:10s}  FEHLER     {type(exc).__name__}: {exc}")
            problems += 1
        else:
            label = "OK" if offers else "LEER"
            if not offers:
                problems += 1
            print(f"{name:10s}  {label:9s}  {len(offers)} Angebote")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
