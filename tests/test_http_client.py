"""Tests für die gemeinsame HTTP-Schicht (ohne echtes Netzwerk)."""
from __future__ import annotations

import pytest
import requests

from src.http_client import (
    USER_AGENT,
    FetchBlocked,
    FetchError,
    PoliteSession,
    RobotsDisallowed,
)


class _FakeResponse:
    def __init__(self, status_code: int = 200, text: str = "") -> None:
        self.status_code = status_code
        self.text = text

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class _FakeSession:
    """Liefert vorbereitete Antworten pro URL; Listen werden der Reihe nach abgearbeitet."""

    def __init__(self, routes: dict) -> None:
        self.routes = routes
        self.headers: dict = {}
        self.calls: list[str] = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        answer = self.routes.get(url)
        if isinstance(answer, list):
            answer = answer.pop(0)
        if answer is None:
            return _FakeResponse(404)
        if isinstance(answer, Exception):
            raise answer
        return answer


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def _make(routes: dict, **kwargs) -> tuple[PoliteSession, _FakeSession, _FakeClock]:
    fake = _FakeSession(routes)
    clk = _FakeClock()
    sess = PoliteSession(session=fake, sleep=clk.sleep, clock=clk.clock, **kwargs)
    return sess, fake, clk


ROBOTS_URL = "https://shop.example/robots.txt"
PAGE_URL = "https://shop.example/angebote"


def test_sets_honest_user_agent():
    sess, fake, _ = _make({})
    assert fake.headers["User-Agent"] == USER_AGENT
    assert "ProspektAgent" in USER_AGENT
    assert "Chrome" not in USER_AGENT


def test_returns_response_when_allowed():
    sess, fake, _ = _make({
        ROBOTS_URL: _FakeResponse(200, "User-agent: *\nAllow: /\n"),
        PAGE_URL: _FakeResponse(200, "<html>ok</html>"),
    })
    resp = sess.get(PAGE_URL)
    assert resp.text == "<html>ok</html>"
    assert fake.calls == [ROBOTS_URL, PAGE_URL]


def test_robots_disallow_raises_without_fetching_page():
    sess, fake, _ = _make({
        ROBOTS_URL: _FakeResponse(200, "User-agent: *\nDisallow: /angebote\n"),
    })
    with pytest.raises(RobotsDisallowed):
        sess.get(PAGE_URL)
    assert PAGE_URL not in fake.calls


def test_missing_robots_allows_everything():
    sess, _, _ = _make({PAGE_URL: _FakeResponse(200, "x")})
    assert sess.get(PAGE_URL).text == "x"


def test_robots_403_disallows_everything():
    sess, _, _ = _make({ROBOTS_URL: _FakeResponse(403)})
    with pytest.raises(RobotsDisallowed):
        sess.get(PAGE_URL)


def test_robots_is_cached_per_host():
    sess, fake, _ = _make({
        ROBOTS_URL: _FakeResponse(200, "User-agent: *\nAllow: /\n"),
        PAGE_URL: [_FakeResponse(200, "a"), _FakeResponse(200, "b")],
    })
    sess.get(PAGE_URL)
    sess.get(PAGE_URL)
    assert fake.calls.count(ROBOTS_URL) == 1


@pytest.mark.parametrize("status", [403, 429])
def test_blocked_status_raises_immediately_without_retry(status):
    sess, fake, _ = _make({PAGE_URL: [_FakeResponse(status), _FakeResponse(200, "x")]})
    with pytest.raises(FetchBlocked) as exc_info:
        sess.get(PAGE_URL)
    assert exc_info.value.status_code == status
    assert fake.calls.count(PAGE_URL) == 1


def test_server_error_is_retried_with_backoff():
    sess, fake, clk = _make(
        {PAGE_URL: [_FakeResponse(503), _FakeResponse(200, "ok")]},
        backoff=(5.0, 15.0),
    )
    assert sess.get(PAGE_URL).text == "ok"
    assert fake.calls.count(PAGE_URL) == 2
    assert 5.0 in clk.slept


def test_network_error_retried_then_gives_up():
    err = requests.ConnectionError("kaputt")
    sess, fake, _ = _make({PAGE_URL: [err, err, err]}, backoff=(1.0, 1.0))
    with pytest.raises(FetchError):
        sess.get(PAGE_URL)
    assert fake.calls.count(PAGE_URL) == 3


def test_client_error_is_not_retried():
    sess, fake, _ = _make({PAGE_URL: [_FakeResponse(404), _FakeResponse(200, "x")]})
    with pytest.raises(requests.HTTPError):
        sess.get(PAGE_URL)
    assert fake.calls.count(PAGE_URL) == 1


def test_waits_between_requests_to_same_host():
    sess, _, clk = _make(
        {PAGE_URL: [_FakeResponse(200, "a"), _FakeResponse(200, "b")]},
        min_delay=2.0,
    )
    sess.get(PAGE_URL)
    sess.get(PAGE_URL)
    assert any(abs(s - 2.0) < 1e-9 for s in clk.slept)


def test_unreachable_robots_raises_fetch_error():
    sess, fake, _ = _make({ROBOTS_URL: requests.ConnectionError("weg")})
    with pytest.raises(FetchError):
        sess.get(PAGE_URL)
    assert PAGE_URL not in fake.calls


def test_cookies_are_passed_through():
    class _CookieSession(_FakeSession):
        def get(self, url, **kwargs):
            self.last_cookies = kwargs.get("cookies")
            return super().get(url, **kwargs)

    fake = _CookieSession({PAGE_URL: _FakeResponse(200, "x")})
    clk = _FakeClock()
    sess = PoliteSession(session=fake, sleep=clk.sleep, clock=clk.clock)
    sess.get(PAGE_URL, cookies={"market": "abc"})
    assert fake.last_cookies == {"market": "abc"}
