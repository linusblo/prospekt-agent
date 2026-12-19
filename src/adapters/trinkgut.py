from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from .base import SupermarketAdapter
from ..http_client import FetchBlocked, FetchError, RobotsDisallowed, get_session
from ..models.offer import Offer, Supermarket
from ..models.trinkgut_description_parser import TrinkgutDescriptionParser
from ..utils.dates import end_of_day_utc, start_of_day_utc
from src.utils.brand_resolver import resolve_brand as _resolve_brand

log = logging.getLogger(__name__)

_BASE_URL = "https://www.trinkgut.de"
_OFFERS_URL = f"{_BASE_URL}/angebote"

# Die Übersicht kürzt Beschreibungen auf ~50 Zeichen ("Kasten = ...").
# Fehlen danach Gebinde oder Grundpreis, wird die Detailseite geladen —
# höflich begrenzt, damit ein Lauf nicht hunderte Seiten abruft.
MAX_DETAIL_FETCHES = 40
_TRUNC_RE    = re.compile(r"\s*(\.\.\.|…)\s*$")
_VALID_RE    = re.compile(r"Gültig\s+vom\s+(\d{1,2})\.(\d{1,2})\.(\d{4})\s+bis\s+(\d{1,2})\.(\d{1,2})\.(\d{4})")
_DEPOSIT_RE  = re.compile(r"zzgl\.\s*(?:€\s*)?(\d+[.,]\d{2})\s*(?:€\s*)?Pf", re.IGNORECASE)


class TrinkgutAdapter(SupermarketAdapter):
    def __init__(self, html_file: str | None = None, market_id: str | None = None) -> None:
        """
        market_id: Trinkgut-Markt-ID (UUID aus der Marktsuche auf trinkgut.de).
                   Ohne ID zeigt die Website nur die überregionalen Angebote;
                   mit Markt kommen die lokalen Angebote dazu (Cookie "market").
        """
        self._desc_parser = TrinkgutDescriptionParser()
        self._html_file   = html_file
        self._market_id   = (market_id or "").strip() or None

    @property
    def source_name(self) -> str:
        return Supermarket.TRINKGUT.value

    def fetch_offers(self) -> list[Offer]:
        html = self._fetch_html()
        offers = self._parse_offers(html)
        log.info("Trinkgut: %d Angebote gefunden", len(offers))
        return offers

    def _fetch_html(self) -> str:
        if self._html_file:
            log.info("Trinkgut: Lade HTML aus Datei %s", self._html_file)
            return Path(self._html_file).read_text(encoding="utf-8")
        log.info("Trinkgut: Lade %s", _OFFERS_URL)
        cookies = {"market": self._market_id} if self._market_id else None
        if self._market_id:
            log.info("Trinkgut: Markt %s", self._market_id)
        resp = get_session().get(_OFFERS_URL, cookies=cookies)
        return resp.text

    def _parse_offers(self, html: str) -> list[Offer]:
        soup = BeautifulSoup(html, "lxml")
        containers = soup.select("div.product-box.box-boxed")

        if not containers:
            log.warning(
                "Trinkgut: Keine Produkt-Container (.product-box.box-boxed) gefunden. "
                "Möglicherweise hat sich die Seitenstruktur geändert."
            )
            return []

        valid_from, valid_until = _parse_validity(soup)
        if valid_until is None:
            log.warning("Trinkgut: Gültigkeitszeitraum nicht gefunden.")

        now = datetime.now(timezone.utc)
        offers: list[Offer] = []
        self._detail_budget = 0 if self._html_file else MAX_DETAIL_FETCHES
        for box in containers:
            try:
                offer = self._map_to_offer(box, now)
                if offer:
                    offer.valid_from  = valid_from
                    offer.valid_until = valid_until
                    offers.append(offer)
            except Exception:
                log.debug("Trinkgut: Box übersprungen", exc_info=True)
        return offers

    def _full_description(self, short: str, detail_url: str | None) -> str:
        """
        Liefert die vollständige Beschreibung. Die Detailseite wird nur geladen,
        wenn der gekürzte Text weder Gebinde noch Grundpreis hergibt.
        """
        if not _TRUNC_RE.search(short) or not detail_url:
            return short
        parsed = self._desc_parser.parse(_TRUNC_RE.sub("", short))
        if parsed.base_price_value is not None and parsed.sales_unit_raw:
            return short
        if getattr(self, "_detail_budget", 0) <= 0:
            return short
        self._detail_budget -= 1
        try:
            resp = get_session().get(detail_url, cookies=self._cookies())
        except (FetchBlocked, RobotsDisallowed) as exc:
            log.info("Trinkgut: Detailseiten nicht abrufbar (%s) — nutze Kurztext.", exc)
            self._detail_budget = 0
            return short
        except FetchError:
            log.debug("Trinkgut: Detailseite fehlgeschlagen: %s", detail_url, exc_info=True)
            return short
        full = _parse_detail_description(resp.text)
        return full or short

    def _cookies(self) -> dict | None:
        return {"market": self._market_id} if self._market_id else None

    def _map_to_offer(self, box: Tag, scraped_at: datetime) -> Offer | None:
        # Name
        name_tag = box.select_one(".product-name")
        name = name_tag.get_text(strip=True) if name_tag else ""
        if not name:
            return None

        # Preis
        price_tag = box.select_one(".product-price")
        sale_price = _parse_price(price_tag) if price_tag else None
        if sale_price is None:
            log.debug("Trinkgut: Kein Preis für %r – übersprungen", name)
            return None

        # Bild + Link
        img_tag  = box.select_one(".product-image-wrapper img")
        link_tag = box.select_one(".product-image-wrapper a")

        image_url = None
        if img_tag:
            src = img_tag.get("src") or img_tag.get("data-src") or ""
            image_url = _absolute_url(src)

        href = (link_tag.get("href") or "") if link_tag else ""
        product_slug = href.strip("/").replace("/", "-") or re.sub(r"[^\w-]", "-", name.lower())

        # Beschreibung (Übersicht kürzt — ggf. von der Detailseite ergänzen)
        desc_tag = box.select_one(".product-description")
        description = desc_tag.get_text(" ", strip=True) if desc_tag else ""
        description = _clean_text(description)
        description = self._full_description(description, _absolute_url(href) if href else None)
        clean_description = _TRUNC_RE.sub("", description).strip()

        # Beschreibung parsen → Größe + Basispreis + Pfand
        parsed = self._desc_parser.parse(clean_description)
        deposit = _parse_deposit(clean_description)

        return Offer(
            source          = Supermarket.TRINKGUT,
            product_slug    = product_slug,
            name            = name,
            brand           = _resolve_brand(name),
            short_description = clean_description or None,
            sale_price      = sale_price,
            base_price_value = parsed.base_price_value,
            base_price_unit  = parsed.base_price_unit,
            sales_unit_raw   = parsed.sales_unit_raw,
            is_deposit_product = deposit is not None,
            deposit_value    = deposit,
            category_ids     = ["Angebote"],
            image_url        = image_url,
            scraped_at       = scraped_at,
        )


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _parse_price(price_tag: Tag) -> float | None:
    """
    Parst <p class="product-price">3.<sup>99</sup></p> → 3.99.
    Behandelt auch "5.-" (ganzzahlig) und Whitespace.
    """
    raw = re.sub(r"\s+", "", price_tag.get_text())
    # "3.99", "3,99", "3.-", "5.–" usw.
    m = re.search(r"(\d+)[.,](\d{2}|[-–])", raw)
    if m:
        euros = m.group(1)
        cents = m.group(2)
        if cents in ("-", "–"):
            cents = "00"
        try:
            return float(f"{euros}.{cents}")
        except ValueError:
            pass
    # Fallback: ganze Zahl
    m = re.search(r"(\d+)", raw)
    if m:
        return float(m.group(1))
    return None


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _parse_validity(soup: BeautifulSoup) -> tuple[datetime | None, datetime | None]:
    """Liest "Gültig vom 14.12.2026 bis 19.12.2026" aus dem Seitenkopf."""
    text = _clean_text(soup.get_text(" "))
    m = _VALID_RE.search(text)
    if not m:
        return None, None
    d1, m1, y1, d2, m2, y2 = (int(x) for x in m.groups())
    try:
        return start_of_day_utc(date(y1, m1, d1)), end_of_day_utc(date(y2, m2, d2))
    except ValueError:
        return None, None


def _parse_deposit(description: str) -> float | None:
    """"zzgl. € 3.10 Pfand" → 3.10"""
    m = _DEPOSIT_RE.search(description or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


def _parse_detail_description(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    tag = soup.select_one('[itemprop="description"]')
    return _clean_text(tag.get_text(" ")) if tag else ""


def _extract_brand(name: str) -> str | None:
    """
    Leitet die Marke aus dem Produktnamen ab.

    Regel:
    - Erstes Wort → Marke (UPPERCASE)
    - Ausnahmen (zwei Wörter als Marke):
        * Erstes Wort < 3 Zeichen (z.B. "AK Racer" → "AK RACER")
        * Erstes Wort endet auf "." (Abkürzung, z.B. "Dr. Oetker" → "DR. OETKER")
    """
    if not name:
        return None
    words = name.split()
    if not words:
        return None
    first = words[0]
    take_two = len(words) > 1 and (len(first) < 3 or first.endswith("."))
    brand = (f"{first} {words[1]}" if take_two else first).upper().strip()
    return brand or None


def _absolute_url(url: str) -> str | None:
    if not url:
        return None
    if url.startswith("http"):
        return url
    return urljoin(_BASE_URL, url)
