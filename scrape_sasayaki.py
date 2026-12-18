# -*- coding: utf-8 -*-
"""
「ささやき」(https://sasayaku-esthe.com/schedule/) の出勤データを
公式サイトから取得するスクリプト。（2026年12月のサイトリニューアル後の版）

新しいサイトは日付ごとにページが分かれている。
  今日      : https://sasayaku-esthe.com/schedule/
  それ以外  : https://sasayaku-esthe.com/schedule/2026-12-19/  のような形

・セラピストの個人ページ（/therapists/数字/）へのリンクから名前を取る
  リンクの文字は「残り3枠 北千住 三浦わかな Age.38 T.158 …」のような形なので、
  「Age.」より前の部分から、状態（残り○枠・新人など）とエリア名を除いたものを名前とする
・エリア（北千住・柏）も保存する
・個人ページのURLも保存する（アプリで名前をタップしたときに開くため）
・結果を data/sasayaki.json に保存する（店名・保存先は以前と同じなので、★登録はそのまま引き継がれる）
・読み込みに失敗した日は、前回取れていたデータをそのまま使う
"""
import datetime
import json
import os
import re
import time

import requests
from bs4 import BeautifulSoup

JST = datetime.timezone(datetime.timedelta(hours=9))  # 日本時間

SHOP_NAME = "ささやき"
REGION = "千葉"
SITE_ROOT = "https://sasayaku-esthe.com"
TODAY_URL = SITE_ROOT + "/schedule/"
DAY_URL = SITE_ROOT + "/schedule/{day}/"
OUTPUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "sasayaki.json")

# お店の許可を得たうえで、普通のブラウザ（Chrome）として名乗る（以前の版と同じ）
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "ja,en;q=0.8",
}
PROFILE_RE = re.compile(r"^(?:https?://[^/]+)?/therapists/(\d+)/?$")
AREAS = ["北千住", "柏"]
# 名前の前に付くことがある「状態」の表示
STATUS_RE = re.compile(r"^(残り\d+枠|完売|本日終了|受付終了|満枠|新人|NEW|new|体験|待機中|案内中)$")
MAX_RETRY = 3


def fetch(url):
    last_error = None
    for attempt in range(1, MAX_RETRY + 1):
        try:
            res = requests.get(url, headers=HEADERS, timeout=30)
            print(f"  {url} → 応答 {res.status_code} / {len(res.content)}バイト")
            res.raise_for_status()
            res.encoding = res.apparent_encoding or "utf-8"
            return res.text
        except Exception as e:
            last_error = e
            print(f"  [再試行 {attempt}/{MAX_RETRY}] {e}")
            time.sleep(3)
    raise last_error


def extract_name_and_area(a):
    """リンクの中身から（名前, エリア）を取り出す"""
    text = a.get_text(" ", strip=True)
    text = re.sub(r"[\s\u3000]+", " ", text)

    # エリア
    area = ""
    for ar in AREAS:
        if re.search(rf"(^|\s){ar}(\s|$)", text):
            area = ar
            break

    # 名前用の部品（class に name を含む要素）があれば、それを優先する
    for el in a.find_all(True):
        cls = " ".join(el.get("class", []))
        if "name" in cls.lower():
            t = el.get_text(" ", strip=True)
            if t and re.search(r"[ぁ-んァ-ヶ一-龠]", t) and "Age" not in t and len(t) <= 15:
                return re.sub(r"[\s\u3000]+", "", t), area

    # 無ければ「Age.」より前の部分から、状態とエリアを除いた残りを名前とする
    head = re.split(r"\bAge\.?", text)[0].strip()
    tokens = [t for t in head.split(" ") if t]
    tokens = [t for t in tokens if t not in AREAS and not STATUS_RE.match(t)]
    if not tokens:
        return "", area
    return tokens[-1], area


def parse_day(html):
    """1日分のページから [(名前, エリア, 個人ページURL), ...] を取り出す"""
    soup = BeautifulSoup(html, "html.parser")
    result = []
    seen_ids = set()
    for a in soup.find_all("a", href=True):
        m = PROFILE_RE.match(a["href"])
        if not m:
            continue
        therapist_id = m.group(1)
        if therapist_id in seen_ids:
            continue
        text = a.get_text(" ", strip=True)
        # 出勤表のカードには「出勤21:00〜」のような時間か「Age.」が書かれている
        # （ページの端の「新人紹介」などの欄の人を、出勤者と間違えないため）
        if not re.search(r"出勤|\d{1,2}:\d{2}", text):
            continue
        name, area = extract_name_and_area(a)
        if not name:
            continue
        seen_ids.add(therapist_id)
        result.append((name, area, f"{SITE_ROOT}/therapists/{therapist_id}/"))
    return result


def load_previous():
    try:
        with open(OUTPUT_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def main():
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    today = datetime.datetime.now(JST).date()  # 日本時間の「今日」
    week_dates = [today + datetime.timedelta(days=i) for i in range(7)]
    previous = load_previous() or {}
    prev_schedule = previous.get("schedule", {})
    prev_info = {t["name"]: t for t in previous.get("therapists", [])}

    schedule = {}
    info = {}
    success = 0
    for i, d in enumerate(week_dates):
        day = d.isoformat()
        url = TODAY_URL if i == 0 else DAY_URL.format(day=day)
        try:
            entries = parse_day(fetch(url))
            success += 1
        except Exception as e:
            print(f"[警告] {day} の取得に失敗しました → 前回のデータを使います: {e}")
            names = prev_schedule.get(day, [])
            schedule[day] = names
            for n in names:
                if n in prev_info:
                    info[n] = prev_info[n]
            print(f"{day}: {len(names)}名（前回のデータ）")
            continue

        names = []
        for name, area, profile in entries:
            names.append(name)
            if name not in info or (area and not info[name].get("area")):
                info[name] = {"name": name, "area": area, "url": profile}
        schedule[day] = names
        print(f"{day}: {len(names)}名 出勤確認  例: {'、'.join(names[:5])}")
        time.sleep(1.0)

    print(f"（今回取得できた日数: {success}/7）")

    output = {
        "shop": SHOP_NAME,
        "region": REGION,
        "updated_at": (datetime.datetime.now(JST).isoformat(timespec="seconds")
                       if success > 0 else previous.get("updated_at", "")),
        "dates": [d.isoformat() for d in week_dates],
        "therapists": [info[n] for n in sorted(info)],
        "schedule": schedule,
    }
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"保存しました: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
