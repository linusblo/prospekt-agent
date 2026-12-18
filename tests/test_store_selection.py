"""Filialauswahl: Kaufland und Trinkgut schicken die gewählte Filiale als Cookie mit."""
from __future__ import annotations

from src.adapters import kaufland as kaufland_mod
from src.adapters import trinkgut as trinkgut_mod
from src.adapters.kaufland import KauflandAdapter
from src.adapters.trinkgut import TrinkgutAdapter


class _Resp:
    text = "<html></html>"


class _Recorder:
    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return _Resp()


def _patch(monkeypatch, module):
    rec = _Recorder()
    monkeypatch.setattr(module, "get_session", lambda: rec)
    return rec


def test_kaufland_sends_store_cookie(monkeypatch):
    rec = _patch(monkeypatch, kaufland_mod)
    KauflandAdapter(store_id="DE1350")._fetch_html()
    assert rec.calls[0][1]["cookies"] == {"x-aem-variant": "DE1350"}


def test_kaufland_without_store_sends_no_cookie(monkeypatch):
    rec = _patch(monkeypatch, kaufland_mod)
    KauflandAdapter()._fetch_html()
    assert rec.calls[0][1]["cookies"] is None


def test_trinkgut_sends_market_cookie(monkeypatch):
    rec = _patch(monkeypatch, trinkgut_mod)
    TrinkgutAdapter(market_id="a8872ef8-cca3-4488-be40-8981aedf4809")._fetch_html()
    assert rec.calls[0][1]["cookies"] == {"market": "a8872ef8-cca3-4488-be40-8981aedf4809"}


def test_trinkgut_blank_market_means_no_cookie(monkeypatch):
    rec = _patch(monkeypatch, trinkgut_mod)
    TrinkgutAdapter(market_id="  ")._fetch_html()
    assert rec.calls[0][1]["cookies"] is None
