# -*- coding: utf-8 -*-
"""
「ウサじょ学園」(https://usajyo-gakuen.com/schedule/) の出勤データを取得するスクリプト。
（旧店名：ラビット空間。ファイル名は以前のまま使っている）

・日付ごとに ?works=YYYY-MM-DD というURLがあるので、1週間分アクセスして回る
・各ページから「セラピスト名」「ルーム（秋葉原/新橋）」「その日出勤しているか」を抜き出す
・結果を data/rabbitspace.json に保存する

【2026-12 追加の安全装置】
・お店のサイトが出勤表ではない別のページ（確認画面・エラー画面など）を返すことがあるため、
  「店名が書かれていない」ページは失敗として扱う
  （店名はあるが名前が無いページは、予定がまだ載っていない日なので 0名 として扱う）
・失敗した日は、少し待って1回だけ読み直す。それでもだめなら前回のデータをそのまま使う
  （0人で上書きして、アプリが急に0人表示になるのを防ぐ）
・失敗したときは、返ってきたページのタイトルと最初の数行をログに出す（原因調査用）
"""
import requests
from bs4 import BeautifulSoup
import json
import datetime
import time
import os
import re

JST = datetime.timezone(datetime.timedelta(hours=9))  # 日本時間

SHOP_NAME = "ウサじょ学園"
REGION = "東京"
BASE_URL = "https://usajyo-gakuen.com/schedule/"
SITE_ROOT = "https://usajyo-gakuen.com"
OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "data", "rabbitspace.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
}
AREAS = ["秋葉原", "新橋"]


class NotSchedulePage(Exception):
    """出勤表ではないページが返ってきたとき"""


def get_week_dates():
    """今日から7日分の日付リスト(YYYY-MM-DD)を返す"""
    today = datetime.datetime.now(JST).date()  # 日本時間の「今日」
    return [(today + datetime.timedelta(days=i)).isoformat() for i in range(7)]


def describe_page(html):
    """原因調査用：返ってきたページのタイトルと最初の数行を表示する"""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else "（タイトル無し）"
    lines = [l.strip() for l in soup.get_text("\n").split("\n") if l.strip()]
    print(f"    [調査] ページタイトル: {title}")
    for l in lines[:8]:
        print(f"    [調査] 本文: {l[:80]}")


def fetch_day(date_str):
    """指定日の出勤者一覧を取得して [{'name':..., 'area':..., 'url':...}, ...] を返す"""
    url = f"{BASE_URL}?works={date_str}"
    res = requests.get(url, headers=HEADERS, timeout=15)
    res.raise_for_status()
    res.encoding = res.apparent_encoding or "utf-8"
    html = res.text

    # デバッグ用：取得できた内容のサイズと、期待する文言が含まれているか確認
    print(f"  status={res.status_code} bytes={len(html)} "
          f"contains_shop_name={SHOP_NAME in html} "
          f"h3_count={html.count('<h3')}")

    # 出勤表のページなら、店名が必ず書かれている
    # （店名はあるが名前の欄が無いページは、まだ予定が載っていない日なので「0名」として正常扱い）
    if SHOP_NAME not in html:
        describe_page(html)
        raise NotSchedulePage("出勤表ではないページが返ってきました")

    soup = BeautifulSoup(html, "html.parser")

    results = []
    # セラピスト名は見出し(h3)にリンク付きで入っている想定
    for h3 in soup.find_all("h3"):
        link = h3.find("a")
        if not link:
            continue
        name = link.get_text(strip=True)
        if not name:
            continue

        # 名前の見出しを含む一番近い親ブロックからエリア名を探す
        block = h3.find_parent(["li", "div", "article"]) or h3.parent
        block_text = block.get_text(" ", strip=True) if block else ""

        area = None
        for candidate in AREAS:
            if candidate in block_text:
                area = candidate
                break

        href = link.get("href") or ""
        if href.startswith("/"):
            href = SITE_ROOT + href
        results.append({"name": name, "area": area or "不明",
                        "url": href if href.startswith("http") else ""})

    return results


def load_previous():
    try:
        with open(OUTPUT_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def main():
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    week_dates = get_week_dates()
    previous = load_previous()
    prev_schedule = previous.get("schedule", {})
    prev_info = {t["name"]: t for t in previous.get("therapists", [])}

    schedule_by_date = {}
    all_people = {}  # name -> {"name", "area", "url"}
    success = 0

    for date_str in week_dates:
        day_people = None
        for attempt in range(1, 3):  # 失敗したら少し待って1回だけ読み直す
            try:
                day_people = fetch_day(date_str)
                break
            except Exception as e:
                print(f"  [失敗 {attempt}/2] {date_str}: {e}")
                if attempt == 1:
                    time.sleep(10)

        if day_people is None:
            # 失敗した日は前回のデータをそのまま使う（0人で上書きしない）
            names = prev_schedule.get(date_str, [])
            schedule_by_date[date_str] = names
            for n in names:
                if n in prev_info:
                    all_people.setdefault(n, prev_info[n])
            print(f"[警告] {date_str}: 取得できなかったため前回のデータを使います（{len(names)}名）")
        else:
            success += 1
            schedule_by_date[date_str] = [p["name"] for p in day_people]
            for p in day_people:
                all_people[p["name"]] = p
            print(f"{date_str}: {len(day_people)}名 出勤確認")
        time.sleep(1.5)  # サイトへの負荷を抑えるため間隔を空ける

    print(f"（今回取得できた日数: {success}/7）")

    therapists = [all_people[n] for n in sorted(all_people)]

    output = {
        "shop": SHOP_NAME,
        "region": REGION,
        "updated_at": (datetime.datetime.now(JST).isoformat(timespec="seconds")
                       if success > 0 else previous.get("updated_at", "")),
        "dates": week_dates,
        "therapists": therapists,
        "schedule": schedule_by_date,  # { "2026-08-11": ["こはる", "みお", ...], ... }
    }

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"保存しました: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
