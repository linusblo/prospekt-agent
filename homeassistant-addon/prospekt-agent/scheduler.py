"""
Zeitplaner für das Prospekt-Agent HA Add-on.

Läuft als dauerhafter supervisord-Prozess und startet in deutscher Ortszeit
(TZ, sonst Europe/Berlin):

- täglich um SCRAPE_TIME (Standard 06:00) den Abruf (run_agent.py),
- täglich 30 Min. nach Ende der Ruhezeit die zurückgehaltenen Pushs
  (send_pushes.py), z. B. um 07:30,
- wöchentlich zu WEEKLY_SUMMARY (Standard "sun 18:00") die Zusammenfassung
  mit dem Wocheneinkauf (weekly_summary.py).

Beim ersten Start ohne Datenbank: sofortiger Initiallauf.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

sys.path.insert(0, "/app")

from src.utils.dates import local_now, parse_hhmm  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [scheduler]  %(levelname)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("scheduler")

DB_PATH = os.getenv("DB_PATH", "/config/offers.db")

_DAYS = {"mon": 0, "mo": 0, "tue": 1, "di": 1, "wed": 2, "mi": 2, "thu": 3, "do": 3,
         "fri": 4, "fr": 4, "sat": 5, "sa": 5, "sun": 6, "so": 6}


def _run(script: str, label: str) -> None:
    log.info("Starte %s ...", label)
    start = datetime.now()
    result = subprocess.run([sys.executable, f"/app/scripts/{script}"], cwd="/app",
                            env=os.environ.copy())
    elapsed = (datetime.now() - start).seconds
    if result.returncode == 0:
        log.info("%s fertig (Dauer: %ds).", label, elapsed)
    elif result.returncode == 1 and script == "run_agent.py":
        log.error("%s fehlgeschlagen — kein Markt hat Daten geliefert (Dauer: %ds).", label, elapsed)
    else:
        log.warning("%s beendet mit Code %d (Dauer: %ds) — Details siehe oben.",
                    label, result.returncode, elapsed)


def _weekly_slot(value: str) -> tuple[int, str] | None:
    """"sun 18:00" → (6, "18:00"); leer/ungültig → None."""
    parts = (value or "").strip().lower().split()
    if len(parts) != 2 or parts[0][:3] not in _DAYS and parts[0] not in _DAYS:
        return None
    day = _DAYS.get(parts[0]) if parts[0] in _DAYS else _DAYS[parts[0][:3]]
    return (day, parts[1]) if parse_hhmm(parts[1]) else None


def build_jobs() -> list[dict]:
    jobs: list[dict] = []
    scrape_time = os.getenv("SCRAPE_TIME", "06:00")
    if parse_hhmm(scrape_time):
        jobs.append({"label": "Abruf", "script": "run_agent.py", "at": scrape_time, "day": None})

    quiet_end = parse_hhmm(os.getenv("PUSH_QUIET_END", "07:00"))
    if quiet_end and parse_hhmm(os.getenv("PUSH_QUIET_START", "22:00")):
        catch_up = (datetime.combine(datetime.today(), quiet_end) + timedelta(minutes=30)).strftime("%H:%M")
        jobs.append({"label": "Pushs nachholen", "script": "send_pushes.py", "at": catch_up, "day": None})

    slot = _weekly_slot(os.getenv("WEEKLY_SUMMARY", "sun 18:00"))
    if slot:
        jobs.append({"label": "Wochen-Zusammenfassung", "script": "weekly_summary.py",
                     "at": slot[1], "day": slot[0]})
    return jobs


def main() -> None:
    jobs = build_jobs()
    for job in jobs:
        when = job["at"] + ("" if job["day"] is None else f" (Wochentag {job['day']})")
        log.info("Geplant: %s um %s (Ortszeit)", job["label"], when)
    log.info("DB-Pfad: %s", DB_PATH)

    if not os.path.exists(DB_PATH):
        log.info("DB noch nicht vorhanden — starte Initiallauf sofort.")
        _run("run_agent.py", "Initiallauf")
    else:
        _run("export_board.py", "Angebots-Liste fürs Wandtablet")

    last_run: dict[str, str] = {}
    while True:
        now = local_now()
        stamp = now.strftime("%Y-%m-%d %H:%M")
        for job in jobs:
            if now.strftime("%H:%M") != job["at"]:
                continue
            if job["day"] is not None and now.weekday() != job["day"]:
                continue
            if last_run.get(job["label"]) == stamp:
                continue
            last_run[job["label"]] = stamp
            _run(job["script"], job["label"])
        time.sleep(20)


if __name__ == "__main__":
    main()
