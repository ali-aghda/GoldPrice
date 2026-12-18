import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from bs4 import BeautifulSoup
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
WORKER_CONFIG_URL = os.getenv("WORKER_CONFIG_URL", "").strip()
WORKER_ADMIN_KEY = os.getenv("WORKER_ADMIN_KEY", "").strip()
SOURCE = os.getenv("TRIGGER_SOURCE", "manual")

HISTORY_PATH = Path("data/last_prices.json")
DEFAULT_TEMPLATE = "🚨 گزارش تغییرات بازار طلا و ارز\n\n{{items}}"


def fetch_remote_config() -> dict:
    if WORKER_CONFIG_URL and WORKER_ADMIN_KEY:
        resp = requests.get(
            WORKER_CONFIG_URL,
            headers={"x-admin-key": WORKER_ADMIN_KEY},
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()

    raw_sources = os.getenv("SOURCES_JSON", "[]")
    return {
        "sources": json.loads(raw_sources or "[]"),
        "messageTemplate": os.getenv("MESSAGE_TEMPLATE", DEFAULT_TEMPLATE),
    }


def parse_number(text: str) -> float | None:
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    cleaned = re.sub(r"[^\d.]", "", text.translate(trans).replace(",", ""))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def extract_toman(url: str, selector: str) -> tuple[str, float | None]:
    if not url or not selector:
        return "تنظیم نشده", None

    resp = requests.get(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
        },
        timeout=25,
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    el = soup.select_one(selector)
    if not el and "v4-hl__s--" in selector:
        el = soup.select_one(re.sub(r"\.v4-hl__s--[a-zA-Z0-9_-]+", "", selector))
    if not el:
        raise RuntimeError(f"Selector not found: {selector}")

    raw_text = " ".join(el.get_text(" ", strip=True).split())
    num_val = parse_number(raw_text)
    if num_val is None:
        raise RuntimeError(f"Invalid number: {raw_text}")

    toman_val = num_val / 10.0
    toman_text = f"{int(toman_val):,}" if toman_val.is_integer() else f"{toman_val:,.1f}"
    return toman_text, toman_val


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


def trend_badge(key: str, current_val: float | None, history: dict[str, float]) -> str:
    if current_val is None or key not in history:
        return ""
    if current_val > history[key]:
        return " 🟢 ⬆️"
    if current_val < history[key]:
        return " 🔴 ⬇️"
    return " ⚫ ▬"


def item_emoji(label: str, key: str) -> str:
    text = f"{label} {key}".lower()
    if any(w in text for w in ["دلار", "usd", "dollar"]):
        return "💵"
    if any(w in text for w in ["یورو", "eur", "euro"]):
        return "💶"
    if any(w in text for w in ["پوند", "gbp", "pound"]):
        return "💷"
    if any(w in text for w in ["درهم", "aed", "dirham"]):
        return "🇦🇪"
    if any(w in text for w in ["لیر", "try", "lira"]):
        return "🇹🇷"
    if any(w in text for w in ["سکه", "sekeh", "coin"]):
        return "🪙"
    if any(w in text for w in ["تتر", "usdt", "بیت", "btc", "crypto"]):
        return "💎"
    if any(w in text for w in ["طلا", "gold", "۱۸", "18"]):
        return "🥇"
    return "🔹"


def main() -> None:
    cfg = fetch_remote_config()
    sources = cfg.get("sources") or []
    history = load_history()
    blocks = []
    errors = []

    for src in sources:
        if src.get("enabled") is False:
            continue
        key = str(src.get("key") or src.get("label") or "item")
        label = str(src.get("label") or key).strip()
        try:
            toman_text, toman_val = extract_toman(str(src.get("url") or ""), str(src.get("selector") or ""))
            emoji = item_emoji(label, key)
            badge = trend_badge(key, toman_val, history)
            blocks.append(f"{emoji} {label} :\n{toman_text}{badge}")
            if toman_val is not None:
                history[key] = toman_val
        except Exception as exc:
            errors.append(f"{key}: {exc}")
            print(f"[ERROR] {key}: {exc}")

    save_history(history)
    if not blocks and errors:
        raise RuntimeError("All sources failed: " + " | ".join(errors))

    iran_now = datetime.now(timezone(timedelta(hours=3, minutes=30))).strftime("%Y/%m/%d - %H:%M")
    tpl = (cfg.get("messageTemplate") or DEFAULT_TEMPLATE).strip()
    message = (
        tpl.replace("{{time}}", iran_now)
        .replace("{{items}}", "\n\n".join(blocks))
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
