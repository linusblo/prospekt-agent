#!/usr/bin/env python3
"""
Holt Push-Meldungen nach, die in der Ruhezeit zurückgehalten wurden.

Läuft im Add-on täglich kurz nach Ende der Ruhezeit (PUSH_QUIET_END + 30 Min.).
Bereits gemeldete Angebote werden nicht erneut geschickt.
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
log = logging.getLogger("send_pushes")

from src.config.settings import settings
from src.db.repository import OfferRepository
from src.pipeline import flatten, match_products, push_new_deals, run_lock


def main() -> None:
    db_path = os.getenv("DB_PATH", "data/offers.db")
    with run_lock(db_path) as acquired:
        if not acquired:
            log.info("Abruf läuft gerade — dessen Push-Schritt übernimmt das.")
            return
        repo = OfferRepository(db_path)
        pushed = push_new_deals(repo, flatten(match_products(repo, db_path)), settings)
        if pushed is None:
            log.info("Push nicht konfiguriert oder Ruhezeit → nichts gesendet.")
        else:
            log.info("%d Angebot(e) per Push gemeldet.", pushed)


if __name__ == "__main__":
    main()
