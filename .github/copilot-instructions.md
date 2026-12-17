# Copilot-Anweisungen für prospekt-agent

## Arbeitsweise
- Bevor du Code änderst: Schlage zuerst einen Plan vor (was, warum, welche Dateien) und warte auf ausdrückliche Freigabe.
- Gib geänderte Dateien immer vollständig aus, nicht nur Ausschnitte.
- Ändere keine bestehenden Design-Entscheidungen stillschweigend. Wenn du etwas rückgängig machen oder anders lösen willst, sag es vorher.
- Prüfe Behauptungen über den Code (z. B. „ist schon in requirements.txt“), statt sie anzunehmen.

## Projekt
- Python 3.12, Streamlit-Dashboard, SQLite, läuft als Home-Assistant-Add-on (amd64, Alpine-Base-Image).
- Adapter pro Markt in `src/adapters/`, gemeinsame Basisklasse in `base.py`.
- Tests mit pytest in `tests/`. Neue Parser-Logik braucht einen Test mit gespeicherter HTML/JSON-Datei.

## Scraping-Regeln
- Keine Umgehung von Bot-Schutz (kein TLS-Fingerprint-Spoofing, keine CAPTCHA-Umgehung).
- robots.txt respektieren, höchstens ein Abruf pro Markt und Tag, Pausen zwischen Anfragen.
- Bei 403/429 abbrechen und den Markt als nicht verfügbar markieren.
- Vorhandene Angebote erst ersetzen, wenn ein neuer Abruf erfolgreich war.

## Sicherheit
- Keine Zugangsdaten, Filial-IDs oder persönlichen Daten in den Code oder die config.yaml-Standardwerte schreiben.
