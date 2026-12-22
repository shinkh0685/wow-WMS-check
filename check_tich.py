import os
import json
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

STATE_FILE = "tich_state.json"

CLIENT_ID = os.environ.get("BLIZZARD_CLIENT_ID")
CLIENT_SECRET = os.environ.get("BLIZZARD_CLIENT_SECRET")

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
TELEGRAM_CHANNELCHAT_ID = os.environ.get("TELEGRAM_CHANNELCHAT_ID")
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL")

TZ_KST = ZoneInfo("Asia/Seoul")
TARGET_REALM_SLUG = "tichondrius"  # 북미 티콘드리우스 서버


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
        return
    try:
        requests.post(DISCORD_WEBHOOK_URL, json={"content": text}, timeout=15).raise_for_status()
    except Exception as e:
        print(f"디스코드 전송 실패: {e}")


def get_access_token() -> str:
    resp = requests.post(
        "https://oauth.battle.net/token",
        data={"grant_type": "client_credentials"},
        auth=(CLIENT_ID, CLIENT_SECRET),
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def fetch_realm_status(token: str) -> dict:
    # 티콘드리우스의 연결된 서버(Connected Realm) 정보 조회
    search_url = "https://us.api.blizzard.com/data/wow/search/connected-realm"
    params = {
        "namespace": "dynamic-us",
        "realms.slug": TARGET_REALM_SLUG,
        "_page": 1,
    }
    headers = {"Authorization": f"Bearer {token}"}
    resp = requests.get(search_url, params=params, headers=headers, timeout=15)
    resp.raise_for_status()
    results = resp.json().get("results", [])
    if not results:
        raise RuntimeError(f"서버 '{TARGET_REALM_SLUG}' 정보를 찾을 수 없습니다.")

    data = results[0]["data"]
    status = data.get("status", {}).get("type", "UNKNOWN")        # UP / DOWN
    has_queue = data.get("has_queue", False)                      # 대기열 여부
    population = data.get("population", {}).get("type", "UNKNOWN")

    return {
        "realm": "Tichondrius (US)",
        "status": status,
        "has_queue": has_queue,
        "population": population,
    }


def main():
    token = get_access_token()
    current = fetch_realm_status(token)
    now_kst = datetime.now(TZ_KST).strftime("%Y-%m-%d %H:%M:%S KST")

    prev_status = None
    prev_queue = None
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            try:
                old = json.load(f)
                prev_status = old.get("status")
                prev_queue = old.get("has_queue")
            except json.JSONDecodeError:
                pass

    # 상태(UP/DOWN)나 대기열 여부가 바뀌었을 때만 알림 전송
    if current["status"] == prev_status and current["has_queue"] == prev_queue:
        print(f"변동 없음: {current['status']} (대기열: {current['has_queue']})")
        return

    if current["status"] == "UP":
        emoji = "🟢"
        state_kr = "열림 (정상 접속 가능)"
    elif current["status"] == "DOWN":
        emoji = "🔴"
        state_kr = "닫힘 (점검/다운)"
    else:
        emoji = "🟡"
        state_kr = current["status"]

    queue_kr = "있음" if current["has_queue"] else "없음"

    msg = (
        f"{emoji} [북미 티콘드리우스 서버 상태 변경]\n\n"
        f"- 상태: {state_kr}\n"
        f"- 대기열: {queue_kr}\n"
        f"- 확인 시각: {now_kst}"
    )

    send_telegram(msg)
    send_discord(msg)

    current["updated_at_kst"] = now_kst
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=2)
    print("상태 변경 감지 및 알림 전송 완료.")


if __name__ == "__main__":
    main()
