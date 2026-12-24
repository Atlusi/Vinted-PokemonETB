"""
Vinted ETB Bot: watches Vinted for Pokémon Elite Trainer Box listings.

Runs locally on macOS (launchd) and sends a Discord webhook alert for each
new listing that matches a search defined in config.json.
"""

import time
import json
import sqlite3
import logging
import random
import re
import unicodedata
import sys
import requests
from vinted_scraper import VintedWrapper
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

# ─── Configuration du logging ───────────────────────────────────────────────
log = logging.getLogger("vinted_bot")

LOG_MAX_BYTES = 5 * 1024 * 1024  # rotate each log file at 5 MB...
LOG_BACKUP_COUNT = 3             # ...and keep 3 old files (bot.log.1 to bot.log.3)

def setup_logging(debug: bool = False):
    """
    bot.log       : INFO and above (DEBUG too with --debug: one line per listing).
    bot_error.log : WARNING and above only.
    Console       : only when run by hand in a terminal. Under launchd, stderr is
                    not a terminal, so no line is written twice.
    """
    def rotating(path: str) -> RotatingFileHandler:
        return RotatingFileHandler(path, maxBytes=LOG_MAX_BYTES,
                                   backupCount=LOG_BACKUP_COUNT, encoding="utf-8")

    errors = rotating("bot_error.log")
    errors.setLevel(logging.WARNING)
    handlers = [rotating("bot.log"), errors]
    if sys.stderr.isatty():
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True,
                        format="%(asctime)s [%(levelname)s] %(message)s")
    log.setLevel(logging.DEBUG if debug else logging.INFO)

    # httpx/urllib3 log every request URL (the Discord one contains the webhook token),
    # and vinted_scraper logs its cookies at DEBUG: keep them at WARNING / INFO.
    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # An uncaught exception goes to bot_error.log instead of being lost on stderr.
    sys.excepthook = lambda *exc_info: log.critical("Erreur non gérée, arrêt du bot",
                                                    exc_info=exc_info)

# ─── Constantes ─────────────────────────────────────────────────────────────
CONFIG_FILE  = Path("config.json")
DB_FILE      = Path("seen.db")
SCAN_INTERVAL = 67  # secondes entre chaque scan
DISCORD_MAX_ATTEMPTS = 3  # 1 envoi + 2 nouveaux essais si Discord répond 429
SESSION_BACKOFF_START = 60       # seconds; doubles after each failed session attempt
SESSION_BACKOFF_MAX = 30 * 60    # never wait more than 30 minutes between attempts
SESSION_REFRESH_CYCLES = 5       # proactive session refresh every N scan cycles

# Mots à exclure dans le titre (langue / type de produit)
EXCLUDED_WORDS = [
    # Langues étrangères
    # Matched as whole words (see contains_word): "jap" no longer catches "japon",
    # so the variants are listed explicitly.
    "jap", "japon", "japan", "japonais", "japonaise", "japanese",
    "english", "anglais", "eng",
    "ingles", "lote", "promocional", "espanol", "italiano",
    "thai", "korean",
    # Mauvais produits
    "figurine", "peluche", "poster", "manga", "funko", "diorama",
    "sleeve", "classeur", "binder", "display", "bulk",
]

# Pays autorisés (codes Vinted)
ALLOWED_COUNTRIES = ["FR", "BE"]

# Vinted a migré son site vers une nouvelle architecture (Next.js) en 09/2026 :
# l'ancien endpoint "www.vinted.fr/api/v2/catalog/items" a été supprimé et
# remplacé par "api.vinted.fr/svc-catalogue/items" (nouveaux headers/cookies
# requis). On délègue tout ça à la lib vinted_scraper, maintenue à jour.
VINTED_BASE_URL = "https://www.vinted.fr"

# ─── Base de données SQLite ─────────────────────────────────────────────────
# Schema history (stored in PRAGMA user_version):
#   0: seen_items(item_id, seen_at), one table shared by every search
#   1: listings(search_keyword, item_id, ...), one row per (search, listing)
SCHEMA_VERSION = 1

@contextmanager
def db():
    """Open seen.db; commit on success, roll back on error, always close."""
    conn = sqlite3.connect(DB_FILE)
    try:
        with conn:
            yield conn
    finally:
        conn.close()

def init_db(keywords: list[str]):
    """Create the schema, or migrate an existing seen.db to SCHEMA_VERSION."""
    with db() as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version >= SCHEMA_VERSION:
            return
        has_v0 = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='seen_items'"
        ).fetchone() is not None
        if has_v0:
            backup = DB_FILE.with_suffix(".db.bak")
            with closing(sqlite3.connect(backup)) as dst:
                conn.backup(dst)
            log.info(f"Sauvegarde de la base avant migration : {backup}")

        conn.execute("BEGIN")  # explicit: makes the CREATE/ALTER part of the transaction
        conn.execute("""
            CREATE TABLE listings (
                search_keyword TEXT    NOT NULL,
                item_id        TEXT    NOT NULL,
                last_price     REAL,
                alerted        INTEGER NOT NULL DEFAULT 0,
                first_seen     TEXT    NOT NULL,
                last_seen      TEXT    NOT NULL,
                PRIMARY KEY (search_keyword, item_id)
            )
        """)
        if has_v0:
            # v0 did not record whether an alert was sent or the price. Mark every
            # old listing as alerted for every current search, so nothing is re-sent.
            for keyword in set(keywords):
                conn.execute("""
                    INSERT INTO listings
                    SELECT ?, item_id, NULL, 1, seen_at, seen_at FROM seen_items
                """, (keyword,))
            conn.execute("ALTER TABLE seen_items RENAME TO seen_items_v0")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    if has_v0:
        log.info(f"Base migrée vers la version {SCHEMA_VERSION}")

def get_listing(keyword: str, item_id: str) -> tuple[bool, float | None] | None:
    """Return (alerted, last_price) for this search and listing, or None if never seen."""
    with db() as conn:
        row = conn.execute(
            "SELECT alerted, last_price FROM listings WHERE search_keyword = ? AND item_id = ?",
            (keyword, item_id),
        ).fetchone()
    return (bool(row[0]), row[1]) if row else None

def record_listing(keyword: str, item_id: str, price: float, alerted: bool):
    """Insert or update a listing. Once alerted, a listing stays alerted."""
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        conn.execute("""
            INSERT INTO listings (search_keyword, item_id, last_price, alerted, first_seen, last_seen)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (search_keyword, item_id) DO UPDATE SET
                last_price = excluded.last_price,
                last_seen  = excluded.last_seen,
                alerted    = MAX(alerted, excluded.alerted)
        """, (keyword, item_id, price, int(alerted), now, now))

# ─── Chargement de la config ────────────────────────────────────────────────
def load_config() -> dict:
    """Charge et valide config.json."""
    if not CONFIG_FILE.exists():
        log.error("config.json introuvable ! Crée-le d'abord.")
        raise SystemExit(1)
    with open(CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)

# ─── Session Vinted ─────────────────────────────────────────────────────────
def open_vinted_session(wrapper: VintedWrapper | None = None) -> VintedWrapper:
    """
    Create the vinted_scraper wrapper (wrapper=None) or refresh its session.

    vinted_scraper raises RuntimeError when Vinted refuses the session (e.g.
    HTTP 403 from the anti-bot protection). Instead of crashing (and being
    restarted in a loop by launchd), wait 1, 2, 4... minutes, capped at
    SESSION_BACKOFF_MAX, and try again. Blocks until a session is open.
    """
    delay = SESSION_BACKOFF_START
    while True:
        try:
            if wrapper is None:
                wrapper = VintedWrapper(VINTED_BASE_URL)  # fetches a session itself
            else:
                wrapper.refresh_session()
            log.info("✅ Session Vinted prête")
            return wrapper
        except RuntimeError as e:
            log.warning(f"Session Vinted refusée ({e}). Nouvel essai dans {delay // 60} min")
            time.sleep(delay)
            delay = min(delay * 2, SESSION_BACKOFF_MAX)

# ─── Appel à l'API Vinted ───────────────────────────────────────────────────
def fetch_items(wrapper: VintedWrapper, keyword: str, min_price: float, max_price: float) -> list:
    """Interroge l'API Vinted et retourne la liste brute des annonces."""
    params = {
        "search_text": keyword,
        "price_from":  min_price,
        "price_to":    max_price,
        "order":       "newest_first",
        "per_page":    "50",
    }
    try:
        data = wrapper.search(params)
        return data.get("items", [])
    except Exception as e:
        log.warning(f"Erreur réseau Vinted ({keyword}) : {e}")
        return []

# ─── Extraction du prix ─────────────────────────────────────────────────────
def extract_price(item: dict) -> float:
    """
    Vinted retourne le prix sous forme de dict : {"amount": "65.00", "currency_code": "EUR"}
    Cette fonction extrait toujours un float, quelle que soit la structure.
    """
    raw = item.get("price", 0)
    if isinstance(raw, dict):
        return float(raw.get("amount", 0))
    return float(raw)

# ─── Filtres ────────────────────────────────────────────────────────────────
def normalize(text: str) -> str:
    """Lowercase, strip accents and collapse spaces: "  Pokémon  ETB" -> "pokemon etb"."""
    decomposed = unicodedata.normalize("NFKD", text)  # "é" -> "e" + combining accent
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(without_accents.casefold().split())

def contains_word(text: str, phrase: str) -> bool:
    """
    True if `phrase` appears in `text` as whole word(s), ignoring case and accents.
    A trailing plural "s" is accepted: "figurine" also matches "figurines".
    Substrings do not match: "eng" does not match "rangement" or "challenge".
    """
    pattern = rf"\b{re.escape(normalize(phrase))}s?\b"
    return re.search(pattern, normalize(text)) is not None

def passes_filters(item: dict, min_price: float, max_price: float, required_keywords: list = None) -> bool:
    """
    Applique tous les filtres sur une annonce.
    Retourne True uniquement si l'annonce passe TOUS les filtres.
    """
    title   = item.get("title", "")
    price   = extract_price(item)
    log.debug(f"   🔎 {price:.2f}€ — {title}")

    # 1. "ETB" doit être dans le titre
    if not contains_word(title, "etb"):
        log.debug(f"      ❌ Rejeté : ETB absent du titre")
        return False

    # 2. Fourchette de prix
    if not (min_price <= price <= max_price):
        log.debug(f"      ❌ Rejeté : prix {price:.2f}€ hors fourchette [{min_price}€-{max_price}€]")
        return False

    # 3. Au moins un mot-clé obligatoire doit être dans le titre
    if required_keywords:
        if not any(contains_word(title, kw) for kw in required_keywords):
            log.debug(f"      ❌ Rejeté : aucun mot-clé obligatoire trouvé {required_keywords}")
            return False

    # 4. Aucun mot exclu dans le titre (langue étrangère / mauvais produit)
    for word in EXCLUDED_WORDS:
        if contains_word(title, word):
            log.debug(f"      ❌ Rejeté : mot exclu '{word}'")
            return False

    log.debug(f"      ✅ Passe tous les filtres !")
    return True

# ─── Envoi Discord ──────────────────────────────────────────────────────────
def send_discord_alert(item: dict, webhook_url: str) -> bool:
    """Send a Discord embed for the listing. Return True only if Discord accepted it."""
    title    = item.get("title", "Sans titre")
    price    = extract_price(item)
    url      = item.get("url", "")
    photo    = (item.get("photos") or [{}])[0].get("url", "")
    user     = item.get("user", {})
    username = user.get("login", "Inconnu")
    user_url = f"https://www.vinted.fr/member/{user.get('id', '')}"
    city     = item.get("city") or "Localisation inconnue"

    # Couleur de l'embed selon le prix
    color = 0x2ECC71 if price <= 55 else 0xE67E22  # vert ou orange

    embed = {
        "title":       f"🎴 {title}",
        "url":         url,
        "color":       color,
        "fields": [
            {"name": "💰 Prix",       "value": f"**{price:.2f} €**",          "inline": True},
            {"name": "📍 Ville",      "value": city,                           "inline": True},
            {"name": "👤 Vendeur",    "value": f"[{username}]({user_url})",   "inline": True},
        ],
        "footer":      {"text": "Vinted ETB Bot"},
        "timestamp":   datetime.now(timezone.utc).isoformat(),
    }

    # Ajout de l'image si disponible
    if photo:
        embed["image"] = {"url": photo}

    payload = {"embeds": [embed]}

    # Never log the exception text or the URL: both contain the webhook token.
    for attempt in range(1, DISCORD_MAX_ATTEMPTS + 1):
        try:
            resp = requests.post(webhook_url, json=payload, timeout=10)
        except requests.RequestException as e:
            log.error(f"Erreur réseau webhook Discord ({type(e).__name__})")
            return False

        if resp.status_code == 429:
            wait = discord_retry_after(resp)
            log.warning(f"Discord rate limit (429), nouvel essai dans {wait:.1f}s "
                        f"({attempt}/{DISCORD_MAX_ATTEMPTS})")
            time.sleep(wait)
            continue

        if resp.ok:
            log.info(f"✅ Alerte envoyée : {title} — {price:.2f} €")
            return True

        log.error(f"Erreur webhook Discord : HTTP {resp.status_code}")
        return False

    log.error("Discord rate limit persistant, alerte reportée au prochain scan")
    return False

def discord_retry_after(resp) -> float:
    """Seconds to wait from a Discord 429 body ({"retry_after": 1.5, ...}), capped at 60."""
    try:
        return min(float(resp.json()["retry_after"]), 60.0)
    except (ValueError, KeyError, TypeError):
        return 5.0  # body is not Discord JSON (e.g. Cloudflare page)

# ─── Boucle principale --------------------------------------------
def main():
    log.info("=== Vinted ETB Bot démarré ===")
    config  = load_config()
    searches = config.get("searches", [])

    if not searches:
        log.error("Aucune recherche définie dans config.json !")
        return

    init_db([s.get("keyword", "") for s in searches])

    wrapper = open_vinted_session()

    session_counter = 0

    while True:
        # Proactive refresh every SESSION_REFRESH_CYCLES cycles, to avoid 401/403.
        # A cycle is not 60 s: it is the pause (52-82 s) plus every search (fetch +
        # 3-8 s delay + 1 s per alert), so 5 cycles is about 6 min or more.
        if session_counter % SESSION_REFRESH_CYCLES == 0 and session_counter > 0:
            wrapper = open_vinted_session(wrapper)
        session_counter += 1

        for search in searches:
            keyword     = search.get("keyword", "")
            min_price   = float(search.get("min_price", 30))
            max_price   = float(search.get("max_price", 85))
            webhook_url       = search.get("webhook_url", "")
            required_keywords = search.get("required_keywords", [])

            if not webhook_url or "..." in webhook_url:
                log.warning(f"Webhook manquant ou non configuré pour : {keyword}")
                continue

            log.debug(f"🔍 Scan : {keyword} ({min_price}€ – {max_price}€)")
            items = fetch_items(wrapper, keyword, min_price, max_price)

            new_count = 0
            for item in items:
                item_id = str(item.get("id", ""))
                if not item_id:
                    continue
                price = extract_price(item)
                known = get_listing(keyword, item_id)
                # Skip listings already alerted, and rejected ones whose price has not
                # changed. A rejected listing is checked again when its price changes.
                if known and (known[0] or known[1] == price):
                    continue

                if not passes_filters(item, min_price, max_price, required_keywords):
                    record_listing(keyword, item_id, price, alerted=False)
                    continue

                # Record as alerted only after a successful send: a failed alert is
                # retried at the next scan.
                if send_discord_alert(item, webhook_url):
                    record_listing(keyword, item_id, price, alerted=True)
                    new_count += 1
                time.sleep(1)  # petit délai entre les envois

            log.info(f"🔍 {keyword} : {len(items)} annonces récupérées, {new_count} alertes envoyées")
            time.sleep(random.uniform(3, 8))  # délai aléatoire entre chaque recherche

        jitter = random.uniform(-15, 15)
        pause = max(30, SCAN_INTERVAL + jitter)
        log.debug(f"⏳ Pause de {pause:.0f}s...\n")
        time.sleep(pause)

if __name__ == "__main__":
    setup_logging(debug="--debug" in sys.argv)
    try:
        main()
    except KeyboardInterrupt:
        log.info("Bot arrêté manuellement.")
