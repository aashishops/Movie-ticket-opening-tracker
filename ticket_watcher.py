import time
import json
import hashlib
import os
import requests
import cloudscraper
from bs4 import BeautifulSoup
from telegram import Bot
from telegram.error import TelegramError
from datetime import datetime

def log(msg):
    """Print with timestamp."""
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}")


# ------------------ Load Config ------------------
CONFIG_FILE = "config.json"
with open(CONFIG_FILE, "r", encoding="utf-8") as f:
    config = json.load(f)

URLS = config["urls"]
if "${TELEGRAM_TOKEN}" in config["telegram_token"]:
    config["telegram_token"] = os.environ["TELEGRAM_TOKEN"]

if "${TELEGRAM_CHAT_IDS}" in config["chat_ids"]:
    config["chat_id"] = os.environ["TELEGRAM_CHAT_ID"]

CHECK_INTERVAL = config["check_interval_minutes"] * 60
TELEGRAM_TOKEN = config["telegram_token"]
CHAT_ID = config["chat_id"]
KEYWORDS_AVAILABLE = [kw.lower() for kw in config["keywords_available"]]
KEYWORDS_COMING_SOON = [kw.lower() for kw in config["keywords_coming_soon"]]

STATE_FILE = "last_state.json"
bot = Bot(token=TELEGRAM_TOKEN)

# Browser-like headers
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/138.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9"
}

# Cloudscraper for BookMyShow
scraper = cloudscraper.create_scraper()

# ------------------ Load Last State ------------------
if os.path.exists(STATE_FILE):
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        last_state = json.load(f)
else:
    last_state = {}

# ------------------ Utility Functions ------------------
def get_page_hash(content):
    """Return SHA256 hash of the content for state tracking."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()

def fetch_url(url):
    """Fetch HTML content with retries, blocking BookMyShow date redirection."""
    for attempt in range(3):
        try:
            if "bookmyshow.com" in url:
                # Disable redirects to detect date change
                resp = scraper.get(url, headers=HEADERS, timeout=10, allow_redirects=False)
                if 300 <= resp.status_code < 400:
                    # Redirect detected → treat as Coming Soon
                    print("[INFO] BookMyShow redirected to another date — target date not live yet.")
                    return None, url
            else:
                resp = requests.get(url, headers=HEADERS, timeout=10)
            resp.raise_for_status()
            return resp.text, url
        except requests.RequestException as e:
            print(f"[ERROR] Fetch failed ({url}): {e} (attempt {attempt+1})")
            time.sleep(2)
    return None, None


def check_booking_status(html):
    """Return True if available, False if coming soon, None if unknown."""
    soup = BeautifulSoup(html, "html.parser")
    text_content = soup.get_text(separator=" ").lower()

    if any(keyword in text_content for keyword in KEYWORDS_AVAILABLE):
        return True
    if any(keyword in text_content for keyword in KEYWORDS_COMING_SOON):
        return False
    return None

def send_telegram_message(message):
    """Send Telegram message."""
    try:
        bot.send_message(chat_id=CHAT_ID, text=message, disable_web_page_preview=False)
        print(f"[INFO] Telegram notification sent: {message}")
    except TelegramError as e:
        print(f"[ERROR] Telegram send failed: {e}")

def save_state():
    """Persist last_state to file."""
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(last_state, f, indent=4)

# ------------------ Main Loop ------------------
print(f"[INFO] Ticket watcher started. Checking every {CHECK_INTERVAL//60} minutes...")

while True:
    for url in URLS:
        log(f"[INFO] Checking: {url}")
        html, final_url = fetch_url(url)
        if not html:
            continue

        page_hash = get_page_hash(html)
        prev_hash = last_state.get(url, {}).get("hash")
        prev_status = last_state.get(url, {}).get("status")
        prev_final_url = last_state.get(url, {}).get("final_url")

        status = check_booking_status(html)

        # Detect changes in hash OR final URL (for BookMyShow date redirection)
        if prev_hash != page_hash or final_url != prev_final_url:
            if status is True and prev_status != True:
                send_telegram_message(f"🎟️ Bookings OPEN!\n{final_url}")
            elif status is False:
                print("[INFO] Still Coming Soon.")
            elif final_url != prev_final_url:
                send_telegram_message(f"🎟️ BookMyShow date changed (might be live)!\n{final_url}")
            else:
                print("[INFO] Status unclear, but page changed.")

            # Update state
            last_state[url] = {"hash": page_hash, "status": status, "final_url": final_url}
            save_state()
        else:
            print("[INFO] No change detected.")

    time.sleep(CHECK_INTERVAL)
