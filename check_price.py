import json
import os
from datetime import datetime, timezone, timedelta
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
RAW_ITEMS = os.getenv("REQUESTED_ITEMS", '["gold_18k","sekeh_emami","nim_rob","usd"]')
SOURCE = os.getenv("TRIGGER_SOURCE", "manual")

LABELS = {
    "gold_18k": "طلای ۱۸ عیار",
    "sekeh_emami": "سکه امامی",
    "nim_rob": "نیم و ربع سکه",
    "usd": "دلار آزاد",
}


def parse_requested_items(raw: str) -> list[str]:
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            cleaned = [str(x) for x in parsed if str(x) in LABELS]
            if cleaned:
                return cleaned
    except Exception:
        pass
    return list(LABELS.keys())


def fetch_market_prices() -> dict[str, str]:
    """
    در این بخش منبع واقعی قیمت را جایگزین کنید.
    کلیدها باید با LABELS هم‌نام باشند.
    """
    # مثال جایگزین‌شونده با منبع/API واقعی شما
    return {
        "gold_18k": "نامشخص (منبع را متصل کنید)",
        "sekeh_emami": "نامشخص (منبع را متصل کنید)",
        "nim_rob": "نامشخص (منبع را متصل کنید)",
        "usd": "نامشخص (منبع را متصل کنید)",
    }


def build_message(items: list[str], prices: dict[str, str]) -> str:
    iran_now = datetime.now(timezone(timedelta(hours=3, minutes=30)))
    stamp = iran_now.strftime("%Y/%m/%d - %H:%M")

    lines = [
        "📊 گزارش قیمت بازار",
        f"🕒 زمان (ایران): {stamp}",
        f"⚙️ منبع درخواست: {SOURCE}",
        "",
    ]
    for key in items:
        label = LABELS[key]
        value = prices.get(key, "در دسترس نیست")
        lines.append(f"• {label}: {value}")

    return "\n".join(lines)


def send_telegram_message(text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": text,
            "disable_web_page_preview": True,
        },
        timeout=20,
    )
    resp.raise_for_status()


def main() -> None:
    items = parse_requested_items(RAW_ITEMS)
    prices = fetch_market_prices()
    message = build_message(items, prices)
    send_telegram_message(message)


if __name__ == "__main__":
    main()
