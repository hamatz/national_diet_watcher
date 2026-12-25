#!/bin/sh
# 取得済みの data/raw から、集計してページを作り直す（取得は scripts/fetch_kokkai.py を Mac のターミナルで）
set -e
cd "$(dirname "$0")"
python3 scripts/prep.py
python3 scripts/build_book.py
python3 scripts/build_topics.py
python3 scripts/build_debates.py
python3 scripts/build_bills.py
python3 scripts/build_search.py
python3 scripts/render_site.py
