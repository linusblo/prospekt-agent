"""Tests für die Angebots-Liste des Wandtablets."""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

from src.export.board_feed import build_board_feed, write_board_feed
from src.pipeline import update_board_feed
from src.utils.dates import local_tz

NOW = datetime(2026, 12, 22, 20, 0, tzinfo=local_tz())


def _offer(**kw) -> dict:
    base = {
        "source": "kaufland", "product_slug": "butter", "name": "Süßrahmbutter", "brand": "WEIHENSTEPHAN",
        "sale_price": 0.85, "original_price": 1.70, "sales_unit_raw": "250 g",
        "base_price_value": 3.4, "base_price_unit": "kg",
        "valid_from": "2026-12-27T23:00:00+00:00", "valid_until": "2027-01-02T22:59:59+00:00",
    }
    return {**base, **kw}


def _match(primary: dict, level: str | None = None, alternatives=()) -> SimpleNamespace:
    rating = SimpleNamespace(level=level) if level else None
    return SimpleNamespace(primary_offer=primary, alternative_offers=list(alternatives), price_rating=rating)


def test_entry_uses_german_days_and_marks_wishlist():
    o = _offer()
    feed = build_board_feed([o], {"Butter": [_match(o, "green")]}, NOW)
    assert feed["angebote"] == [{
        "m": "kaufland", "n": "Süßrahmbutter", "k": "WEIHENSTEPHAN", "p": 0.85, "s": 50,
        "e": "250 g", "g": "3,40 €/kg", "v": "2026-12-28", "b": "2027-01-02", "w": 1, "t": 1,
    }]
    assert feed["maerkte"] == {"kaufland": "Kaufland"}


def test_uvp_is_not_a_saving_and_empty_fields_are_left_out():
    o = _offer(original_price_label="UVP", brand=None, base_price_value=None, sales_unit_raw=None)
    e = build_board_feed([o], {}, NOW)["angebote"][0]
    assert not {"s", "k", "g", "e", "w", "t", "c"} & set(e)


def test_sorted_by_saving_then_name_and_expired_removed():
    offers = [
        _offer(product_slug="a", name="Zucker", original_price=None),
        _offer(product_slug="b", name="Apfel", original_price=None),
        _offer(product_slug="c", name="Käse", original_price=1.0),
        _offer(product_slug="d", name="Alt", valid_until="2026-12-21T22:59:59+00:00"),
    ]
    names = [e["n"] for e in build_board_feed(offers, {}, NOW)["angebote"]]
    assert names == ["Käse", "Apfel", "Zucker"]


def test_offer_on_its_last_day_is_still_shown():
    o = _offer(valid_from=None, valid_until="2026-12-22T22:59:59+00:00")
    assert build_board_feed([o], {}, NOW)["angebote"][0]["b"] == "2026-12-22"


def test_duplicates_merged_without_losing_the_mark():
    a, b = _offer(product_slug="a"), _offer(product_slug="b")
    result = build_board_feed([a, b], {"Butter": [_match(b)]}, NOW)["angebote"]
    assert len(result) == 1 and result[0]["w"] == 1


def test_alternatives_count_as_wanted_but_not_as_top():
    a = _offer()
    b = _offer(source="aldi_nord", product_slug="x", name="Markenbutter")
    result = build_board_feed([a, b], {"Butter": [_match(a, "green", [b])]}, NOW)["angebote"]
    marks = {e["m"]: (e.get("w"), e.get("t")) for e in result}
    assert marks == {"kaufland": (1, 1), "aldi_nord": (1, None)}


def test_write_is_complete_and_leaves_no_temp_file(tmp_path):
    target = tmp_path / "static" / "angebote.json"
    write_board_feed(build_board_feed([_offer()], {}, NOW), target)
    assert json.loads(target.read_text(encoding="utf-8"))["angebote"][0]["n"] == "Süßrahmbutter"
    assert [p.name for p in target.parent.iterdir()] == ["angebote.json"]


def test_failure_never_breaks_the_run():
    class Broken:
        def get_active_offers(self):
            raise RuntimeError("kaputt")

    assert update_board_feed(Broken(), {}) is False
