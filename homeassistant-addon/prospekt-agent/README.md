# Prospekt-Agent — Home Assistant Add-on

Supermarkt-Angebote automatisch scrapen und im lokalen Streamlit-Dashboard anzeigen.

Unterstützte Märkte: Aldi Nord, Kaufland, Edeka, Combi, Trinkgut.

---

## Installation

1. **Settings → Add-ons → Add-on Store → ⋮ → Repositories**
2. URL eintragen: `https://github.com/linusblo/prospekt-agent`
3. "Prospekt-Agent" in der Liste finden und installieren
4. **Konfiguration** anpassen (siehe unten)
5. Add-on starten

---

## Konfiguration

| Option | Default | Beschreibung |
|---|---|---|
| `smtp_email` | — | Absender-Adresse für E-Mail-Alarme |
| `smtp_password` | — | Gmail App-Passwort (kein Account-Passwort!) |
| `kaufland_store_id` | `DE1350` | Kaufland-Filiale (DE1350 = Arnsberg-Bruchhausen, Westring 10). Leer = Standard-Filiale Neckarsulm |
| `trinkgut_market_id` | Seifert, Neheim | Trinkgut-Markt (UUID, Standard = trinkgut Seifert, Lange Wende 111, Arnsberg-Neheim). Leer = nur überregionale Angebote, mit Markt kommen die lokalen dazu |
| `edeka_market_id` | leer (aus) | Edeka Filial-ID (071115 = EDEKA Weber, Arnsberg-Neheim). Aus, weil Edeka automatische Abrufe blockt |
| `combi_store_id` | leer (aus) | Combi Bonial-Store-ID. Aus, weil die Quelle Abrufe per robots.txt verbietet |
| `combi_publisher_id` | `DE-42265682` | Combi Bonial-Publisher-ID |
| `scrape_time` | `06:00` | Uhrzeit des täglichen Scraper-Laufs (HH:MM) |
| `push_notify_services` | — | notify-Dienst(e) der Home-Assistant-App für Push, komma-getrennt (z. B. `mobile_app_linus_handy, mobile_app_papa`) |
| `push_quiet_start` / `push_quiet_end` | `22:00` / `07:00` | Ruhezeit (deutsche Zeit): keine Pushs, danach um Ende + 30 Min. gesammelt. Leer = keine Ruhezeit |
| `weekly_summary` | `sun 18:00` | Wochen-Zusammenfassung mit dem Wocheneinkauf per Push (Tag `mon`…`sun`). Leer = aus |
| `shopping_list_entity` | `todo.shopping_list` | To-do-Liste in Home Assistant, in die der Wocheneinkauf kommt. Leer = aus |
| `dashboard_url` | — | Link beim Tippen auf eine Push-Nachricht, z. B. die Seitenleisten-Adresse des Dashboards |
| `widget_gist_id` / `widget_github_token` | — | iPhone-Widget: ID eines GitHub-Gists und ein Schlüssel nur mit Gist-Schreibrecht. Der Agent legt dort nach jedem Lauf die besten Angebote ab |

### Push-Benachrichtigungen einrichten

1. Auf jedem Handy die **Home-Assistant-App** installieren und mit eurem Home Assistant verbinden.
2. In Home Assistant unter *Entwicklerwerkzeuge → Aktionen* nach `notify.mobile_app_` suchen –
   dort steht der Name pro Gerät, z. B. `notify.mobile_app_linus_handy`.
3. Diese Namen (mit oder ohne `notify.`) bei `push_notify_services` eintragen und das Add-on neu starten.
4. Im Dashboard unter **Status → Test-Push senden** prüfen, ob die Nachricht ankommt.

Eine Push-Nachricht kommt, wenn ein Wishlist-Treffer ein **Top-Preis** ist (Ampel 🟢: günstiger als die
meisten Preise der letzten Wochen) oder eine eigene Alarm-Schwelle unterschreitet. Jedes Angebot wird pro
Angebotswoche nur einmal gemeldet; bei mehr als drei Treffern gleichzeitig kommt eine Sammel-Nachricht.

---

## Dashboard

Das Streamlit-Dashboard ist erreichbar unter:

```
http://<HA-IP-Adresse>:8501
```

---

## Datenhaltung und Persistenz

### Datenbank

Die SQLite-Datenbank liegt unter `/data/offers.db` im Add-on-Datenverzeichnis.

- **Überlebt Restarts:** ja — `/data` ist persistent
- **In HA-Backups enthalten:** ja — HA Supervisor sichert `/data` automatisch
- **Pfad im Container:** `/data/offers.db`

### Wishlist

Die `wishlist.yaml` aus dem Repository ist der **initiale Seed**:
- Beim **Erststart** wird sie automatisch nach `/data/wishlist.yaml` kopiert
- Ab dann verwaltest du die Wishlist ausschließlich über das Dashboard
- Die Datei in `/data/` bleibt beim Update des Add-ons erhalten

---

## Logs

Logs findest du unter:

**Settings → System → Logs → (Dropdown) Add-on Prospekt-Agent**

Typische Log-Einträge:

```
[INFO]  Starte Scraper-Lauf...
[INFO]  Aldi Nord: 176 Angebote gefunden
[ERROR] Fehler bei kaufland — Details folgen (Stacktrace)
[INFO]  Scraper-Lauf erfolgreich abgeschlossen (Dauer: 42s)
```

Wenn ein einzelner Markt einen Fehler wirft, laufen die anderen weiter.
Der Scraper schlägt nur komplett fehl (Exit-Code 1) wenn **alle** Sources
gleichzeitig keine Daten liefern.

---

## Release-Workflow

Bei jeder neuen Version folgt dieser Ablauf:

```bash
# 1. Tag setzen (auf dem aktuellen Commit)
git tag v1.1.0
git push origin v1.1.0

# 2. Add-on-Dateien anpassen
#    - homeassistant-addon/prospekt-agent/build.yaml:
#        args.GIT_TAG: "v1.1.0"
#    - homeassistant-addon/prospekt-agent/config.yaml:
#        version: "1.1.0"

# 3. Commit + Push
git add homeassistant-addon/
git commit -m "chore: bump add-on to v1.1.0"
git push
```

HA Supervisor erkennt die neue `version` in `config.yaml` und bietet
im Dashboard ein Update an. Der Build zieht dann exakt den Stand von
`v1.1.0` — deterministisch, kein `main`-Drift.

**Für Entwicklungstests** bleibt `GIT_TAG: "main"` in `build.yaml`.
Das reicht für lokale `docker build`-Tests.

---

## Technische Details

- **Python:** 3.12
- **Build-Strategie:** `git clone --depth 1 --branch ${GIT_TAG}` im Dockerfile
- **Prozessmanagement:** supervisord (Streamlit + Scheduler als separate Prozesse)
- **Scraper-Schedule:** täglich zur konfigurierten Uhrzeit via `schedule`-Library
- **HTTP-Abrufe:** gemeinsame Schicht `src/http_client.py` – ehrlicher User-Agent, robots.txt-Prüfung,
  2 s Pause pro Host, Retry nur bei Netzwerk-/Serverfehlern, Abbruch bei 403/429 (keine Umgehung von Bot-Schutz)
- **Ausfallsicher:** Angebote eines Marktes werden nur nach erfolgreichem Abruf ersetzt;
  Status pro Markt steht im Dashboard-Tab „Status“


## Wocheneinkauf

Im Tab **Einkaufsliste** steht oben der Wocheneinkauf: für jeden Stammartikel das
günstigste Angebot der nächsten 7 Tage (nach Grundpreis). Stammartikel werden unter
„Stammartikel bearbeiten“ gepflegt (Marken, Pflichtwörter wie `glas`, Ausschlüsse).
Sonntags um 18 Uhr kommt die Zusammenfassung als Push, und die Liste landet in der
Einkaufsliste von Home Assistant. Dabei werden nur Einträge mit 🛒 ersetzt; eigene
Einträge bleiben stehen.

## Dashboard in Home Assistant

Das Dashboard erscheint als **Prospekte** in der Seitenleiste und in der HA-App,
geschützt durch den HA-Login. Der direkte Port 8501 im Heimnetz hat keinen Login und
kann in den Netzwerk-Einstellungen des Add-ons abgeschaltet werden.
