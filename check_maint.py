import os
import re
import json
import hashlib
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

URL = "https://us.support.blizzard.com/en/help/article/000358479"
STATE_FILE = "state.json"

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
TELEGRAM_CHANNELCHAT_ID = os.environ.get("TELEGRAM_CHANNELCHAT_ID")
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL")

TZ_PT = ZoneInfo("America/Los_Angeles")
TZ_KST = ZoneInfo("Asia/Seoul")


def send_telegram(text: str):
    if not TELEGRAM_TOKEN:
        print("텔레그램 토큰이 없어 건너뜁니다.")
        return

    chat_ids = [cid for cid in [TELEGRAM_CHAT_ID, TELEGRAM_CHANNELCHAT_ID] if cid]
    if not chat_ids:
        print("텔레그램 Chat ID가 없어 건너뜁니다.")
        return

    api_url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    for chat_id in chat_ids:
        try:
            payload = {
                "chat_id": chat_id,
                "text": text,
                "disable_web_page_preview": True,
            }
            resp = requests.post(api_url, json=payload, timeout=15)
            resp.raise_for_status()
            print(f"텔레그램 전송 성공 ({chat_id})")
        except Exception as e:
            print(f"텔레그램 전송 실패 ({chat_id}): {e}")


def send_discord(text: str):
    if not DISCORD_WEBHOOK_URL:
        print("디스코드 웹훅 URL이 없어 건너뜁니다.")
        return
    try:
        resp = requests.post(DISCORD_WEBHOOK_URL, json={"content": text}, timeout=15)
        resp.raise_for_status()
        print("디스코드 전송 성공")
    except Exception as e:
        print(f"디스코드 전송 실패: {e}")


def convert_pt_to_kst(text: str) -> str:
    m = re.search(r"(\d{1,2}/\d{1,2}/\d{4}),?\s*(\d{1,2}:\d{2}\s*[APap][Mm])", text)
    if not m:
        return text

    date_part, time_part = m.groups()
    time_part = re.sub(r"\s+", "", time_part).upper()

    try:
        dt_pt = datetime.strptime(f"{date_part} {time_part}", "%m/%d/%Y %I:%M%p").replace(tzinfo=TZ_PT)
        dt_kst = dt_pt.astimezone(TZ_KST)
        weekdays = ["월", "화", "수", "목", "금", "토", "일"]
        wd = weekdays[dt_kst.weekday()]
        return f"{dt_kst.strftime('%Y-%m-%d')} ({wd}) {dt_kst.strftime('%H:%M')} KST"
    except ValueError:
        return text


def fetch_midnight_maintenance():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(locale="en-US")
        page.goto(URL, wait_until="networkidle", timeout=60000)
        try:
            page.wait_for_selector("table", timeout=10000)
        except Exception:
            pass
        html = page.content()
        browser.close()

    soup = BeautifulSoup(html, "html.parser")
    results = []

    for table in soup.find_all("table"):
        headers_row = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
        for tr in table.find_all("tr"):
            cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if not cols:
                continue

            row_text = " ".join(cols)
            row_text_lower = row_text.lower()

            if "midnight" not in row_text_lower:
                continue

            if not re.search(r"\d{1,2}:\d{2}\s*[APap][Mm]", row_text):
                continue

            results.append({
                "columns": headers_row,
                "raw": cols,
            })

    return results


def format_message(items) -> str:
    lines = ["🔔 [북미 와우 미드나잇 점검 일정 업데이트]", ""]
    for idx, item in enumerate(items, 1):
        cols = item["raw"]
        if len(items) > 1:
            lines.append(f"■ 점검일정 {idx}")
        else:
            lines.append("■ 점검일정")
        for i, val in enumerate(cols):
            if not val.strip():
                continue
            col_name = (
                item["columns"][i].upper()
                if i < len(item["columns"]) and item["columns"][i]
                else f"COL{i+1}"
            )
            if any(k in col_name.lower() for k in ["start", "end", "time", "date"]):
                kst_val = convert_pt_to_kst(val)
                if kst_val != val:
                    lines.append(f"- {col_name}: {kst_val} (북미: {val})")
                else:
                    lines.append(f"- {col_name}: {val}")
            else:
                lines.append(f"- {col_name}: {val}")
        lines.append("")

    lines.append(f"🔗 원문: {URL}")
    return "\n".join(lines)


def main():
    items = fetch_midnight_maintenance()

    current_data = json.dumps(items, ensure_ascii=False, sort_keys=True)
    current_hash = hashlib.sha256(current_data.encode("utf-8")).hexdigest()

    prev_hash = None
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            try:
                prev_hash = json.load(f).get("hash")
            except json.JSONDecodeError:
                prev_hash = None

    if current_hash == prev_hash:
        print("변경 사항 없음. 알림을 보내지 않습니다.")
        return

    if items:
        msg = format_message(items)
    else:
        msg = f"ℹ️ [북미 와우 미드나잇]\n현재 예정된 점검 일정이 없습니다.\n\n🔗 원문: {URL}"

    send_telegram(msg)
    send_discord(msg)

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "hash": current_hash,
                "updated_at_kst": datetime.now(TZ_KST).strftime("%Y-%m-%d %H:%M:%S KST"),
                "items": items,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    print("변경 사항 감지 및 전송 처리 완료.")


if __name__ == "__main__":
    main()
