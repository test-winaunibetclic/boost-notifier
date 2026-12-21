#!/usr/bin/env python3
"""
Boost Notifier (version boucle pour GitHub Actions).
Reste actif pendant --duration minutes et scanne toutes les CHECK_EVERY_MINUTES.
"""

import argparse
import hashlib
import json
import os
import re
import time
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

# ------------------------- CONFIGURATION -------------------------
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "boosts-CHANGE-MOI")
CHECK_EVERY_MINUTES = float(os.environ.get("CHECK_EVERY_MINUTES", "2"))

# Pour surveiller une page en plus (ex : rubrique "Cotes boostées"), ajoute une ligne :
#     "Winamax cotes boostees": "https://...",
SITES = {
    "Winamax": "https://www.winamax.fr/paris-sportifs",
    "Betclic": "https://www.betclic.fr/",
    "Unibet":  "https://www.unibet.fr/sport",
}

KEYWORDS = re.compile(r"\b(boost|boosté|boostée|super\s*cote|cote\s*boost)", re.I)
IGNORE = re.compile(r"^(mes |super )?(cotes? )?(boost\w*|promotions?)$", re.I)
MIN_LEN, MAX_LEN = 15, 400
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


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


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
        log(f"[DEBUG] {title} : {text}")
        return
    try:
        requests.post(
            "https://ntfy.sh",
            json={"topic": NTFY_TOPIC, "title": title, "message": text[:300],
                  "click": url, "tags": ["rocket"]},
            timeout=15,
        )
    except requests.RequestException as e:
        log(f"Erreur d'envoi de notification : {e}")


def accept_cookies(page):
    for label in ("Tout accepter", "Accepter", "J'accepte", "Accepter et fermer"):
        try:
            page.get_by_role("button", name=re.compile(label, re.I)).first.click(timeout=1500)
            return
        except Exception:
            continue


def scan_site(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    accept_cookies(page)
    page.wait_for_timeout(4000)
    for _ in range(4):  # fait defiler la page pour charger les rubriques differees
        page.evaluate("window.scrollBy(0, document.body.scrollHeight / 3)")
        page.wait_for_timeout(1200)
    texts = page.evaluate(JS_EXTRACT, KEYWORDS.pattern)
    return [t for t in texts if MIN_LEN <= len(t) <= MAX_LEN and not IGNORE.match(t)]


def run_once(browser, seen, debug=False):
    for name, url in SITES.items():
        context = browser.new_context(locale="fr-FR", user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"))
        page = context.new_page()
        try:
            found = scan_site(page, url)
            new = 0
            for text in found:
                key = hashlib.sha1(f"{name}:{text}".encode()).hexdigest()
                if key not in seen:
                    seen.add(key)
                    new += 1
                    notify(name, text, url, debug)
            log(f"{name} : page chargee, {len(found)} boost(s) vu(s), {new} nouveau(x)")
        except Exception as e:
            log(f"{name} : erreur ({str(e)[:120]})")
        finally:
            context.close()
    save_seen(seen)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="un seul passage")
    ap.add_argument("--debug", action="store_true", help="n'envoie pas de notif")
    ap.add_argument("--duration", type=float, default=0,
                    help="duree de la boucle en minutes (0 = infini)")
    args = ap.parse_args()

    seen = load_seen() if not args.debug else set()
    deadline = time.time() + args.duration * 60 if args.duration else None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.debug)
        while True:
            start = time.time()
            try:
                run_once(browser, seen, args.debug)
            except Exception as e:
                log(f"Erreur pendant le scan : {e}")
            if args.once or args.debug:
                break
            wait = CHECK_EVERY_MINUTES * 60 - (time.time() - start)
            if deadline and time.time() + max(wait, 0) >= deadline:
                break
            time.sleep(max(wait, 5))
        browser.close()
    log("Fin du passage.")


if __name__ == "__main__":
    main()
