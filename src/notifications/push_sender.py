"""
Push-Benachrichtigungen über Home Assistant (Companion-App auf dem Handy).

Im Add-on wird die Home-Assistant-API über den Supervisor angesprochen
(`homeassistant_api: true` in config.yaml, Token kommt als SUPERVISOR_TOKEN).
Für lokale Tests können HA_URL und HA_TOKEN (Long-Lived Access Token) gesetzt werden.

Ziel sind ein oder mehrere notify-Dienste, z. B. "mobile_app_linus_handy".
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import requests

if TYPE_CHECKING:
    from src.config.settings import Settings

log = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 15


class HomeAssistantPush:
    def __init__(self, base_url: str, token: str, services: list[str],
                 session: requests.Session | None = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._services = [_normalize_service(s) for s in services if s.strip()]
        self._session = session or requests.Session()

    @classmethod
    def from_settings(cls, settings: Settings) -> HomeAssistantPush | None:
        if not settings.push_configured:
            return None
        return cls(settings.HA_URL, settings.HA_TOKEN, settings.PUSH_NOTIFY_SERVICES)

    @property
    def services(self) -> list[str]:
        return list(self._services)

    def send(self, title: str, message: str, *, url: str | None = None,
             tag: str | None = None) -> int:
        """
        Schickt die Nachricht an alle konfigurierten notify-Dienste.
        Gibt die Anzahl erfolgreicher Zustellungen an Home Assistant zurück.
        """
        data: dict = {}
        if url:
            data["url"] = url            # iOS: Tippen öffnet die URL
            data["clickAction"] = url    # Android
        if tag:
            data["tag"] = tag            # gleiche Benachrichtigung ersetzt die alte
        payload: dict = {"title": title, "message": message}
        if data:
            payload["data"] = data

        delivered = 0
        for service in self._services:
            endpoint = f"{self._base_url}/api/services/notify/{service}"
            try:
                resp = self._session.post(
                    endpoint,
                    json=payload,
                    headers={"Authorization": f"Bearer {self._token}"},
                    timeout=_TIMEOUT_SECONDS,
                )
            except requests.RequestException as exc:
                log.error("Push an notify.%s fehlgeschlagen: %s", service, exc)
                continue
            if resp.status_code >= 400:
                log.error("Push an notify.%s abgelehnt: HTTP %d %s",
                          service, resp.status_code, resp.text[:200])
                continue
            delivered += 1
        return delivered


def _normalize_service(name: str) -> str:
    """Erlaubt 'notify.mobile_app_x' und 'mobile_app_x' gleichermaßen."""
    name = name.strip()
    return name.split(".", 1)[1] if name.startswith("notify.") else name
