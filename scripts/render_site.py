#!/usr/bin/env python3
"""data/book/*.json を site/template.html に埋め込んで site/index.html を作る（1 ファイルで開けるページ）。

党首討論の各回（build_debates.py）も埋め込む。「言葉を探す」の索引（build_search.py が作る site/search/）は
ページから必要なときに読むので、公開するときは site/index.html と site/search/ を一緒に置く。
GitHub Actions で動くときは、環境変数 GITHUB_REPOSITORY からリポジトリへのリンクをページの末尾に入れる。
"""
import datetime as dt
import html
import json
import os

from common import BOOK, SCOPES, SITE


def footer() -> str:
    jst = dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    parts = [f"集計 {jst:%Y-%m-%d}"]
    repo = os.environ.get("GITHUB_REPOSITORY")
    if repo:
        url = f"https://github.com/{repo}"
        parts.append(f'集計の方法・除外語の一覧・変更の履歴: <a href="{html.escape(url)}">{html.escape(url)}</a>')
    parts.append('データ: <a href="https://kokkai.ndl.go.jp/">国会会議録検索システム</a>（国立国会図書館）')
    return "・".join(parts)


def main():
    data = {}
    for sc in SCOPES:
        p = BOOK / f"{sc}.json"
        if p.exists():
            data[sc] = json.loads(p.read_text(encoding="utf-8"))
    if not data:
        raise SystemExit("data/book/ に JSON がありません。先に build_book.py を実行してください。")
    tpl = (SITE / "template.html").read_text(encoding="utf-8")
    # </script> を含む文字列で script が途切れないように
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    deb = BOOK / "党首討論_回.json"
    deb_blob = deb.read_text(encoding="utf-8").replace("</", "<\\/") if deb.exists() else "null"
    top = BOOK / "topics.json"
    top_blob = top.read_text(encoding="utf-8").replace("</", "<\\/") if top.exists() else "null"
    bl = BOOK / "bills.json"
    bl_blob = bl.read_text(encoding="utf-8").replace("</", "<\\/") if bl.exists() else "null"
    out = (tpl.replace("__BILLS__", bl_blob).replace("__FOOT__", footer()).replace("__DEBATES__", deb_blob).replace("__TOPICS__", top_blob)
           .replace("__DATA__", blob))
    (SITE / "index.html").write_text(out, encoding="utf-8")
    print(f"site/index.html（{', '.join(data)}）")


if __name__ == "__main__":
    main()
