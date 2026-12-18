import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from bs4 import BeautifulSoup
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
SOURCES_RAW = os.getenv("SOURCES_JSON", "[]")
TEMPLATE_RAW = os.getenv("MESSAGE_TEMPLATE", "")
SOURCE = os.getenv("TRIGGER_SOURCE", "manual")

HISTORY_PATH = Path("data/last_prices.json")
DEFAULT_TEMPLATE = "📊 گزارش لحظه‌ای بازار\n🕒 زمان: {{time}}\n\n{{items}}\n\nمنبع اجرا: {{source}}"


def parse_number(text: str) -> float | None:
    # تبدیل اعداد فارسی/عربی به لاتین
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    cleaned = text.translate(trans)
    cleaned = re.sub(r"[^\d.]", "", cleaned.replace(",", ""))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def extract_value(url: str, selector: str) -> tuple[str, float | None]:
    if not url or not selector:
        return "تنظیم نشده", None
    resp = requests.get(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0 Safari/537.36"},
        timeout=20,
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    el = soup.select_one(selector)
    if not el:
        return "یافت نشد", None
    raw_text = " ".join(el.get_text(" ", strip=True).split())
    return raw_text, parse_number(raw_text)


def load_history() -> dict[str, float]:
    if not HISTORY_PATH.exists():
        return {}
    try:
        return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_history(data: dict[str, float]) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def trend_indicator(key: str, current_num: float | None, history: dict[str, float]) -> str:
    if current_num is None:
        return "⚫ ▬"
    prev = history.get(key)
    if prev is None:
        return "⚫ ▬"
    if current_num > prev:
        return "🟢 ▲"
    if current_num < prev:
        return "🔴 ▼"
    return "⚫ ▬"


def main() -> None:
    try:
        sources = json.loads(SOURCES_RAW)
    except Exception:
        sources = []

    history = load_history()
    item_lines = []

    for src in sources:
        if src.get("enabled") is False:
            continue
        key = str(src.get("key") or src.get("label") or "item")
        label = str(src.get("label") or key)
        raw_text, num_val = extract_value(str(src.get("url") or ""), str(src.get("selector") or ""))
        badge = trend_indicator(key, num_val, history)
        item_lines.append(f"{badge} {label}: {raw_text}")
        if num_val is not None:
            history[key] = num_val

    save_history(history)

    iran_now = datetime.now(timezone(timedelta(hours=3, minutes=30))).strftime("%Y/%m/%d - %H:%M")
    tpl = TEMPLATE_RAW.strip() or DEFAULT_TEMPLATE
    message = (
        tpl.replace("{{time}}", iran_now)
        .replace("{{items}}", "\n".join(item_lines) if item_lines else "موردی یافت نشد")
        .replace("{{source}}", SOURCE)
    )

    resp = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        json={"chat_id": CHAT_ID, "text": message, "disable_web_page_preview": True},
        timeout=20,
    )
    resp.raise_for_status()


if __name__ == "__main__":
    main()
