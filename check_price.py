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
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    cleaned = text.translate(trans)
    cleaned = re.sub(r"[^\d.]", "", cleaned.replace(",", ""))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def format_toman(num_val: float) -> str:
    # تبدیل ریال به تومان (یک صفر کمتر)
    toman_val = num_val / 10.0
    if toman_val.is_integer():
        return f"{int(toman_val):,}"
    return f"{toman_val:,.1f}"


def extract_value(url: str, selector: str) -> tuple[str, float | None]:
    if not url or not selector:
        return "تنظیم نشده", None

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9,fa;q=0.8",
    }
    resp = requests.get(url, headers=headers, timeout=25)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    el = soup.select_one(selector)

    # اگر کلاس وضعیت تغییر کند (مثلاً v4-hl__s--down)، تلاش مجدد با سلکتور عمومی‌تر
    if not el and "v4-hl__s--" in selector:
        fallback_selector = re.sub(r"\.v4-hl__s--[a-zA-Z0-9_-]+", "", selector)
        el = soup.select_one(fallback_selector)

    if not el:
        raise RuntimeError(f"Selector not found on {url}: {selector}")

    raw_text = " ".join(el.get_text(" ", strip=True).split())
    num_val = parse_number(raw_text)
    if num_val is None:
        raise RuntimeError(f"Could not parse number from '{raw_text}' ({url})")

    toman_val = num_val / 10.0
    return format_toman(num_val), toman_val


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


def trend_indicator(key: str, current_toman: float | None, history: dict[str, float]) -> str:
    if current_toman is None:
        return "⚫ ▬"
    prev = history.get(key)
    if prev is None:
        return "⚫ ▬"
    if current_toman > prev:
        return "🟢 ▲"
    if current_toman < prev:
        return "🔴 ▼"
    return "⚫ ▬"


def main() -> None:
    try:
        sources = json.loads(SOURCES_RAW)
    except Exception as exc:
        raise RuntimeError(f"Invalid SOURCES_JSON: {exc}") from exc

    history = load_history()
    item_lines = []
    errors = []

    for src in sources:
        if src.get("enabled") is False:
            continue
        key = str(src.get("key") or src.get("label") or "item")
        label = str(src.get("label") or key)
        url = str(src.get("url") or "").strip()
        selector = str(src.get("selector") or "").strip()

        try:
            toman_text, toman_val = extract_value(url, selector)
            badge = trend_indicator(key, toman_val, history)
            item_lines.append(f"{badge} {label}: {toman_text} تومان")
            if toman_val is not None:
                history[key] = toman_val
        except Exception as exc:
            errors.append(f"{key}: {exc}")
            print(f"[ERROR] {key}: {exc}")

    save_history(history)

    if not item_lines and errors:
        raise RuntimeError("All sources failed: " + " | ".join(errors))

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
