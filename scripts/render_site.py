#!/usr/bin/env python3
"""data/book/*.json を site/template.html に埋め込んで site/index.html を作る（1 ファイルで開けるページ）。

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
    out = tpl.replace("__FOOT__", footer()).replace("__DATA__", blob)
    (SITE / "index.html").write_text(out, encoding="utf-8")
    print(f"site/index.html（{', '.join(data)}）")


if __name__ == "__main__":
    main()
