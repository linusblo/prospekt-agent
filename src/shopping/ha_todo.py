"""
Abgleich mit einer To-do-Liste in Home Assistant (Standard: todo.shopping_list,
die Einkaufsliste der HA-App).

Nur Einträge, die mit HA_MARKER ("🛒 ") beginnen, gehören dem Agenten und
werden beim Abgleich ersetzt. Eigene Einträge bleiben unangetastet.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import requests

from src.shopping.staples import HA_MARKER

if TYPE_CHECKING:
    from src.config.settings import Settings

log = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 15


class HomeAssistantTodo:
    def __init__(self, base_url: str, token: str, entity_id: str,
                 session: requests.Session | None = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self.entity_id = entity_id
        self._session = session or requests.Session()

    @classmethod
    def from_settings(cls, cfg: Settings) -> HomeAssistantTodo | None:
        if not (cfg.ha_configured and cfg.SHOPPING_LIST_ENTITY):
            return None
        return cls(cfg.HA_URL, cfg.HA_TOKEN, cfg.SHOPPING_LIST_ENTITY)

    # ── API ────────────────────────────────────────────────────────────────

    def _call(self, service: str, payload: dict, return_response: bool = False) -> dict:
        url = f"{self._base_url}/api/services/todo/{service}"
        if return_response:
            url += "?return_response"
        resp = self._session.post(
            url, json=payload, timeout=_TIMEOUT_SECONDS,
            headers={"Authorization": f"Bearer {self._token}"},
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"todo.{service}: HTTP {resp.status_code} {resp.text[:200]}")
        try:
            return resp.json() if resp.content else {}
        except ValueError:
            return {}

    def get_items(self) -> list[dict]:
        data = self._call(
            "get_items",
            {"entity_id": self.entity_id, "status": ["needs_action", "completed"]},
            return_response=True,
        )
        response = data.get("service_response", data) if isinstance(data, dict) else {}
        return (response.get(self.entity_id) or {}).get("items", [])

    # ── Abgleich ───────────────────────────────────────────────────────────

    def replace_agent_items(self, summaries: list[str]) -> tuple[int, int]:
        """
        Entfernt alle bisherigen Agent-Einträge und trägt die neuen ein.
        Gibt (entfernt, hinzugefügt) zurück.
        """
        old = [i for i in self.get_items() if str(i.get("summary", "")).startswith(HA_MARKER)]
        if old:
            refs = [i.get("uid") or i.get("summary") for i in old]
            self._call("remove_item", {"entity_id": self.entity_id, "item": refs})
        for summary in summaries:
            self._call("add_item", {"entity_id": self.entity_id, "item": summary})
        log.info("HA-Einkaufsliste %s: %d alte Einträge ersetzt, %d neu.",
                 self.entity_id, len(old), len(summaries))
        return len(old), len(summaries)
