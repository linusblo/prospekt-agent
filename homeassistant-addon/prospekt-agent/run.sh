#!/bin/bash
# Entrypoint für den Prospekt-Agent HA Add-on.
# Wird von CMD im Dockerfile aufgerufen.
set -e

echo "[INFO] Prospekt-Agent Add-on startet..."

# ── HA-Optionen einlesen ─────────────────────────────────────────────────────
# HA Supervisor schreibt die Add-on-Konfiguration nach /data/options.json
# bevor der Container startet. Wir exportieren die Werte als Umgebungsvariablen.
# load_dotenv() im Anwendungscode überschreibt bereits gesetzte Vars nicht
# (override=False ist der Default) — kein Konflikt nötig.
OPTIONS_FILE="/data/options.json"
if [ -f "$OPTIONS_FILE" ]; then
    eval "$(python3 << 'PYEOF'
import json, sys

try:
    opts = json.load(open("/data/options.json"))
except Exception as e:
    print(f"echo '[WARN] options.json nicht lesbar: {e}'", file=sys.stderr)
    opts = {}

pairs = {
    "SMTP_EMAIL":      opts.get("smtp_email",      ""),
    "SMTP_PASSWORD":   opts.get("smtp_password",   ""),
    "KAUFLAND_STORE_ID":  opts.get("kaufland_store_id",  "DE1350") or "",
    "TRINKGUT_MARKET_ID": opts.get("trinkgut_market_id", "a8872ef8-cca3-4488-be40-8981aedf4809") or "",
    "EDEKA_MARKET_ID":    opts.get("edeka_market_id",    "") or "",
    "COMBI_STORE_ID":     opts.get("combi_store_id",     "") or "",
    "COMBI_PUBLISHER_ID": opts.get("combi_publisher_id", "DE-42265682"),
    "SCRAPE_TIME":        opts.get("scrape_time",        "06:00"),
    "PUSH_NOTIFY_SERVICES": opts.get("push_notify_services", "") or "",
    "DASHBOARD_URL":        opts.get("dashboard_url",        "") or "",
    "PUSH_QUIET_START":     opts.get("push_quiet_start",     "22:00") or "",
    "PUSH_QUIET_END":       opts.get("push_quiet_end",       "07:00") or "",
    "WEEKLY_SUMMARY":       opts.get("weekly_summary",       "sun 18:00") or "",
    "SHOPPING_LIST_ENTITY": opts.get("shopping_list_entity", "todo.shopping_list") or "",
    "WIDGET_GIST_ID":       opts.get("widget_gist_id",       "") or "",
    "WIDGET_GITHUB_TOKEN":  opts.get("widget_github_token",  "") or "",
}
for k, v in pairs.items():
    v = str(v).replace("'", "'\\''")   # Shell-sicheres Escaping
    print(f"export {k}='{v}'")
PYEOF
    )"
else
    echo "[WARN] /data/options.json nicht gefunden — verwende Standardwerte."
fi

# ── Home-Assistant-API-Token (für Push) ─────────────────────────────────────
# s6-overlay stellt SUPERVISOR_TOKEN nicht jedem Prozess als Umgebungsvariable
# bereit — dann aus der Container-Umgebung von s6 nachladen.
if [ -z "${SUPERVISOR_TOKEN:-}" ] && [ -r /run/s6/container_environment/SUPERVISOR_TOKEN ]; then
    SUPERVISOR_TOKEN="$(cat /run/s6/container_environment/SUPERVISOR_TOKEN)"
    export SUPERVISOR_TOKEN
fi
if [ -n "${PUSH_NOTIFY_SERVICES:-}" ]; then
    if [ -n "${SUPERVISOR_TOKEN:-}" ]; then
        echo "[INFO] Push aktiv für: ${PUSH_NOTIFY_SERVICES}"
    else
        echo "[WARN] Push eingetragen, aber kein SUPERVISOR_TOKEN verfügbar — Push bleibt aus."
    fi
else
    echo "[INFO] Push aus (push_notify_services leer)."
fi

# Persistenter Datenbankpfad (addon_config → /config/ im Container)
export DB_PATH="/config/offers.db"

# ── Erststart-Logik ──────────────────────────────────────────────────────────
# wishlist.yaml aus dem Container (Repo-Snapshot) als initialer Seed
if [ ! -f /config/wishlist.yaml ]; then
    echo "[INFO] Erststart: kopiere Wishlist-Template nach /config/wishlist.yaml"
    cp /app/wishlist.yaml /config/wishlist.yaml
fi

# Wishlist in Datenbank importieren wenn DB noch nicht existiert
if [ ! -f "$DB_PATH" ]; then
    echo "[INFO] Erststart: importiere Wishlist in Datenbank..."
    cd /app && python3 scripts/migrate_wishlist.py
    echo "[INFO] Migration abgeschlossen."
fi

# ── Supervisord starten ──────────────────────────────────────────────────────
# exec ersetzt diese Shell — supervisord erbt alle exportierten Umgebungsvariablen
echo "[INFO] Starte Supervisord (Streamlit-Dashboard + Scraper-Scheduler)..."
exec /usr/bin/supervisord -c /etc/supervisor/conf.d/supervisord.conf
