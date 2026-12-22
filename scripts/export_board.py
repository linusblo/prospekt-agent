#!/usr/bin/env python3
"""
Schreibt die Angebots-Liste fürs Wandtablet aus der vorhandenen Datenbank,
ohne Märkte abzurufen. Läuft beim Start des Add-ons: Nach einem Update ist der
Container leer, die Liste soll aber nicht erst nach dem nächsten Abruf da sein.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
                    datefmt="%H:%M:%S")

from src.db.repository import OfferRepository  # noqa: E402
from src.pipeline import match_products, update_board_feed  # noqa: E402


def main() -> None:
    db_path = os.getenv("DB_PATH", "data/offers.db")
    repo = OfferRepository(db_path)
    update_board_feed(repo, match_products(repo, db_path))


if __name__ == "__main__":
    main()
