#!/usr/bin/env python3
"""
Legt eine Demo-Datenbank mit realistischen Beispieldaten an.

Nützlich, um am Dashboard-Design zu arbeiten, ohne echte Märkte abzurufen.

Aufruf:  python scripts/demo_data.py data/demo.db
Danach:  DB_PATH=data/demo.db streamlit run dashboard/app.py
"""
from __future__ import annotations

import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.db.repository import OfferRepository  # noqa: E402
from src.matching.wishlist import Wishlist  # noqa: E402
from src.models.offer import Offer, Supermarket  # noqa: E402
from src.models.sales_unit_parser import SalesUnitParser  # noqa: E402

# (Markt, Name, Marke, Normalpreis, Inhalt, Grundpreis-Einheit, Menge in Einheit)
_PRODUCTS = [
    (Supermarket.ALDI_NORD, "Deutsche Markenbutter", "MILSANI", 2.39, "250 g", "kg", 0.25),
    (Supermarket.KAUFLAND,  "Süßrahmbutter", "WEIHENSTEPHAN", 2.99, "250 g", "kg", 0.25),
    (Supermarket.EDEKA,     "Butter", "LANDFREUDE", 2.79, "250 g", "kg", 0.25),
    (Supermarket.TRINKGUT,  "Coca-Cola Original", "COCA-COLA", 1.89, "1,25 l", "L", 1.25),
    (Supermarket.KAUFLAND,  "Coca-Cola Zero Sugar", "COCA-COLA", 1.79, "1,25 l", "L", 1.25),
    (Supermarket.COMBI,     "Coca-Cola 6x1,0 l", "COCA-COLA", 8.99, "6 x 1 l", "L", 6.0),
    (Supermarket.ALDI_NORD, "Frische Vollmilch 3,5 %", "MILSANI", 1.19, "1 l", "L", 1.0),
    (Supermarket.EDEKA,     "Weidemilch 3,8 %", "WEIHENSTEPHAN", 1.69, "1 l", "L", 1.0),
    (Supermarket.KAUFLAND,  "Haltbare Milch 1,5 %", "ARLA", 1.29, "1 l", "L", 1.0),
    (Supermarket.ALDI_NORD, "Bananen", None, 1.49, "1 kg", "kg", 1.0),
    (Supermarket.KAUFLAND,  "Hähnchenbrustfilet", "KAUFLAND", 9.99, "1 kg", "kg", 1.0),
    (Supermarket.EDEKA,     "Kaffee Crema ganze Bohne", "LAVAZZA", 16.99, "1 kg", "kg", 1.0),
    (Supermarket.COMBI,     "Gouda jung in Scheiben", "GOLDMARIE", 1.99, "150 g", "kg", 0.15),
    (Supermarket.TRINKGUT,  "Pils 20 x 0,5 l", "KROMBACHER", 16.99, "20 x 0,5 l", "L", 10.0),
    (Supermarket.ALDI_NORD, "Spaghetti", "CUCINA NOBILE", 0.99, "500 g", "kg", 0.5),
    (Supermarket.KAUFLAND,  "Mozzarella", "GALBANI", 1.29, "125 g", "kg", 0.125),
    (Supermarket.EDEKA,     "Rinderhackfleisch", "GUT&GÜNSTIG", 5.49, "500 g", "kg", 0.5),
    (Supermarket.COMBI,     "Joghurt mild 3,5 %", "WEIHENSTEPHAN", 0.99, "500 g", "kg", 0.5),
]


def _slug(name: str) -> str:
    return name.lower().replace(" ", "-").replace(",", "").replace("%", "")


def build(db_path: str, seed: int = 7) -> None:
    rnd = random.Random(seed)
    su_parser = SalesUnitParser()
    path = Path(db_path)
    if path.exists():
        path.unlink()
    repo = OfferRepository(db_path)

    wishlist = Wishlist.from_yaml(Path(__file__).parent.parent / "wishlist.yaml")
    for item in wishlist.items:
        repo.upsert_wishlist_item(item)

    now = datetime.now(timezone.utc)
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)

    # 14 Wochen Preis-Historie, aktuelle Woche zuletzt
    for weeks_ago in range(13, -1, -1):
        start = monday - timedelta(weeks=weeks_ago)
        end = start + timedelta(days=5, hours=23)
        week_offers: list[Offer] = []
        for market, name, brand, normal, unit_raw, bp_unit, qty in _PRODUCTS:
            if weeks_ago and rnd.random() < 0.45:
                continue  # nicht jede Woche im Angebot
            factor = rnd.choice([0.95, 0.9, 0.85, 0.8, 0.75]) if weeks_ago else rnd.choice([0.65, 0.8, 0.9])
            price = round(normal * factor - 0.01, 2)
            week_offers.append(Offer(
                source=market,
                product_slug=f"{_slug(name)}-{start:%G%V}",
                name=name,
                brand=brand,
                sale_price=price,
                original_price=normal,
                base_price_value=round(price / qty, 2),
                base_price_unit=bp_unit,
                sales_unit_raw=unit_raw,
                sales_unit=su_parser.parse(unit_raw),
                valid_from=start,
                valid_until=end,
                category_ids=["Angebote"],
                scraped_at=start + timedelta(hours=6),
            ))
        if weeks_ago == 0:
            repo.upsert_many(week_offers)
        repo.save_price_history_batch(week_offers)

    statuses = {
        "aldi_nord": ("ok", 257, None),
        "kaufland": ("ok", 700, None),
        "trinkgut": ("ok", 86, None),
        "edeka": ("ok", 183, None),
        "combi": ("ok", 266, None),
    }
    for source, (status, count, msg) in statuses.items():
        repo.record_scrape_run(source, status, count, now - timedelta(hours=3), msg)

    print(f"Demo-Datenbank angelegt: {path} ({repo.count()} aktuelle Angebote)")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "data/demo.db")
