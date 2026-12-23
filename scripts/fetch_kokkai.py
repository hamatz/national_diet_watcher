#!/usr/bin/env python3
"""国会会議録検索システムの API から、発言を会議ごと・月ごとに保存する。

使い方（プロジェクトのフォルダで）:
    python3 scripts/fetch_kokkai.py                         # config/meetings.tsv の全会議、2015年1月〜今月
    python3 scripts/fetch_kokkai.py --meeting 予算委員会     # 会議を指定（繰り返し指定できる）
    python3 scripts/fetch_kokkai.py --from 2020-01           # 開始月を変える
    python3 scripts/fetch_kokkai.py --refresh 3              # 直近 3 か月（今月を含む）を取り直す
    python3 scripts/fetch_kokkai.py --no-backfill            # 直近の取り直しだけ（まだ無い過去の月は取りに行かない）
    python3 scripts/fetch_kokkai.py --max-minutes 90         # 90 分を過ぎたら、その月を終えたところで止める

- 標準ライブラリだけで動きます。GitHub Actions の定期更新（.github/workflows/update.yml）からも呼ばれます。
- 月ごとに data/raw/<会議名>/YYYY-MM.jsonl.gz を作ります。保存済みの月は飛ばし、直近 --refresh か月分
  （既定 2: 今月と先月）だけ取り直します。会議録は会議の数週間後に公開されるため、先月分も取り直します。
  途中で止めても、もう一度実行すれば続きから取ります。
- 会議名は config/meetings.tsv の名前と完全に一致するものだけ保存する（API の検索は部分一致のため）。
  「部分」の行（特別委員会）は、その名前を含む会議をすべて data/raw/<会議名>/ に保存する（実際の会議名は各行に残る）。
- 中身が変わらない月はファイルを書き換えません（gzip の時刻も 0 に固定し、Git の差分が出ないようにする）。
- サーバーに負担をかけないよう、1 リクエストごとに 1.5 秒待ちます（全期間の初回取得は会議ごとに数十分〜数時間）。
- 取得できなかったときは終了コード 1 で止まります（保存済みのファイルはそのまま）。

※ 国会会議録検索システムは、Claude の作業環境（クラウド・Mac 上の Claude 用 VM とも）からは接続できない。
"""
import argparse
import datetime as dt
import gzip
import io
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import MEETINGS, RAW  # noqa: E402

PARTIAL = {m for m, c in MEETINGS.items() if c["partial"]}   # 名前を含む会議をすべて保存する（特別委員会）

API = "https://kokkai.ndl.go.jp/api/speech"
UA = "national-diet-watcher/0.2 (https://github.com/hamatz; research, 1.5s interval)"
WAIT = 1.5
KEEP = ["speechID", "issueID", "nameOfHouse", "nameOfMeeting", "date", "speechOrder", "speaker",
        "speakerGroup", "speakerPosition", "speakerRole", "speech"]
SKIP_MEETING = ("分科会", "公聴会", "連合審査会")   # 予算委員会の分科会・公聴会などは保存しない


def get(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode(params)
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            wait = 10 * (i + 1)
            print(f"  エラー: {e} … {wait}秒後に再試行", flush=True)
            time.sleep(wait)
    raise SystemExit("取得に失敗しました。しばらくしてからもう一度実行してください（続きから再開します）。")


def month_range(start: str, end: str):
    y, m = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    while (y, m) <= (ey, em):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def gz_bytes(rows: list[dict]) -> bytes:
    """同じ中身なら同じバイト列になる gzip（ヘッダーの時刻とファイル名を入れない）。"""
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, filename="") as g:
        for r in rows:
            g.write((json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8"))
    return buf.getvalue()


def fetch_month(meeting: str, y: int, m: int, refresh: bool) -> str | None:
    out = RAW / meeting
    key = f"{y:04d}-{m:02d}"
    path = out / f"{key}.jsonl.gz"
    if path.exists() and not refresh:
        return None
    first = dt.date(y, m, 1)
    last = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
    rows, start, total = [], 1, 0
    while True:
        d = get({"nameOfMeeting": meeting, "from": first.isoformat(), "until": last.isoformat(),
                 "maximumRecords": 100, "startRecord": start, "recordPacking": "json"})
        if "message" in d and "speechRecord" not in d:
            raise SystemExit(f"API からのメッセージ: {d['message']}")
        total = int(d.get("numberOfRecords") or 0)
        for r in d.get("speechRecord") or []:
            if r.get("speechOrder") == 0:   # 会議録の冒頭情報（発言ではない）
                continue
            name = r.get("nameOfMeeting") or ""
            if any(x in name for x in SKIP_MEETING):
                continue
            if name and (meeting not in name if meeting in PARTIAL else name != meeting):
                continue
            rows.append({k: r.get(k) for k in KEEP})
        nxt = d.get("nextRecordPosition")
        time.sleep(WAIT)
        if not nxt or total == 0:
            break
        start = int(nxt)
    rows.sort(key=lambda r: (r["date"], r["issueID"] or "", r["speechOrder"] or 0))
    data = gz_bytes(rows)
    if path.exists() and path.read_bytes() == data:
        print(f"{meeting} {key}: 変更なし（{len(rows)} 発言）", flush=True)
        return None
    out.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    print(f"{meeting} {key}: {len(rows)} 発言を保存（取得 {total} 件）", flush=True)
    return key


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2015-01")
    ap.add_argument("--meeting", action="append", help="config/meetings.tsv の会議名。省略すると全会議")
    ap.add_argument("--refresh", type=int, default=2, help="取り直す直近の月数（今月を含む）。既定 2")
    ap.add_argument("--no-backfill", action="store_true", help="まだ無い過去の月は取りに行かない（直近の取り直しだけ）")
    ap.add_argument("--max-minutes", type=float, default=0, help="この分数を過ぎたら止める（0 は無制限）")
    args = ap.parse_args()
    t0 = time.monotonic()
    today = dt.date.today()
    months = list(month_range(args.start, f"{today.year:04d}-{today.month:02d}"))
    recent = set(months[-args.refresh:]) if args.refresh > 0 else set()
    changed = []
    stopped = False
    for meeting in args.meeting or list(MEETINGS):
        for y, m in months:
            if args.no_backfill and (y, m) not in recent:
                continue
            if args.max_minutes and time.monotonic() - t0 > args.max_minutes * 60:
                stopped = True
                break
            k = fetch_month(meeting, y, m, (y, m) in recent)
            if k:
                changed.append(f"{meeting} {k}")
        if stopped:
            break
    head = "時間の上限で途中まで" if stopped else "完了"
    print(f"{head}: 更新 {len(changed)} か月分" + (f"（{', '.join(changed)}）" if changed else ""))


if __name__ == "__main__":
    main()
