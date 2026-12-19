# -*- coding: utf-8 -*-
"""
「Disini（ディシニ）」(https://disini.jp/sch_1.html) の出勤データを
公式サイトから取得するスクリプト。

このサイトは日付ごとにページが分かれている。
  今日      : https://disini.jp/sch_1.html
  明日      : https://disini.jp/sch_2.html
  …7日後まで : sch_7.html
（数字は「今日から何日目か」）

・「坂本 (34歳)」のような見出しから名前を取る
・その人のカードの中の個人ページ（profile_数字.html）へのリンクも保存する
・「新人割」のような、人の名前ではない見出しは除く
・結果を data/disini.json に保存する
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

SHOP_NAME = "Disini"
REGION = "多摩"
SITE_ROOT = "https://disini.jp"
DAY_URL = SITE_ROOT + "/sch_{n}.html"
OUTPUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "disini.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; shift-checker personal schedule viewer)",
    "Accept-Language": "ja,en;q=0.8",
}
# 「坂本 (34歳)」「坂本（34歳）」から名前を取り出す
NAME_RE = re.compile(r"^(.+?)\s*[\(（]\s*\d{2}\s*歳?\s*[\)）]")
PROFILE_RE = re.compile(r"profile_(\d+)\.html")
# 人の名前ではない見出し（割引の案内など）
EXCLUDE_NAMES = {"新人割"}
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


def profile_link_near(el):
    """見出しの近く（同じカードの中）にある個人ページのリンクを探す"""
    box = el
    for _ in range(6):
        if box is None:
            break
        ids = []
        for a in box.find_all("a", href=True) if hasattr(box, "find_all") else []:
            m = PROFILE_RE.search(a["href"])
            if m and m.group(1) not in ids:
                ids.append(m.group(1))
        if len(ids) == 1:
            return f"{SITE_ROOT}/profile_{ids[0]}.html"
        if len(ids) > 1:
            break  # 他の人のカードまで含む範囲になったら止める
        box = box.parent
    # 見出し自体がリンクの中にある場合
    a = el.find_parent("a", href=True)
    if a:
        m = PROFILE_RE.search(a["href"])
        if m:
            return f"{SITE_ROOT}/profile_{m.group(1)}.html"
    return ""


def parse_day(html):
    """1日分のページから [(名前, 個人ページURL), ...] を取り出す"""
    soup = BeautifulSoup(html, "html.parser")
    result = []
    seen = set()
    for h in soup.find_all(["h2", "h3", "h4", "h5", "p", "span", "div"]):
        # 子要素を含まない（または見出しの）短い文字だけを見る
        if h.name not in ("h2", "h3", "h4", "h5") and h.find(True):
            continue
        text = re.sub(r"[\s\u3000]+", " ", h.get_text(" ", strip=True))
        if not text or len(text) > 30:
            continue
        m = NAME_RE.match(text)
        if not m:
            continue
        name = re.sub(r"[\s\u3000]+", "", m.group(1))
        if not name or name in EXCLUDE_NAMES or name in seen:
            continue
        if not re.search(r"[ぁ-んァ-ヶ一-龠]", name):
            continue
        seen.add(name)
        result.append((name, profile_link_near(h)))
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
        url = DAY_URL.format(n=i + 1)
        try:
            html = fetch(url)
            # 念のため、ページに書かれている日付（例: 12/19）が合っているか確認する
            md = f"{d.month}/{d.day}"
            if md not in html and f"{d.month}月{d.day}日" not in html:
                print(f"  [注意] {url} に {md} の表記が見つかりませんでした（日付がずれている可能性あり）")
            entries = parse_day(html)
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
        for name, profile in entries:
            names.append(name)
            if name not in info or (profile and not info[name].get("url")):
                info[name] = {"name": name, "area": "", "url": profile}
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
