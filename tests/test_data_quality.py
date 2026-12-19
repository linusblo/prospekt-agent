"""Datenqualität: Gültigkeit, Pfand, volle Beschreibungen, UVP-Kennzeichnung, Zutaten-Treffer."""
from __future__ import annotations

from datetime import datetime, timezone

from src.adapters import trinkgut as trinkgut_mod
from src.adapters.aldi_nord import AldiNordAdapter
from src.adapters.trinkgut import TrinkgutAdapter
from src.http_client import RobotsDisallowed
from src.matching.matcher import _matches_as_product, _offer_text
from src.utils.formatting import is_uvp, real_original_price

_OVERVIEW = """
<html><body>
<p class="intro">Gültig vom 14.12.2026 bis 19.12.2026&nbsp;&nbsp;|&nbsp;&nbsp;Nur solange der Vorrat reicht.</p>
<div class="product-box box-boxed">
  <div class="product-image-wrapper"><a href="https://www.trinkgut.de/aktuelle-angebote/paulaner-spezi-o.-limo"><img src="a.png"></a></div>
  <div class="product-info"><p class="product-price"><span> 9.99 </span></p>
  <p class="h4 product-name"> Paulaner Spezi o. Limo </p>
  <p class="product-description"> versch. Sorten, teilweise koffeinhaltig, Kasten = ... </p></div>
</div>
<div class="product-box box-boxed">
  <div class="product-image-wrapper"><a href="/aktuelle-angebote/veltins-puelleken"><img src="b.png"></a></div>
  <div class="product-info"><p class="product-price"><span> 4.49 </span></p>
  <p class="h4 product-name"> Veltins helles Pülleken </p>
  <p class="product-description"> Pack = 6 x 0,33 l (1 l = € 2.27) zzgl. € 0.48 Pfan... </p></div>
</div>
</body></html>
"""

_DETAIL = (
    '<dl><dt>Beschreibung</dt><dd itemprop="description">versch. Sorten, teilweise '
    "koffeinhaltig, Kasten = 20 x 0,5 l Glas (1&nbsp;l&nbsp;= €&nbsp;1.00) zzgl. € 3.10 Pfand</dd></dl>"
)


class _Resp:
    def __init__(self, text):
        self.text = text


class _DetailSession:
    def __init__(self, exc=None):
        self.calls = []
        self.exc = exc

    def get(self, url, **kwargs):
        self.calls.append(url)
        if self.exc:
            raise self.exc
        return _Resp(_DETAIL)


def _parse(monkeypatch, session=None):
    session = session or _DetailSession()
    monkeypatch.setattr(trinkgut_mod, "get_session", lambda: session)
    adapter = TrinkgutAdapter()
    adapter._detail_budget = trinkgut_mod.MAX_DETAIL_FETCHES
    offers = {o.name: o for o in adapter._parse_offers(_OVERVIEW)}
    return offers, session


class TestTrinkgut:
    def test_validity_from_page_header(self, monkeypatch):
        offers, _ = _parse(monkeypatch)
        o = offers["Paulaner Spezi o. Limo"]
        # 14.12. 00:00 bis 19.12. 23:59:59 deutscher Zeit (MEZ = UTC+1)
        assert o.valid_from == datetime(2026, 12, 13, 23, 0, tzinfo=timezone.utc)
        assert o.valid_until == datetime(2026, 12, 19, 22, 59, 59, tzinfo=timezone.utc)

    def test_truncated_description_completed_from_detail_page(self, monkeypatch):
        offers, session = _parse(monkeypatch)
        o = offers["Paulaner Spezi o. Limo"]
        assert session.calls == ["https://www.trinkgut.de/aktuelle-angebote/paulaner-spezi-o.-limo"]
        assert o.sales_unit_raw == "20 x 0,5 l Glas Kasten"
        assert o.base_price_value == 1.0 and o.base_price_unit == "L"
        assert o.deposit_value == 3.10 and o.is_deposit_product

    def test_detail_page_only_when_needed(self, monkeypatch):
        offers, session = _parse(monkeypatch)
        o = offers["Veltins helles Pülleken"]
        # Gebinde + Grundpreis stehen schon im Kurztext → keine Extra-Anfrage
        assert all("veltins" not in url for url in session.calls)
        assert o.base_price_value == 2.27
        assert o.deposit_value == 0.48            # aus gekürztem "Pfan..."
        assert not o.short_description.endswith("...")

    def test_robots_on_detail_pages_falls_back_to_short_text(self, monkeypatch):
        offers, session = _parse(monkeypatch, _DetailSession(exc=RobotsDisallowed("x")))
        assert offers["Paulaner Spezi o. Limo"].sale_price == 9.99
        assert len(session.calls) == 1            # danach keine weiteren Versuche

    def test_html_file_mode_makes_no_requests(self, monkeypatch, tmp_path):
        session = _DetailSession()
        monkeypatch.setattr(trinkgut_mod, "get_session", lambda: session)
        f = tmp_path / "t.html"
        f.write_text(_OVERVIEW, encoding="utf-8")
        TrinkgutAdapter(html_file=str(f)).fetch_offers()
        assert session.calls == []


class TestAldiUvp:
    def _offer(self, strike):
        product = {
            "productSlug": "x", "name": "Fusilli No. 98", "brandName": "BARILLA",
            "currentPrice": {"priceValue": 1.39, "strikePrice": strike},
        }
        return AldiNordAdapter()._map_to_offer(product, datetime.now(timezone.utc))

    def test_uvp_label_is_kept(self):
        o = self._offer({"strikePriceValue": 3.99, "strikePriceLabel": "UVP"})
        assert o.original_price == 3.99 and o.original_price_label == "UVP"

    def test_plain_strike_price_has_no_label(self):
        o = self._offer({"strikePriceValue": 3.49})
        assert o.original_price_label is None


class TestSavingsIgnoreUvp:
    def test_uvp_not_counted_as_real_original(self):
        o = {"original_price": 3.99, "original_price_label": "UVP", "sale_price": 1.39}
        assert is_uvp(o)
        assert real_original_price(o) is None

    def test_regular_strike_price_counts(self):
        o = {"original_price": 2.79, "original_price_label": None, "sale_price": 0.99}
        assert real_original_price(o) == 2.79


class TestIngredientMatches:
    def _m(self, name, brand, terms):
        return _matches_as_product(set(terms), _offer_text({"name": name, "brand": brand}))

    def test_skyr_cheese_slices_are_not_skyr(self):
        assert not self._m("Scheiben mit Skyr", "GÉRAMONT", ["skyr"])

    def test_real_skyr_still_matches(self):
        assert self._m("Alnatura Bio Skyr", "Alnatura", ["skyr"])
        assert self._m("Skyr Natur", "ARLA", ["skyr"])

    def test_word_elsewhere_still_counts(self):
        assert self._m("Skyr Joghurt mit Skyr-Kulturen", "", ["skyr"])
