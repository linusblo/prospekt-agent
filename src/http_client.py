"""
Gemeinsame HTTP-Schicht für alle Adapter.

Ziele:
- Ehrlicher User-Agent statt gefälschtem Browser (mit Link zum Projekt).
- robots.txt wird vor jedem Abruf geprüft (pro Host gecacht).
- Mindestabstand zwischen zwei Anfragen an denselben Host.
- Erneuter Versuch nur bei Netzwerkfehlern, Timeouts und 5xx (mit wachsender Pause).
- Bei 403/429 sofortiger Abbruch: Der Betreiber will das gerade nicht,
  also wird nichts umgangen, sondern der Markt als "blockiert" gemeldet.
"""
from __future__ import annotations

import logging
import threading
import time
from urllib import robotparser
from urllib.parse import urlsplit

import requests

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (compatible; ProspektAgent/1.4; "
    "+https://github.com/linusblo/prospekt-agent)"
)

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "de-DE,de;q=0.9",
}

# Pause zwischen zwei Anfragen an denselben Host (Sekunden)
MIN_DELAY_SECONDS = 2.0
# Wartezeiten vor dem 2. und 3. Versuch (Sekunden)
RETRY_BACKOFF_SECONDS = (5.0, 15.0)
REQUEST_TIMEOUT_SECONDS = 30


class FetchError(Exception):
    """Basisklasse für alle Abruf-Probleme, die der Agent als Status meldet."""


class FetchBlocked(FetchError):
    """Der Server hat mit 403 oder 429 geantwortet."""

    def __init__(self, url: str, status_code: int) -> None:
        self.url = url
        self.status_code = status_code
        super().__init__(f"HTTP {status_code} für {url} – Abruf wird nicht umgangen")


class RobotsDisallowed(FetchError):
    """Die robots.txt des Hosts verbietet den Abruf dieser URL."""

    def __init__(self, url: str) -> None:
        self.url = url
        super().__init__(f"robots.txt verbietet den Abruf von {url}")


class PoliteSession:
    """
    Dünne Hülle um requests.Session mit robots.txt-Prüfung, Pausen und Retries.

    Für Tests lassen sich `session`, `sleep` und `clock` austauschen.
    """

    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        min_delay: float = MIN_DELAY_SECONDS,
        backoff: tuple[float, ...] = RETRY_BACKOFF_SECONDS,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
        sleep=time.sleep,
        clock=time.monotonic,
    ) -> None:
        self._session = session or requests.Session()
        self._session.headers.update(DEFAULT_HEADERS)
        self._min_delay = min_delay
        self._backoff = backoff
        self._timeout = timeout
        self._sleep = sleep
        self._clock = clock
        self._robots: dict[str, robotparser.RobotFileParser] = {}
        self._last_request: dict[str, float] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Öffentliche API
    # ------------------------------------------------------------------

    def get(
        self,
        url: str,
        *,
        params: dict | None = None,
        accept: str = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        cookies: dict | None = None,
    ) -> requests.Response:
        """
        GET mit robots.txt-Prüfung, Pause und Retry. Wirft FetchError-Unterklassen.
        cookies: z. B. die Filialauswahl eines Marktes (wie im Browser gesetzt).
        """
        if not self.allowed(url):
            raise RobotsDisallowed(url)

        headers = {"Accept": accept}
        attempts = len(self._backoff) + 1
        last_exc: Exception | None = None

        for attempt in range(attempts):
            if attempt:
                wait = self._backoff[attempt - 1]
                log.info("Neuer Versuch %d/%d für %s in %.0f s", attempt + 1, attempts, url, wait)
                self._sleep(wait)

            self._wait_for_host(url)
            try:
                resp = self._session.get(
                    url, params=params, headers=headers, cookies=cookies,
                    timeout=self._timeout, allow_redirects=True,
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_exc = exc
                log.warning("Netzwerkfehler bei %s: %s", url, exc)
                continue

            if resp.status_code in (403, 429):
                raise FetchBlocked(url, resp.status_code)
            if resp.status_code >= 500:
                last_exc = requests.HTTPError(f"HTTP {resp.status_code} für {url}", response=resp)
                log.warning("Serverfehler %d bei %s", resp.status_code, url)
                continue

            resp.raise_for_status()
            return resp

        raise FetchError(f"{url} nach {attempts} Versuchen nicht erreichbar: {last_exc}")

    def allowed(self, url: str) -> bool:
        """True, wenn die robots.txt des Hosts den Abruf erlaubt."""
        parser = self._robots_for(url)
        return parser.can_fetch(USER_AGENT, url)

    # ------------------------------------------------------------------
    # Interna
    # ------------------------------------------------------------------

    def _robots_for(self, url: str) -> robotparser.RobotFileParser:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            cached = self._robots.get(origin)
        if cached is not None:
            return cached

        parser = robotparser.RobotFileParser()
        robots_url = f"{origin}/robots.txt"
        self._wait_for_host(robots_url)
        try:
            resp = self._session.get(
                robots_url, headers={"Accept": "text/plain"}, timeout=self._timeout,
            )
            if resp.status_code in (401, 403):
                # Standardverhalten von robotparser: Zugriff komplett verweigert
                parser.disallow_all = True
            elif resp.status_code >= 400:
                # Keine robots.txt (404 o. ä.) → alles erlaubt
                parser.allow_all = True
            else:
                parser.parse(resp.text.splitlines())
        except (requests.ConnectionError, requests.Timeout) as exc:
            # robots.txt nicht erreichbar: lieber vorsichtig sein und nichts abrufen.
            # Der Seitenabruf würde ohnehin am selben Netzwerkproblem scheitern.
            log.warning("robots.txt von %s nicht erreichbar: %s", origin, exc)
            raise FetchError(f"robots.txt von {origin} nicht erreichbar: {exc}") from exc

        with self._lock:
            self._robots[origin] = parser
        return parser

    def _wait_for_host(self, url: str) -> None:
        host = urlsplit(url).netloc
        with self._lock:
            last = self._last_request.get(host)
        if last is not None:
            remaining = self._min_delay - (self._clock() - last)
            if remaining > 0:
                self._sleep(remaining)
        with self._lock:
            self._last_request[host] = self._clock()


# Eine gemeinsame Instanz für einen Agent-Lauf (robots.txt-Cache, Pausen pro Host)
_default_session: PoliteSession | None = None


def get_session() -> PoliteSession:
    global _default_session
    if _default_session is None:
        _default_session = PoliteSession()
    return _default_session
