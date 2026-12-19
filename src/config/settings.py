from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

# s6-overlay (HA-Basisimages) legt die Container-Umgebung zusätzlich als Dateien ab.
# Prozesse, die nicht über with-contenv gestartet werden, sehen z. B. SUPERVISOR_TOKEN
# sonst nicht.
_S6_ENV_DIR = "/run/s6/container_environment"


def _read_s6_env(name: str) -> str:
    try:
        with open(os.path.join(_S6_ENV_DIR, name), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


class Settings:
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587

    def __init__(self) -> None:
        self.SMTP_EMAIL    = os.getenv("SMTP_EMAIL", "")
        self.SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
        self.email_configured = bool(self.SMTP_EMAIL and self.SMTP_PASSWORD)
        self.DEFAULT_ALERT_RECIPIENTS: list[str] = (
            [self.SMTP_EMAIL] if self.SMTP_EMAIL else []
        )
        if not self.email_configured:
            log.warning(
                "SMTP_EMAIL oder SMTP_PASSWORD fehlt in .env — "
                "E-Mail-Alarm deaktiviert. Konfiguriere beide Werte für Benachrichtigungen."
            )
        # Kaufland: Filial-ID (leer → Standard-Filiale der Website, Neckarsulm)
        self.KAUFLAND_STORE_ID: str = os.getenv("KAUFLAND_STORE_ID", "DE1350")
        # Trinkgut: Markt-ID (leer → nur überregionale Angebote).
        # Standard: trinkgut Seifert, Lange Wende 111, Arnsberg-Neheim
        self.TRINKGUT_MARKET_ID: str = os.getenv("TRINKGUT_MARKET_ID", "a8872ef8-cca3-4488-be40-8981aedf4809")
        # Edeka / Combi: standardmäßig AUS. Edeka blockt automatische Abrufe
        # (Bot-Schutz), Combis Prospekt-Quelle verbietet sie per robots.txt.
        # Wer eine ID setzt, schaltet den Adapter wieder ein.
        self.EDEKA_MARKET_ID: str = os.getenv("EDEKA_MARKET_ID", "")
        self.COMBI_STORE_ID: str = os.getenv("COMBI_STORE_ID", "")
        self.COMBI_PUBLISHER_ID: str = os.getenv("COMBI_PUBLISHER_ID", "DE-42265682")

        # Push-Benachrichtigungen über Home Assistant (Companion-App)
        # Komma-getrennte notify-Dienste, z. B. "mobile_app_linus_handy,mobile_app_papa"
        self.PUSH_NOTIFY_SERVICES: list[str] = [
            s.strip() for s in os.getenv("PUSH_NOTIFY_SERVICES", "").split(",") if s.strip()
        ]
        supervisor_token = os.getenv("SUPERVISOR_TOKEN", "") or _read_s6_env("SUPERVISOR_TOKEN")
        # Im Add-on: Supervisor-Proxy zur HA-API. Lokal: HA_URL + HA_TOKEN setzen.
        self.HA_URL: str = os.getenv("HA_URL") or (
            "http://supervisor/core" if supervisor_token else ""
        )
        self.HA_TOKEN: str = os.getenv("HA_TOKEN") or supervisor_token
        # Link, der beim Tippen auf die Benachrichtigung geöffnet wird (optional)
        self.DASHBOARD_URL: str = os.getenv("DASHBOARD_URL", "")
        self.push_configured: bool = bool(
            self.PUSH_NOTIFY_SERVICES and self.HA_URL and self.HA_TOKEN
        )
        # Ruhezeiten (deutsche Zeit): in diesem Fenster keine Pushs — sie werden
        # um PUSH_QUIET_END + 30 Min. gesammelt nachgeholt. Leer = keine Ruhezeit.
        self.PUSH_QUIET_START: str = os.getenv("PUSH_QUIET_START", "22:00")
        self.PUSH_QUIET_END: str = os.getenv("PUSH_QUIET_END", "07:00")
        # Wochen-Zusammenfassung per Push, z. B. "sun 18:00" (leer = aus)
        self.WEEKLY_SUMMARY: str = os.getenv("WEEKLY_SUMMARY", "sun 18:00")
        # To-do-Liste in Home Assistant für den Wocheneinkauf (leer = kein Abgleich)
        self.SHOPPING_LIST_ENTITY: str = os.getenv("SHOPPING_LIST_ENTITY", "todo.shopping_list")
        self.ha_configured: bool = bool(self.HA_URL and self.HA_TOKEN)
        # iPhone-Widget: Angebots-Feed in ein GitHub-Gist (beides leer = aus)
        self.WIDGET_GIST_ID: str = os.getenv("WIDGET_GIST_ID", "").strip()
        self.WIDGET_GITHUB_TOKEN: str = os.getenv("WIDGET_GITHUB_TOKEN", "").strip()


# Modulweite Singleton-Instanz
settings = Settings()
