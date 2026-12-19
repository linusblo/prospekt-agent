#!/usr/bin/env python3
"""
Wochen-Zusammenfassung: Wocheneinkauf für die kommende Woche (Mo.–Sa.) als Push
und in die Einkaufsliste von Home Assistant. Läuft im Add-on sonntags (WEEKLY_SUMMARY).
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
                    datefmt="%H:%M:%S")
log = logging.getLogger("weekly_summary")

from src.config.settings import settings
from src.db.repository import OfferRepository
from src.shopping.staples import choice_line
from src.shopping.weekly import send_weekly_summary


def main() -> None:
    db_path = os.getenv("DB_PATH", "data/offers.db")
    result = send_weekly_summary(OfferRepository(db_path), db_path, settings)
    log.info("Wocheneinkauf %s–%s:", result.window[0], result.window[1])
    for c in result.choices:
        log.info("  %s", choice_line(c, result.window[0]))
    log.info("Push an %d Gerät(e); HA-Einkaufsliste: %s", result.pushed,
             result.ha_error or (f"{result.ha_added} Einträge" if result.ha_added is not None else "aus"))


if __name__ == "__main__":
    main()
