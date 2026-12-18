"""Tests für ausfallsicheres Speichern und den Markt-Status (scrape_runs)."""
from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.db.repository import (
    OfferRepository,
    SCRAPE_STATUS_BLOCKED,
    SCRAPE_STATUS_EMPTY,
    SCRAPE_STATUS_ERROR,
    SCRAPE_STATUS_OK,
    SCRAPE_STATUS_ROBOTS,
    SCRAPE_STATUS_SUSPICIOUS,
)
from src.http_client import FetchBlocked, FetchError, RobotsDisallowed
from src.models.offer import Offer, Supermarket

_RUN_AGENT_PATH = Path(__file__).parent.parent / "scripts" / "run_agent.py"


@pytest.fixture(scope="module")
def run_agent():
    spec = importlib.util.spec_from_file_location("run_agent_under_test", _RUN_AGENT_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_agent_under_test"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path) -> OfferRepository:
    return OfferRepository(str(tmp_path / "test.db"))


def _offer(slug: str, source: Supermarket = Supermarket.TRINKGUT, price: float = 1.99) -> Offer:
    return Offer(
        source=source,
        product_slug=slug,
        name=f"Artikel {slug}",
        sale_price=price,
        category_ids=["Angebote"],
        scraped_at=datetime.now(timezone.utc),
    )


class _FakeAdapter:
    def __init__(self, source: str, result=None, exc: Exception | None = None) -> None:
        self._source = source
        self._result = result or []
        self._exc = exc

    @property
    def source_name(self) -> str:
        return self._source

    def fetch_offers(self):
        if self._exc:
            raise self._exc
        return self._result


def _slugs(repo: OfferRepository, source: str) -> set[str]:
    return {o["product_slug"] for o in repo.get_all_offers(source)}


# ---------------------------------------------------------------------------
# Repository
# ---------------------------------------------------------------------------

class TestReplaceOffersForSource:
    def test_replaces_only_that_source(self, repo):
        repo.upsert_many([_offer("alt-1"), _offer("alt-2")])
        repo.upsert_many([_offer("aldi-1", source=Supermarket.ALDI_NORD)])

        saved = repo.replace_offers_for_source("trinkgut", [_offer("neu-1")])

        assert saved == 1
        assert _slugs(repo, "trinkgut") == {"neu-1"}
        assert _slugs(repo, "aldi_nord") == {"aldi-1"}

    def test_empty_list_keeps_old_state(self, repo):
        repo.upsert_many([_offer("alt-1")])
        with pytest.raises(ValueError):
            repo.replace_offers_for_source("trinkgut", [])
        assert _slugs(repo, "trinkgut") == {"alt-1"}

    def test_only_zero_prices_keeps_old_state(self, repo):
        repo.upsert_many([_offer("alt-1")])
        with pytest.raises(ValueError):
            repo.replace_offers_for_source("trinkgut", [_offer("null", price=0.0)])
        assert _slugs(repo, "trinkgut") == {"alt-1"}

    def test_price_history_untouched(self, repo):
        repo.save_price_history_batch([_offer("alt-1")])
        repo.replace_offers_for_source("trinkgut", [_offer("neu-1")])
        assert repo.count_price_history("trinkgut") == 1


class TestScrapeRuns:
    def test_latest_run_per_source(self, repo):
        t = datetime.now(timezone.utc)
        repo.record_scrape_run("trinkgut", SCRAPE_STATUS_OK, 40, t)
        repo.record_scrape_run("trinkgut", SCRAPE_STATUS_BLOCKED, 0, t, "HTTP 403")
        repo.record_scrape_run("aldi_nord", SCRAPE_STATUS_OK, 200, t)

        runs = {r["source"]: r for r in repo.get_latest_scrape_runs()}

        assert runs["trinkgut"]["status"] == SCRAPE_STATUS_BLOCKED
        assert runs["trinkgut"]["message"] == "HTTP 403"
        assert runs["trinkgut"]["last_ok_at"] is not None
        assert runs["aldi_nord"]["offer_count"] == 200

    def test_typical_count_needs_two_runs(self, repo):
        t = datetime.now(timezone.utc)
        assert repo.get_typical_offer_count("trinkgut") is None
        repo.record_scrape_run("trinkgut", SCRAPE_STATUS_OK, 40, t)
        assert repo.get_typical_offer_count("trinkgut") is None
        repo.record_scrape_run("trinkgut", SCRAPE_STATUS_OK, 50, t)
        assert repo.get_typical_offer_count("trinkgut") in (40, 50)

    def test_typical_count_ignores_failed_runs(self, repo):
        t = datetime.now(timezone.utc)
        for n in (100, 100, 100):
            repo.record_scrape_run("trinkgut", SCRAPE_STATUS_OK, n, t)
        repo.record_scrape_run("trinkgut", SCRAPE_STATUS_ERROR, 0, t)
        repo.record_scrape_run("trinkgut", SCRAPE_STATUS_EMPTY, 0, t)
        assert repo.get_typical_offer_count("trinkgut") == 100


# ---------------------------------------------------------------------------
# run_agent._run_adapter
# ---------------------------------------------------------------------------

class TestRunAdapter:
    SOURCES_WITHOUT_DATES = {"trinkgut"}

    def _run(self, run_agent, repo, adapter):
        return run_agent._run_adapter(adapter, repo, self.SOURCES_WITHOUT_DATES)

    def _latest_status(self, repo, source):
        return {r["source"]: r for r in repo.get_latest_scrape_runs()}[source]["status"]

    def test_success_replaces_trinkgut_offers(self, run_agent, repo):
        repo.upsert_many([_offer("alt-1"), _offer("alt-2")])
        adapter = _FakeAdapter("trinkgut", [_offer("neu-1"), _offer("neu-2")])

        saved = self._run(run_agent, repo, adapter)

        assert saved == 2
        assert _slugs(repo, "trinkgut") == {"neu-1", "neu-2"}
        assert self._latest_status(repo, "trinkgut") == SCRAPE_STATUS_OK

    @pytest.mark.parametrize("exc, status", [
        (FetchBlocked("https://x", 403), SCRAPE_STATUS_BLOCKED),
        (RobotsDisallowed("https://x"), SCRAPE_STATUS_ROBOTS),
        (FetchError("offline"), SCRAPE_STATUS_ERROR),
        (RuntimeError("Parser kaputt"), SCRAPE_STATUS_ERROR),
    ])
    def test_failure_keeps_old_offers(self, run_agent, repo, exc, status):
        repo.upsert_many([_offer("alt-1"), _offer("alt-2")])
        adapter = _FakeAdapter("trinkgut", exc=exc)

        saved = self._run(run_agent, repo, adapter)

        assert saved == 0
        assert _slugs(repo, "trinkgut") == {"alt-1", "alt-2"}
        assert self._latest_status(repo, "trinkgut") == status

    def test_empty_result_keeps_old_offers(self, run_agent, repo):
        repo.upsert_many([_offer("alt-1")])
        saved = self._run(run_agent, repo, _FakeAdapter("trinkgut", []))
        assert saved == 0
        assert _slugs(repo, "trinkgut") == {"alt-1"}
        assert self._latest_status(repo, "trinkgut") == SCRAPE_STATUS_EMPTY

    def test_suspiciously_few_offers_do_not_delete(self, run_agent, repo):
        t = datetime.now(timezone.utc)
        for _ in range(3):
            repo.record_scrape_run("trinkgut", SCRAPE_STATUS_OK, 100, t)
        old = [_offer(f"alt-{i}") for i in range(100)]
        repo.upsert_many(old)

        saved = self._run(run_agent, repo, _FakeAdapter("trinkgut", [_offer("neu-1")]))

        assert saved == 1
        assert len(_slugs(repo, "trinkgut")) == 101   # nichts gelöscht, nur ergänzt
        assert self._latest_status(repo, "trinkgut") == SCRAPE_STATUS_SUSPICIOUS

    def test_dated_sources_are_upserted_not_replaced(self, run_agent, repo):
        repo.upsert_many([_offer("aldi-alt", source=Supermarket.ALDI_NORD)])
        adapter = _FakeAdapter("aldi_nord", [_offer("aldi-neu", source=Supermarket.ALDI_NORD)])

        self._run(run_agent, repo, adapter)

        assert _slugs(repo, "aldi_nord") == {"aldi-alt", "aldi-neu"}


class TestRobotsPurge:
    """Dauerhaft per robots.txt gesperrte Märkte zeigen keine Altdaten mehr."""

    def test_second_robots_block_removes_stale_offers(self, run_agent, repo):
        repo.upsert_many([_offer("alt-1"), _offer("alt-2")])
        adapter = _FakeAdapter("trinkgut", exc=RobotsDisallowed("https://x"))

        run_agent._run_adapter(adapter, repo, {"trinkgut"})
        assert _slugs(repo, "trinkgut") == {"alt-1", "alt-2"}   # erstes Mal: behalten

        run_agent._run_adapter(adapter, repo, {"trinkgut"})
        assert _slugs(repo, "trinkgut") == set()                 # zweites Mal: weg
