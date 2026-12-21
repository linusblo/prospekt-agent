"""Tests für Version 1.5.0: Wocheneinkauf, HA-Einkaufsliste, Widget-Feed, Ruhezeiten, Zeitplan."""
from __future__ import annotations

import importlib.util
import json
from datetime import date, datetime, time, timezone
from pathlib import Path

import pytest

from src.analysis.price_rating import PriceRating
from src.db.repository import OfferRepository
from src.export.widget_feed import build_feed, publish_feed
from src.matching.matcher import MatchedProduct
from src.matching.wishlist import WishlistItem
from src.pipeline import purge_inactive_sources, quiet_now, run_lock
from src.shopping.ha_todo import HomeAssistantTodo
from src.shopping.staples import (
    HA_MARKER,
    StapleItem,
    build_weekly_list,
    choice_line,
    next_week_window,
    weekly_push_text,
)
from src.utils.dates import end_of_day_utc, in_quiet_hours, local_tz, start_of_day_utc

MON = date(2026, 12, 21)
SAT = date(2026, 12, 26)


def _offer(slug, name, brand, price, source="kaufland", vf=MON, vu=SAT, bp=None, unit="", desc=""):
    return {
        "source": source, "product_slug": slug, "name": name, "brand": brand,
        "sale_price": price, "original_price": None, "base_price_value": bp,
        "sales_unit_raw": unit, "short_description": desc,
        "valid_from": start_of_day_utc(vf).isoformat(), "valid_until": end_of_day_utc(vu).isoformat(),
    }


def _mp(item, offer, alts=(), green=False):
    rating = PriceRating("green", "Sehr gut", "", 10) if green else None
    return MatchedProduct(wishlist_item=WishlistItem(name=item), primary_offer=offer,
                          alternative_offers=list(alts), price_rating=rating)


# ---------------------------------------------------------------------------
# Auswahl des Wocheneinkaufs
# ---------------------------------------------------------------------------

class TestWeeklyList:
    def test_cheapest_by_base_price_within_brands(self):
        weih = _offer("b1", "Butter", "WEIHENSTEPHAN", 0.85, bp=3.40, unit="250 g")
        meggle = _offer("b2", "Feine Butter", "MEGGLE", 0.99, source="aldi_nord", bp=3.96)
        landliebe = _offer("b3", "Butter", "LANDLIEBE", 0.79, bp=3.16)   # Marke nicht erlaubt
        results = {"Butter": [_mp("Butter", landliebe), _mp("Butter", weih, green=True), _mp("Butter", meggle)]}
        staple = StapleItem(name="Butter", wishlist_item="Butter", brands=["WEIHENSTEPHAN", "MEGGLE"])
        [c] = build_weekly_list([staple], results, (MON, SAT))
        assert c.offer["product_slug"] == "b1"
        assert c.is_top_price

    def test_require_and_exclude_words(self):
        glas = _offer("w1", "Salvus Mineralwasser", "SALVUS", 6.99, source="trinkgut",
                      unit="12 x 0,7 l Glas Kasten")
        pet = _offer("w2", "Salvus Mineralwasser", "SALVUS", 4.99, source="trinkgut",
                     unit="12 x 1,0 l PET Kasten")
        kaffee = _offer("m1", "Ergiebige Kaffee-Milch", "BÄRENMARKE", 1.00)
        milch = _offer("m2", "Haltbare Milch", "WEIHENSTEPHAN", 0.99)
        results = {"Salvus": [_mp("Salvus", pet), _mp("Salvus", glas)],
                   "Milch": [_mp("Milch", kaffee), _mp("Milch", milch)]}
        staples = [
            StapleItem(name="Salvus (Glas)", wishlist_item="Salvus", require_any=["glas"]),
            StapleItem(name="Milch", wishlist_item="Milch", brands=["BÄRENMARKE", "WEIHENSTEPHAN"],
                       exclude=["kaffee"]),
        ]
        water, milk = build_weekly_list(staples, results, (MON, SAT))
        assert water.offer["product_slug"] == "w1"
        assert milk.offer["product_slug"] == "m2"

    def test_no_offer_and_outside_window(self):
        later = _offer("c1", "Coca-Cola Zero", "COCA-COLA", 0.79, vf=date(2027, 1, 4), vu=date(2027, 1, 9))
        [c] = build_weekly_list([StapleItem(name="Cola Zero", wishlist_item="Coca-Cola Zero")],
                                {"Coca-Cola Zero": [_mp("Coca-Cola Zero", later)]}, (MON, SAT))
        assert c.offer is None
        assert choice_line(c, MON) == "Cola Zero: diese Woche kein Angebot"

    def test_alternative_offers_count_too(self):
        aldi = _offer("n1", "Fusilli No. 98", "BARILLA", 1.39, source="aldi_nord", bp=1.39)
        kl = _offer("n2", "Classic Pasta", "BARILLA", 0.79, bp=1.58)
        pesto = _offer("n3", "Pesto", "BARILLA", 1.99)
        results = {"Nudeln": [_mp("Nudeln", kl, alts=[aldi]), _mp("Nudeln", pesto)]}
        [c] = build_weekly_list([StapleItem(name="Barilla Nudeln", wishlist_item="Nudeln",
                                            brands=["BARILLA"], exclude=["pesto"])], results, (MON, SAT))
        assert c.offer["product_slug"] == "n1"      # 1,39 €/kg schlägt 1,58 €/kg

    def test_next_week_window_from_sunday(self):
        assert next_week_window(date(2026, 12, 20)) == (MON, SAT)
        assert next_week_window(date(2026, 12, 21)) == (date(2026, 12, 28), date(2027, 1, 2))

    def test_push_text(self):
        weih = _offer("b1", "Butter", "WEIHENSTEPHAN", 0.85)
        [c] = build_weekly_list([StapleItem(name="Butter", wishlist_item="Butter")],
                                {"Butter": [_mp("Butter", weih, green=True)]}, (MON, SAT))
        title, msg = weekly_push_text([c], ["Spezi 0,99 € (Kaufland)"], (MON, SAT), date(2026, 12, 20))
        assert title == "🛒 Wocheneinkauf ab Mo. 21.12."
        assert "Butter: 0,85 € bei Kaufland (WEIHENSTEPHAN) 🟢" in msg
        assert "Außerdem Top-Preise: Spezi" in msg


# ---------------------------------------------------------------------------
# Stammartikel in der Datenbank
# ---------------------------------------------------------------------------

def test_staples_seeded_once_and_editable(tmp_path):
    db = str(tmp_path / "t.db")
    repo = OfferRepository(db)
    names = [s.name for s in repo.get_staples()]
    assert names == ["Cola Zero", "Barilla Nudeln", "Salvus Mineralwasser (Glas)", "Milch", "Butter"]
    repo.save_staples([])
    assert OfferRepository(db).get_staples() == []        # gelöscht bleibt gelöscht


# ---------------------------------------------------------------------------
# HA-Einkaufsliste
# ---------------------------------------------------------------------------

class _Resp:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data
        self.content = b"x" if data is not None else b""
        self.text = json.dumps(data)

    def json(self):
        return self._data


class _FakeSession:
    def __init__(self, items):
        self.items, self.calls = items, []

    def post(self, url, json=None, **kw):
        self.calls.append((url.rsplit("/", 1)[-1], json))
        if "get_items" in url:
            return _Resp(data={"service_response": {"todo.shopping_list": {"items": self.items}}})
        return _Resp(data=[])


def test_ha_list_replaces_only_agent_items():
    session = _FakeSession([
        {"summary": "Brot", "uid": "u1"},
        {"summary": HA_MARKER + "Butter: 0,99 € bei Aldi Nord", "uid": "u2"},
    ])
    todo = HomeAssistantTodo("http://supervisor/core", "tok", "todo.shopping_list", session=session)
    removed, added = todo.replace_agent_items([HA_MARKER + "Butter: 0,85 € bei Kaufland"])
    assert (removed, added) == (1, 1)
    remove_call = [c for c in session.calls if c[0] == "remove_item"][0]
    assert remove_call[1]["item"] == ["u2"]               # „Brot“ bleibt
    add_call = [c for c in session.calls if c[0] == "add_item"][0]
    assert add_call[1]["item"].startswith(HA_MARKER)


# ---------------------------------------------------------------------------
# Widget-Feed
# ---------------------------------------------------------------------------

class TestWidgetFeed:
    def test_feed_shape(self):
        weih = _offer("b1", "Butter", "WEIHENSTEPHAN", 0.85)
        weih["original_price"], weih["original_price_label"] = 2.99, None
        spezi = _offer("s1", "Spezi", "PAULANER", 0.99)
        results = {"Butter": [_mp("Butter", weih, green=True)], "Paulaner Spezi": [_mp("Paulaner Spezi", spezi)]}
        choices = build_weekly_list([StapleItem(name="Butter", wishlist_item="Butter")], results, (MON, SAT))
        feed = build_feed(results, choices, (MON, SAT),
                          now=datetime(2026, 12, 20, 18, 0, tzinfo=local_tz()))
        assert feed["deals"][0]["item"] == "Butter" and feed["deals"][0]["pct"] == 72
        assert feed["deals"][0]["top"] is True
        assert feed["staples"][0] == {"name": "Butter", "price": 0.85, "brand": "WEIHENSTEPHAN",
                                      "market": "Kaufland", "hint": "ab Mo.", "top": True,
                                      "url": "https://filiale.kaufland.de/angebote/uebersicht.html"}
        assert "token" not in json.dumps(feed).lower()

    def test_publish_needs_id_and_token(self):
        class Cfg:
            WIDGET_GIST_ID, WIDGET_GITHUB_TOKEN = "", ""
        assert publish_feed({"deals": [], "staples": []}, Cfg()) is False

    def test_publish_patches_gist(self):
        class Cfg:
            WIDGET_GIST_ID, WIDGET_GITHUB_TOKEN = "abc123", "secret"

        class S:
            def patch(self, url, json=None, headers=None, timeout=None):
                self.url, self.body, self.headers = url, json, headers
                return _Resp(200, {})
        s = S()
        assert publish_feed({"deals": [], "staples": []}, Cfg(), session=s)
        assert s.url == "https://api.github.com/gists/abc123"
        assert "prospekt-deals.json" in s.body["files"]


# ---------------------------------------------------------------------------
# Ruhezeiten, Sperre, abgeschaltete Märkte, Zeitplan
# ---------------------------------------------------------------------------

class TestQuietHours:
    @pytest.mark.parametrize("hhmm,quiet", [("21:59", False), ("22:00", True), ("03:00", True),
                                            ("06:59", True), ("07:00", False), ("12:00", False)])
    def test_over_midnight(self, hhmm, quiet):
        h, m = map(int, hhmm.split(":"))
        now = datetime(2026, 12, 20, h, m, tzinfo=local_tz())
        assert in_quiet_hours(now, time(22, 0), time(7, 0)) is quiet

    def test_disabled(self):
        class Cfg:
            PUSH_QUIET_START, PUSH_QUIET_END = "", ""
        assert not quiet_now(Cfg(), datetime(2026, 12, 20, 3, 0, tzinfo=local_tz()))


def test_run_lock_blocks_second_run(tmp_path):
    db = str(tmp_path / "x.db")
    with run_lock(db) as first:
        with run_lock(db) as second:
            assert first is True and second is False
    with run_lock(db) as again:
        assert again is True


def test_purge_inactive_sources(tmp_path):
    from src.models.offer import Offer
    repo = OfferRepository(str(tmp_path / "t.db"))
    now = datetime.now(timezone.utc)
    repo.upsert_many([
        Offer(source="combi", product_slug="c1", name="Skyr", sale_price=1.99, scraped_at=now),
        Offer(source="kaufland", product_slug="k1", name="Butter", sale_price=0.85, scraped_at=now),
    ])
    removed = purge_inactive_sources(repo, {"aldi_nord", "kaufland", "trinkgut"})
    assert removed == {"combi": 1}
    assert {o["source"] for o in repo.get_all_offers()} == {"kaufland"}


def _load_scheduler():
    path = Path(__file__).resolve().parents[1] / "homeassistant-addon" / "prospekt-agent" / "scheduler.py"
    spec = importlib.util.spec_from_file_location("scheduler_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_scheduler_jobs(monkeypatch):
    monkeypatch.setenv("SCRAPE_TIME", "06:00")
    monkeypatch.setenv("PUSH_QUIET_START", "22:00")
    monkeypatch.setenv("PUSH_QUIET_END", "07:00")
    monkeypatch.setenv("WEEKLY_SUMMARY", "sun 18:00")
    jobs = {j["label"]: j for j in _load_scheduler().build_jobs()}
    assert jobs["Abruf"]["at"] == "06:00"
    assert jobs["Pushs nachholen"]["at"] == "07:30"
    assert (jobs["Wochen-Zusammenfassung"]["day"], jobs["Wochen-Zusammenfassung"]["at"]) == (6, "18:00")


def test_scheduler_weekly_off(monkeypatch):
    monkeypatch.setenv("WEEKLY_SUMMARY", "")
    monkeypatch.setenv("PUSH_QUIET_START", "")
    labels = {j["label"] for j in _load_scheduler().build_jobs()}
    assert labels == {"Abruf"}


def test_active_sources_only_counts_configured_markets():
    from types import SimpleNamespace
    from src.pipeline import active_sources

    off = SimpleNamespace(EDEKA_MARKET_ID="", COMBI_STORE_ID="")
    assert active_sources(off) == {"aldi_nord", "kaufland", "trinkgut"}
    on = SimpleNamespace(EDEKA_MARKET_ID="123", COMBI_STORE_ID="456")
    assert active_sources(on) == {"aldi_nord", "kaufland", "trinkgut", "edeka", "combi"}
