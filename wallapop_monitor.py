#!/usr/bin/env python3
"""
Wallapop New Listings Monitor

Monitors Wallapop for new listings matching a search query and sends
notifications via Telegram.

Setup:
1. Create a Telegram bot via @BotFather and get your bot token
2. Get your chat ID by messaging @userinfobot
3. Set environment variables or edit the config below
4. Run: python wallapop_monitor.py "search query"

For continuous monitoring, set up a cron job:
    */5 * * * * cd /path/to/script && ./venv/bin/python wallapop_monitor.py --url "https://es.wallapop.com/search?..."
"""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlencode, urlparse, parse_qs

import requests
from playwright.sync_api import sync_playwright

# Configuration
CONFIG = {
    "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
    "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),
    "data_dir": Path(__file__).parent / "wallapop_data",
}

WALLAPOP_BASE_URL = "https://es.wallapop.com"


def build_search_url(
    keywords: str,
    latitude: float = 41.3768,
    longitude: float = 2.1669,
    category_id: str | None = None,
    min_price: int | None = None,
    max_price: int | None = None,
) -> str:
    """Build a Wallapop search URL from parameters."""
    params = {
        "keywords": keywords,
        "latitude": latitude,
        "longitude": longitude,
        "order_by": "newest",
    }
    if category_id:
        params["category_id"] = category_id
    if min_price is not None:
        params["min_sale_price"] = min_price
    if max_price is not None:
        params["max_sale_price"] = max_price

    return f"{WALLAPOP_BASE_URL}/search?{urlencode(params)}"


def search_wallapop(url: str) -> list[dict]:
    """Search Wallapop using Playwright to render the page."""
    items = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            locale="es-ES",
        )
        page = context.new_page()

        try:
            # Navigate to search page
            page.goto(url, wait_until="networkidle", timeout=30000)

            # Wait for items to load
            page.wait_for_selector("a[href*='/item/']", timeout=15000)

            # Extract item data from the page
            item_elements = page.query_selector_all("a[href*='/item/']")

            seen_ids = set()
            for element in item_elements:
                try:
                    href = element.get_attribute("href") or ""
                    # Extract item ID from URL
                    match = re.search(r"/item/([^/\?]+)", href)
                    if not match:
                        continue

                    item_id = match.group(1)
                    if item_id in seen_ids:
                        continue
                    seen_ids.add(item_id)

                    # Get the parent card element for more details
                    card = element
                    card_text = card.inner_text()
                    card_html = card.evaluate("el => el.outerHTML")

                    # Skip reserved or sold items (check both text and HTML)
                    if re.search(r"reserv|sold|vendido", card_text + card_html, re.IGNORECASE):
                        continue

                    # Parse card text: optional "1 / 5" + price + title (last line)
                    lines = [l.strip() for l in card_text.split('\n') if l.strip()]

                    # Title is the last line
                    title = lines[-1] if lines else "Unknown"

                    # Price from text
                    price = "N/A"
                    price_match = re.search(r"(\d+(?:[.,]\d+)?)\s*€", card_text)
                    if price_match:
                        price = f"{price_match.group(1)} €"

                    items.append({
                        "id": item_id,
                        "title": title.strip(),
                        "price": price.strip(),
                        "url": f"{WALLAPOP_BASE_URL}/item/{item_id}",
                    })

                except Exception:
                    continue

        except Exception as e:
            print(f"Error fetching page: {e}")
        finally:
            browser.close()

    return items


def get_seen_ids(query_hash: str) -> set[str]:
    """Load previously seen item IDs."""
    data_file = CONFIG["data_dir"] / f"{query_hash}.json"
    if data_file.exists():
        try:
            with open(data_file) as f:
                return set(json.load(f))
        except (json.JSONDecodeError, IOError):
            return set()
    return set()


def save_seen_ids(query_hash: str, ids: set[str]) -> None:
    """Save seen item IDs."""
    CONFIG["data_dir"].mkdir(parents=True, exist_ok=True)
    data_file = CONFIG["data_dir"] / f"{query_hash}.json"
    with open(data_file, "w") as f:
        json.dump(list(ids), f)


def get_query_hash(url: str) -> str:
    """Generate a hash for the search URL to use as filename."""
    # Parse URL and extract search parameters
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    # Create a stable key from keywords and filters
    key_parts = []
    for k in sorted(params.keys()):
        if k not in ["saved_search_id"]:  # Ignore non-search params
            key_parts.append(f"{k}={','.join(sorted(params[k]))}")
    key = "&".join(key_parts)
    return hashlib.md5(key.encode()).hexdigest()[:12]


def send_telegram_notification(items: list[dict], search_desc: str) -> bool:
    """Send Telegram notification about new items."""
    bot_token = CONFIG["telegram_bot_token"]
    chat_id = CONFIG["telegram_chat_id"]

    if not bot_token or not chat_id:
        return False

    # Build messages, splitting if needed (Telegram limit is 4096 chars)
    header = f"🔔 *{len(items)} new Wallapop listing(s)*\n_{search_desc}_\n\n"
    messages = []
    current_msg = header

    for item in items:
        title = item["title"].replace("*", "").replace("_", "").replace("[", "").replace("]", "")
        line = f"• *{title}*\n  💰 {item['price']}\n  🔗 {item['url']}\n\n"

        if len(current_msg) + len(line) > 4000:
            messages.append(current_msg)
            current_msg = line
        else:
            current_msg += line

    if current_msg:
        messages.append(current_msg)

    try:
        for msg in messages:
            response = requests.post(
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": msg,
                    "parse_mode": "Markdown",
                    "disable_web_page_preview": True,
                },
                timeout=30,
            )
            response.raise_for_status()
        return True
    except requests.RequestException as e:
        print(f"Error sending Telegram notification: {e}")
        return False


def monitor(url: str, notify: bool = True, verbose: bool = False) -> list[dict]:
    """Monitor Wallapop for new listings."""
    if verbose:
        print(f"Searching: {url}")

    items = search_wallapop(url)

    if verbose:
        print(f"Found {len(items)} total listings")

    # Get search description from URL
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    search_desc = params.get("keywords", ["search"])[0]

    # Get previously seen IDs
    query_hash = get_query_hash(url)
    seen_ids = get_seen_ids(query_hash)

    # Find new items
    new_items = [item for item in items if item["id"] not in seen_ids]

    if verbose:
        print(f"Found {len(new_items)} new listings")

    # Update seen IDs
    current_ids = {item["id"] for item in items}
    save_seen_ids(query_hash, seen_ids | current_ids)

    # Send notification
    if new_items and notify:
        if CONFIG["telegram_bot_token"] and CONFIG["telegram_chat_id"]:
            send_telegram_notification(new_items, search_desc)
        else:
            print("\n⚠️  Telegram not configured. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID\n")
            print("New listings found:")
            for item in new_items:
                print(f"  - {item['title']} - {item['price']}")
                print(f"    {item['url']}")

    return new_items


def main():
    parser = argparse.ArgumentParser(
        description="Monitor Wallapop for new listings",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Using a Wallapop search URL directly (recommended):
  python wallapop_monitor.py --url "https://es.wallapop.com/search?keywords=steam+deck&..."

  # Using keywords and options:
  python wallapop_monitor.py "steam deck oled" --max-price 400 --category 24200

Environment variables:
  TELEGRAM_BOT_TOKEN  - Your Telegram bot token from @BotFather
  TELEGRAM_CHAT_ID    - Your Telegram chat ID from @userinfobot
        """,
    )
    parser.add_argument("query", nargs="?", help="Search query (or use --url)")
    parser.add_argument("--url", help="Full Wallapop search URL")
    parser.add_argument("--latitude", type=float, default=41.3768)
    parser.add_argument("--longitude", type=float, default=2.1669)
    parser.add_argument("--category", dest="category_id")
    parser.add_argument("--min-price", type=int)
    parser.add_argument("--max-price", type=int)
    parser.add_argument("--no-notify", action="store_true", help="Don't send notifications")
    parser.add_argument("--verbose", "-v", action="store_true")
    parser.add_argument("--reset", action="store_true", help="Reset seen items")

    args = parser.parse_args()

    # Determine search URL
    if args.url:
        url = args.url
    elif args.query:
        url = build_search_url(
            keywords=args.query,
            latitude=args.latitude,
            longitude=args.longitude,
            category_id=args.category_id,
            min_price=args.min_price,
            max_price=args.max_price,
        )
    else:
        parser.error("Either query or --url is required")

    # Reset if requested
    if args.reset:
        query_hash = get_query_hash(url)
        data_file = CONFIG["data_dir"] / f"{query_hash}.json"
        if data_file.exists():
            data_file.unlink()
            print("Reset seen items")

    # Run monitor
    new_items = monitor(url, notify=not args.no_notify, verbose=args.verbose)

    if new_items:
        print(f"\n✅ Found {len(new_items)} new listing(s)")
    elif args.verbose:
        print("No new listings found")


if __name__ == "__main__":
    main()
