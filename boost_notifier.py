#!/usr/bin/env python3
"""
Boost Notifier : te prévient quand un boost apparaît sur Winamax, Betclic ou Unibet.

Installation :
    pip install playwright requests
    playwright install chromium

Notifications sur téléphone :
    1. Installe l'appli "ntfy" (iOS / Android)
    2. Abonne-toi à un topic secret (ex : boosts-jean-84921)
    3. Mets le même nom dans NTFY_TOPIC ci-dessous

Lancement :
    python boost_notifier.py            # tourne en boucle
    python boost_notifier.py --once     # un seul passage (pour cron)
    python boost_notifier.py --debug    # affiche ce qui est détecté, sans notifier
"""

import argparse
import hashlib
import os
import json
import re
import time
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

# ------------------------- CONFIGURATION -------------------------
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "boosts-CHANGE-MOI")  # lu depuis les Secrets GitHub
CHECK_EVERY_MINUTES = 5

# Pages à surveiller : ajuste les URLs vers les pages "Boosts" / "Promos" si besoin
SITES = {
    "Winamax": "https://www.winamax.fr/paris-sportifs",
    "Betclic": "https://www.betclic.fr/",
    "Unibet":  "https://www.unibet.fr/sport",
}

KEYWORDS = re.compile(r"\b(boost|boosté|boostée|super\s*cote|cote\s*boost)", re.I)
IGNORE = re.compile(r"^(boosts?|mes boosts?|promotions?)$", re.I)  # simples libellés de menu
MIN_LEN, MAX_LEN = 15, 400            # filtre le bruit (menus, gros blocs de page)
SEEN_FILE = Path("seen_boosts.json")
# ------------------------------------------------------------------

JS_EXTRACT = """
(pattern) => {
  const re = new RegExp(pattern, 'i');
  const out = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    if (!re.test(node.textContent)) continue;
    const el = node.parentElement;
    if (!el) continue;
    const card = el.closest('a, article, li, [class*="card"], [class*="event"]') || el.parentElement;
    const txt = (card.innerText || '').replace(/\\s+/g, ' ').trim();
    if (txt) out.add(txt);
  }
  return Array.from(out);
}
"""


def load_seen():
    try:
        return set(json.loads(SEEN_FILE.read_text()))
    except Exception:
        return set()


def save_seen(seen):
    SEEN_FILE.write_text(json.dumps(sorted(seen)))


def notify(site, text, url, debug=False):
    title = f"Boost {site}"
    if debug:
        print(f"[DEBUG] {title} : {text}")
        return
    try:
        requests.post(
            "https://ntfy.sh",
            json={"topic": NTFY_TOPIC, "title": title, "message": text[:300],
                  "click": url, "tags": ["rocket"]},
            timeout=15,
        )
    except requests.RequestException as e:
        print(f"Erreur d'envoi de notification : {e}")


def accept_cookies(page):
    for label in ("Tout accepter", "Accepter", "J'accepte", "Accepter et fermer"):
        try:
            page.get_by_role("button", name=re.compile(label, re.I)).first.click(timeout=1500)
            return
        except Exception:
            continue


def scan_site(page, name, url):
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    accept_cookies(page)
    page.wait_for_timeout(4000)  # laisse les sites (SPA) charger leurs contenus
    texts = page.evaluate(JS_EXTRACT, KEYWORDS.pattern)
    return [t for t in texts if MIN_LEN <= len(t) <= MAX_LEN and not IGNORE.match(t)]


def run_once(browser, seen, debug=False):
    for name, url in SITES.items():
        context = browser.new_context(locale="fr-FR", user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"))
        page = context.new_page()
        try:
            for text in scan_site(page, name, url):
                key = hashlib.sha1(f"{name}:{text}".encode()).hexdigest()
                if key not in seen:
                    seen.add(key)
                    notify(name, text, url, debug)
        except Exception as e:
            print(f"[{name}] erreur : {e}")
        finally:
            context.close()
    save_seen(seen)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    seen = load_seen() if not args.debug else set()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.debug)
        while True:
            print(time.strftime("%H:%M:%S"), "scan en cours...")
            run_once(browser, seen, args.debug)
            if args.once or args.debug:
                break
            time.sleep(CHECK_EVERY_MINUTES * 60)
        browser.close()


if __name__ == "__main__":
    main()
