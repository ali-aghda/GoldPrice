import json
import os
import re
import time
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
            timeout=25,
        )
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict) and data.get("sources"):
            return data

    raw_sources = os.getenv("SOURCES_JSON", "[]")
    try:
        parsed_sources = json.loads(raw_sources or "[]")
    except Exception:
        parsed_sources = []

    return {
        "sources": parsed_sources if isinstance(parsed_sources, list) else [],
        "messageTemplate": os.getenv("MESSAGE_TEMPLATE", DEFAULT_TEMPLATE),
    }


def parse_number(text: str) -> float | None:
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    cleaned = re.sub(r"[^\d.]", "", text.translate(trans).replace(",", ""))
    if not cleaned or cleaned == ".":
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def detect_emoji(label: str, key: str, explicit_emoji: str = "") -> str:
    if explicit_emoji and explicit_emoji.strip():
        return explicit_emoji.strip()
    text = f"{label} {key}".lower()
    if any(w in text for w in ["usd", "dollar", "دلار"]):
        return "💵"
    if any(w in text for w in ["eur", "euro", "یورو"]):
        return "💶"
    if any(w in text for w in ["gbp", "pound", "پوند"]):
        return "💷"
    if any(w in text for w in ["aed", "dirham", "درهم"]):
        return "🇦🇪"
    if any(w in text for w in ["try", "lira", "لیر"]):
        return "🇹🇷"
    if any(w in text for w in ["btc", "بیت", "bitcoin"]):
        return "🪙"
    if any(w in text for w in ["usdt", "تتر", "crypto"]):
        return "💎"
    if any(w in text for w in ["gold", "18", "طلا"]):
        return "🥇"
    return "🔹"


def build_selector_candidates(selector: str) -> list[str]:
    candidates = []

    def add(s: str) -> None:
        s = " ".join(s.split()).strip()
        if s and s not in candidates:
            candidates.append(s)

    add(selector)

    no_trend = re.sub(
        r"\.(?:v4-up|v4-dn|v4-eq|v4-hl__s--[a-zA-Z0-9_-]+|up|dn|down)",
        "",
        selector,
    )
    add(no_trend)

    no_nth = re.sub(r":nth-of-type\(\d+\)", "", no_trend)
    add(no_nth)

    kpi_match = re.search(r"a\.v4-kpi:nth-of-type\((\d+)\)", selector)
    if kpi_match:
        idx = kpi_match.group(1)
        add(f"#v4-home section.v4-kpis a.v4-kpi:nth-of-type({idx}) span.v4-kpi__p")
        add(f"section.v4-kpis a.v4-kpi:nth-of-type({idx}) .v4-kpi__p")

    return candidates


def fetch_soup(url: str, cache: dict[str, BeautifulSoup]) -> BeautifulSoup:
    if url in cache:
        return cache[url]
    resp = requests.get(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9,fa;q=0.8",
        },
        timeout=25,
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    cache[url] = soup
    return soup


def extract_value(url: str, selector: str, divisor: float, cache: dict[str, BeautifulSoup]) -> tuple[str, float]:
    if not url or not selector:
        raise RuntimeError("Missing url or selector")

    soup = fetch_soup(url, cache)
    candidates = build_selector_candidates(selector)

    el = None
    for cand in candidates:
        try:
            found = soup.select_one(cand)
        except Exception:
            found = None
        if found:
            el = found
            break

    if not el:
        raise RuntimeError(f"Selector not found after fallbacks: {selector}")

    raw_text = " ".join(el.get_text(" ", strip=True).split())
    num_val = parse_number(raw_text)
    if num_val is None:
        raise RuntimeError(f"Invalid number: {raw_text}")

    safe_divisor = divisor if divisor and divisor > 0 else 1.0
    converted = num_val / safe_divisor
    formatted = f"{int(converted):,}" if converted.is_integer() else f"{converted:,.1f}"
    return formatted, converted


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


def trend_badge(key: str, current_val: float, history: dict[str, float]) -> str:
    if key not in history:
        return ""
    if current_val > history[key]:
        return " 🟢 ⬆️"
    if current_val < history[key]:
        return " 🔴 ⬇️"
    return " ⚫ ▬"


def send_telegram_message(text: str, retries: int = 4) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": text,
        "disable_web_page_preview": True,
    }
    last_exc = None
    for attempt in range(1, retries + 1):
        try:
            with requests.Session() as session:
                session.headers.update({"Connection": "close"})
                resp = session.post(url, json=payload, timeout=25)
                resp.raise_for_status()
                return
        except Exception as exc:
            last_exc = exc
            wait_sec = attempt * 2
            print(f"[WARN] Telegram send attempt {attempt}/{retries} failed: {exc}; retrying in {wait_sec}s...")
            time.sleep(wait_sec)
    raise last_exc


def main() -> None:
    cfg = fetch_remote_config()
    sources = cfg.get("sources") or []
    history = load_history()
    soup_cache: dict[str, BeautifulSoup] = {}

    blocks = []
    errors = []

    for idx, src in enumerate(sources):
        if not isinstance(src, dict) or src.get("enabled") is False:
            continue
        key = str(src.get("key") or f"item_{idx}")
        label = str(src.get("label") or key).strip()
        emoji = detect_emoji(label, key, str(src.get("emoji") or ""))
        separator = str(src.get("separator") or "").strip()
        url = str(src.get("url") or "").strip()
        selector = str(src.get("selector") or "").strip()
        divisor_raw = src.get("divisor", 10)
        try:
            divisor = float(divisor_raw)
        except Exception:
            divisor = 10.0

        try:
            formatted_val, numeric_val = extract_value(url, selector, divisor, soup_cache)
            badge = trend_badge(key, numeric_val, history)
            block = f"{emoji} {label} :\n{formatted_val}{badge}"
            if separator:
                block = f"{block}\n{separator}"
            blocks.append(block)
            history[key] = numeric_val
            print(f"[OK] {key} ({label}): {formatted_val} (divisor={divisor})")
        except Exception as exc:
            errors.append(f"{key}: {exc}")
            print(f"[ERROR] {key} ({label}): {exc}")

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

    send_telegram_message(message)

    if errors:
        print(f"[WARN] Completed with {len(errors)} source error(s): " + " | ".join(errors))


if __name__ == "__main__":
    main()
