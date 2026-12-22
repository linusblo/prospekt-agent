# Changelog

## 1.6.0

- **Wandtablet:** Nach jedem Abruf (und beim Start) legt der Agent eine Liste aller aktuellen Angebote unter `http://<HA-IP>:8501/app/static/angebote.json` ab. Das TileBoard zeigt sie auf einer eigenen Seite an. Nur im Heimnetz erreichbar.

## 1.5.1

- **Kompaktere Angebotskarten:** Händler, Top-Preis und Gültigkeit („bis Sa. 26.12.“) stehen in einer Zeile, die Karte ist etwa halb so hoch.
- **Preis pro Liter/Kilo** groß und fett direkt unter dem Namen.
- **＋ und ✕ stehen auch auf dem Handy rechts neben der Karte** statt darunter.
- UVP nur noch einmal angezeigt; keine verirrten Trennpunkte mehr.
- „Märkte OK“ zählt nur eingeschaltete Märkte (Edeka/Combi aus = nicht mitgezählt).
- Farbpunkte im Markt-Filter passen wieder zum jeweiligen Markt.

## 1.5.0

- **Wocheneinkauf:** feste Artikel (Cola Zero, Barilla Nudeln, Salvus im Glas, Milch von Bärenmarke/Weihenstephan, Butter von Weihenstephan/Meggle) mit dem günstigsten Angebot der Woche, im Dashboard bearbeitbar.
- Der Wocheneinkauf geht per Knopfdruck und sonntags automatisch in die Einkaufsliste von Home Assistant (nur 🛒-Einträge werden ersetzt).
- **Sonntags-Push** um 18 Uhr mit dem Wocheneinkauf und weiteren Top-Preisen.
- **Ruhezeiten:** 22–7 Uhr keine Pushs; was nachts anfällt, kommt um 7:30 gesammelt.
- **Dashboard in der HA-Seitenleiste und -App** (Ingress, mit HA-Login).
- **iPhone-Widget:** Der Agent legt die besten Angebote der Woche in ein GitHub-Gist, das Widget liest sie dort.
- Kaufland- und Trinkgut-Angebote verschwinden nicht mehr schon am Morgen ihres letzten Tages; Kaufland-Wochen starten montags statt sonntags.
- Zeitplan läuft in deutscher Zeit (der Abruf „06:00“ lief bisher um 07:00).
- „Aktualisieren“ startet denselben Lauf wie morgens (mit Markt-Status, Pushs und Sperre gegen Doppel-Läufe).
- Edeka und Combi sind standardmäßig aus; Angebote abgeschalteter Märkte werden entfernt.
- Wishlist: Platzhalter klar als Hinweis erkennbar, Ausschlusswörter in der Übersicht sichtbar.
- GitHub: automatische Tests bei jedem Pull Request, Dependabot für Paket-Updates.

## 1.4.1

- Push: Der Home-Assistant-Token wird jetzt zuverlässig gefunden (vorher blieb Push trotz eingetragenem Dienst aus).
- Trinkgut: Angebote zeigen jetzt ihren Gültigkeitszeitraum, die vollständige Gebindegröße mit Literpreis und das Pfand.
- Aldi Nord: Streichpreise, die nur die Herstellerempfehlung (UVP) sind, werden als „UVP“ gekennzeichnet und nicht mehr als Ersparnis gezählt.
- Pfand wird bei Getränken in den Treffern angezeigt.
- Sorten-Gruppen zeigen wieder die Marke.
- Matching: Produkte, in denen das Suchwort nur als Zutat vorkommt („Scheiben mit Skyr“), zählen nicht mehr als Treffer.
- Märkte, deren robots.txt den Abruf dauerhaft verbietet, zeigen keine veralteten Angebote mehr.
- Status-Seite erklärt, warum Push aus ist.

## 1.4.0

- Sicheres Scraping (ehrlicher User-Agent, robots.txt, Pausen), ausfallsicheres Speichern, Markt-Status.
- Neues Dashboard-Design, Push-Benachrichtigungen bei Top-Preisen.
- Richtige Filialen für Kaufland (Arnsberg-Bruchhausen) und Trinkgut (Seifert, Neheim).
