import os
import re
import json
import hashlib
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

URL = "https://us.support.blizzard.com/en/help/article/000358479"
STATE_FILE = "state.json"

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

TZ_PT = ZoneInfo("America/Los_Angeles")
TZ_KST = ZoneInfo("Asia/Seoul")

# 찾고 싶은 키워드 (대소문자 구분 없음)
TARGET_KEYWORDS = ["midnight", "world of warcraft"]
EXCLUDE_KEYWORDS = ["classic", "era", "hardcore", "cataclysm", "mists", "pandaria", "season of discovery"]


def send_telegram(text: str):
    api_url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "disable_web_page_preview": True,
    }
    resp = requests.post(api_url, json=payload, timeout=15)
    resp.raise_for_status()


def convert_pt_to_kst(text: str) -> str:
    """
    예시 텍스트: 'Tuesday, December 22, 2026 7:00 AM (PST)'
    또는 'December 22, 2026 7:00 AM PST' 형태를 한국 시간(KST)으로 변환
    """
    pattern = re.compile(
        r"(?:[A-Za-z]+,\s*)?([A-Za-z]+\s+\d{1,2},?\s+\d{4})\s+(\d{1,2}:\d{2}\s*[APap][Mm])(?:\s*\(?(PST|PDT|PT)\)?)?"
    )
    match = pattern.search(text)
    if not match:
        return text

    date_part, time_part, _ = match.groups()
    date_part = date_part.replace(",", "")
    time_part = re.sub(r"\s+", " ", time_part.upper()).strip()

    for fmt in ("%B %d %Y %I:%M %p", "%b %d %Y %I:%M %p"):
        try:
            dt_pt = datetime.strptime(f"{date_part} {time_part}", fmt).replace(tzinfo=TZ_PT)
            dt_kst = dt_pt.astimezone(TZ_KST)
            weekdays = ["월", "화", "수", "목", "금", "토", "일"]
            wd = weekdays[dt_kst.weekday()]
            return f"{dt_kst.strftime('%Y-%m-%d')} ({wd}) {dt_kst.strftime('%H:%M')} KST"
        except ValueError:
            continue

    return text


def fetch_midnight_maintenance():
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/130.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }
    resp = requests.get(URL, headers=headers, timeout=20)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    results = []

    for table in soup.find_all("table"):
        headers_row = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
        for tr in table.find_all("tr"):
            cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if not cols:
                continue

            row_text_lower = " ".join(cols).lower()

            # 'midnight'가 직접 들어간 행 우선 매칭, 없으면 리테일 'world of warcraft' 행 매칭
            is_midnight = "midnight" in row_text_lower
            is_retail_wow = (
                "world of warcraft" in row_text_lower
                and not any(ex in row_text_lower for ex in EXCLUDE_KEYWORDS)
            )

            if is_midnight or is_retail_wow:
                entry = {
                    "columns": headers_row,
                    "raw": cols,
                }
                results.append(entry)

    return results


def format_message(items) -> str:
    lines = ["🔔 [북미 와우 미드나잇 점검 일정 업데이트]", ""]
    for idx, item in enumerate(items, 1):
        cols = item["raw"]
        lines.append(f"■ 항목 {idx}")
        for i, val in enumerate(cols):
            # 헤더 이름 매칭
            col_name = (
                item["columns"][i].upper()
                if i < len(item["columns"]) and item["columns"][i]
                else f"COL{i+1}"
            )
            # Start/End/Time 등 시간 정보가 있을 법한 칸은 KST 변환 병기
            if any(k in col_name.lower() for k in ["start", "end", "time", "date"]):
                kst_val = convert_pt_to_kst(val)
                if kst_val != val:
                    lines.append(f"- {col_name}: {kst_val}\n  (원문: {val})")
                else:
                    lines.append(f"- {col_name}: {val}")
            else:
                lines.append(f"- {col_name}: {val}")
        lines.append("")

    lines.append(f"🔗 원문: {URL}")
    return "\n".join(lines)


def main():
    items = fetch_midnight_maintenance()

    # 내용이 없을 경우(점검 일정이 내려갔거나 아직 안 올라온 경우) 빈 배열로 추적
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

    # 변경 사항 발생 시 텔레그램 전송
    if items:
        msg = format_message(items)
    else:
        msg = f"ℹ️ [북미 와우 점검 알림]\n현재 페이지에서 Midnight / World of Warcraft(리테일) 점검 항목이 제거되었거나 비어 있습니다.\n\n🔗 원문: {URL}"

    send_telegram(msg)

    # 새 상태 저장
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
    print("변경 사항 감지 및 텔레그램 전송 완료.")


if __name__ == "__main__":
    main()
