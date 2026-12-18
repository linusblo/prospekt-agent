# Changelog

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
