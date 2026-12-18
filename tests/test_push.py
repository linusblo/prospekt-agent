"""Tests für Push-Benachrichtigungen (ohne echtes Home Assistant)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.analysis.price_rating import PriceRating
from src.db.repository import OfferRepository
from src.matching.matcher import MatchedProduct
from src.matching.wishlist import WishlistItem
from src.notifications import push_checker
from src.notifications.push_checker import (
    ALERT_TYPE_THRESHOLD,
    ALERT_TYPE_TOP,
    find_push_candidates,
    format_single,
    send_push_notifications,
)
from src.notifications.push_sender import HomeAssistantPush

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def repo(tmp_path) -> OfferRepository:
    return OfferRepository(str(tmp_path / "test.db"))


def _offer(slug="butter-1", price=1.49, orig=2.39, source="aldi_nord", valid_from=None):
    vf = valid_from or (NOW - timedelta(days=1))
    return {
        "source": source,
        "product_slug": slug,
        "name": "Deutsche Markenbutter",
        "brand": "MILSANI",
        "sale_price": price,
        "original_price": orig,
        "discount_percent": round((1 - price / orig) * 100, 1) if orig else None,
        "base_price_value": round(price / 0.25, 2),
        "base_price_unit": "kg",
        "valid_from": vf.isoformat(),
        "valid_until": (NOW + timedelta(days=4)).isoformat(),
    }


def _rating(level: str) -> PriceRating:
    return PriceRating(level=level, label="x", explanation="günstiger als üblich", historic_count=12)


def _mp(offer, level="green", item: WishlistItem | None = None) -> MatchedProduct:
    item = item or WishlistItem(name="Butter")
    mp = MatchedProduct(
        primary_offer=offer,
        primary_market_count=1,
        alternative_offers=[],
        variant_names=[offer["name"]],
        wishlist_item=item,
    )
    mp.price_rating = _rating(level) if level else None
    return mp


class _FakePusher:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.sent: list[tuple[str, str]] = []

    @property
    def services(self):
        return ["mobile_app_test"]

    def send(self, title, message, *, url=None, tag=None):
        self.sent.append((title, message))
        return 1 if self.ok else 0


@pytest.fixture(autouse=True)
def _fixed_now(monkeypatch):
    real = push_checker.find_push_candidates

    def wrapped(mps, repository, now=None):
        return real(mps, repository, now=now or NOW)

    monkeypatch.setattr(push_checker, "find_push_candidates", wrapped)


class TestCandidates:
    def test_green_rating_triggers_push(self, repo):
        c = find_push_candidates([_mp(_offer(), "green")], repo, now=NOW)
        assert len(c) == 1 and c[0].reason == ALERT_TYPE_TOP

    @pytest.mark.parametrize("level", ["yellow", "red", "no_data", None])
    def test_other_ratings_do_not_trigger(self, repo, level):
        assert find_push_candidates([_mp(_offer(), level)], repo, now=NOW) == []

    def test_threshold_triggers_when_enabled(self, repo):
        item = WishlistItem(name="Butter", alert_enabled=True, alert_max_total_price=1.99)
        c = find_push_candidates([_mp(_offer(), "yellow", item)], repo, now=NOW)
        assert len(c) == 1 and c[0].reason == ALERT_TYPE_THRESHOLD

    def test_threshold_ignored_when_alert_disabled(self, repo):
        item = WishlistItem(name="Butter", alert_enabled=False, alert_max_total_price=1.99)
        assert find_push_candidates([_mp(_offer(), "yellow", item)], repo, now=NOW) == []

    def test_upcoming_offer_not_pushed_yet(self, repo):
        offer = _offer(valid_from=NOW + timedelta(days=3))
        assert find_push_candidates([_mp(offer)], repo, now=NOW) == []

    def test_inactive_item_not_pushed(self, repo):
        item = WishlistItem(name="Butter", active=False)
        assert find_push_candidates([_mp(_offer(), "green", item)], repo, now=NOW) == []


class TestSending:
    def test_single_push_and_no_duplicate(self, repo):
        pusher = _FakePusher()
        mps = [_mp(_offer())]
        assert send_push_notifications(mps, repo, pusher) == 1
        assert send_push_notifications(mps, repo, pusher) == 0
        assert len(pusher.sent) == 1
        title, message = pusher.sent[0]
        assert "Butter" in title and "1,49 €" in title and "Aldi Nord" in title
        assert "statt 2,39 €" in message

    def test_failed_delivery_is_retried_next_time(self, repo):
        mps = [_mp(_offer())]
        assert send_push_notifications(mps, repo, _FakePusher(ok=False)) == 0
        assert send_push_notifications(mps, repo, _FakePusher(ok=True)) == 1

    def test_many_candidates_become_one_summary(self, repo):
        pusher = _FakePusher()
        mps = [_mp(_offer(slug=f"s{i}", price=1.0 + i / 10)) for i in range(5)]
        assert send_push_notifications(mps, repo, pusher) == 5
        assert len(pusher.sent) == 1
        assert "5 Top-Angebote" in pusher.sent[0][0]

    def test_new_week_same_product_pushes_again(self, repo):
        pusher = _FakePusher()
        send_push_notifications([_mp(_offer())], repo, pusher)
        next_week = _offer(valid_from=NOW - timedelta(hours=2))
        assert send_push_notifications([_mp(next_week)], repo, pusher) == 1


class TestFormatting:
    def test_single_text(self):
        c = push_checker.PushCandidate("Butter", _offer(), ALERT_TYPE_TOP, "")
        title, message = format_single(c)
        assert title.startswith("🟢 Butter: 1,49 €")
        assert "6,00 €/kg" in message or "5,96 €/kg" in message


class TestHomeAssistantPush:
    class _Resp:
        def __init__(self, code):
            self.status_code = code
            self.text = ""

    class _Session:
        def __init__(self, code=200):
            self.code = code
            self.calls = []

        def post(self, url, json=None, headers=None, timeout=None):
            self.calls.append((url, json, headers))
            return TestHomeAssistantPush._Resp(self.code)

    def test_posts_to_each_notify_service(self):
        sess = self._Session()
        p = HomeAssistantPush("http://supervisor/core", "tok",
                              ["notify.mobile_app_a", "mobile_app_b"], session=sess)
        assert p.send("T", "M", url="http://x") == 2
        urls = [c[0] for c in sess.calls]
        assert urls == [
            "http://supervisor/core/api/services/notify/mobile_app_a",
            "http://supervisor/core/api/services/notify/mobile_app_b",
        ]
        assert sess.calls[0][2]["Authorization"] == "Bearer tok"
        assert sess.calls[0][1]["data"]["url"] == "http://x"

    def test_http_error_counts_as_not_delivered(self):
        p = HomeAssistantPush("http://h", "t", ["a"], session=self._Session(401))
        assert p.send("T", "M") == 0


def test_supervisor_token_from_s6_env_dir(tmp_path, monkeypatch):
    """Token wird aus der s6-Container-Umgebung gelesen, wenn die Env-Var fehlt."""
    import src.config.settings as settings_mod

    (tmp_path / "SUPERVISOR_TOKEN").write_text("abc123\n", encoding="utf-8")
    monkeypatch.setattr(settings_mod, "_S6_ENV_DIR", str(tmp_path))
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.delenv("HA_URL", raising=False)
    monkeypatch.delenv("HA_TOKEN", raising=False)
    monkeypatch.setenv("PUSH_NOTIFY_SERVICES", "mobile_app_test")

    s = settings_mod.Settings()
    assert s.HA_TOKEN == "abc123"
    assert s.HA_URL == "http://supervisor/core"
    assert s.push_configured is True
