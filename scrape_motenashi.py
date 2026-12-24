# -*- coding: utf-8 -*-
"""
「Motenashi（もてなし）」(https://motenashi-esthe.com/schedule/) の出勤データを、
公式サイトから取得するスクリプト。

このサイトは日付ごとにページが分かれている（/schedule/2026-12-25/ の形）ため、
Playwright（実際にブラウザを操作するライブラリ）で1週間分のページを順に開いて読み取る。

・各セラピストのカード（個人ページ /therapists/番号/ へのリンクがある部分）を読む
・名前は「お気に入り（名前）」ボタンから取り出す
・個人ページのURLも保存する
・結果を data/motenashi.json に保存する

※ 全部の日が0名だった場合は、失敗とみなして保存しない（前回のデータが残る）。
"""
import re
import sys
import json
import datetime
import time
import os
from playwright.sync_api import sync_playwright

JST = datetime.timezone(datetime.timedelta(hours=9))  # 日本時間

SHOP_NAME = "Motenashi"
REGION = "多摩"
SITE_ROOT = "https://motenashi-esthe.com"
OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "data", "motenashi.json")

WEEKDAYS = "月火水木金土日"  # date.weekday() の 0=月 ～ 6=日

# セラピストのカードごとに [ボタンの文字, 個人ページへのリンク] を集めるJavaScript
JS_CARDS = """
() => Array.from(document.querySelectorAll('article')).map(card => {
  const link = card.querySelector('a[href*="/therapists/"]');
  if (!link) return null;
  const labels = Array.from(card.querySelectorAll('button'))
    .map(b => b.getAttribute('aria-label') || b.textContent || '');
  return [labels.join(' '), link.getAttribute('href')];
}).filter(x => x)
"""

NAME_PATTERN = re.compile(r'お気に入り[（\(](.+?)[）\)]')

# 名前 → 個人ページURL（読み取ったものをここに貯めていく）
PROFILE_URLS = {}


def read_day(page, date_obj):
    """指定日のページを開いて、出勤しているセラピストの名前を返す"""
    url = f"{SITE_ROOT}/schedule/{date_obj.isoformat()}/"
    response = page.goto(url, wait_until="domcontentloaded", timeout=30000)
    status = response.status if response else None
    if status != 200:
        raise RuntimeError(f"ページの応答が {status} でした: {url}")
    page.wait_for_timeout(2000)

    # 開いたページが、本当にその日のものかを確認する（例：「12/25（金）」）
    body = page.inner_text("body")
    label = rf"(?<!\d)0?{date_obj.month}/0?{date_obj.day}\s*[（\(]{WEEKDAYS[date_obj.weekday()]}[）\)]"
    if not re.search(label, body):
        raise RuntimeError(f"ページに日付の表示が見つかりませんでした: {url}")

    cards = page.evaluate(JS_CARDS)
    names = []
    for label_text, href in cards:
        m = NAME_PATTERN.search(label_text)
        if not m:
            continue
        name = m.group(1).strip()
        PROFILE_URLS[name] = href if href.startswith("http") else SITE_ROOT + href
        if name not in names:  # 2つのエリアに出る人は1回だけ数える
            names.append(name)

    if not names:
        print(f"    [調査] URL: {page.url} / タイトル: {page.title()} / カード数: {len(cards)}")
    return names


def main():
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    today = datetime.datetime.now(JST).date()  # 日本時間の「今日」
    week_dates = [(today + datetime.timedelta(days=i)) for i in range(7)]

    schedule_by_date = {}
    all_names = set()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        # お店の許可を得たうえで、ささやき・アロマモアと同じく普通のブラウザ（Chrome）として名乗る
        page = browser.new_page(user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        ))

        for date_obj in week_dates:
            date_str = date_obj.isoformat()
            try:
                names = read_day(page, date_obj)
            except Exception as e:
                print(f"[警告] {date_str} の取得に失敗しました: {e}")
                names = []

            schedule_by_date[date_str] = names
            all_names.update(names)
            print(f"{date_str}: {len(names)}名 出勤確認  例: {'、'.join(names[:5])}")
            time.sleep(1.0)

        browser.close()

    if not all_names:
        print("[エラー] 全部の日が0名だったため、保存しませんでした（前回のデータを残します）")
        sys.exit(1)

    therapists = [{"name": name, "area": "", "url": PROFILE_URLS.get(name, "")}
                  for name in sorted(all_names)]

    output = {
        "shop": SHOP_NAME,
        "region": REGION,
        "updated_at": datetime.datetime.now(JST).isoformat(timespec="seconds"),
        "dates": [d.isoformat() for d in week_dates],
        "therapists": therapists,
        "schedule": schedule_by_date,
    }

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"保存しました: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
