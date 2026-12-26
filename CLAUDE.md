# CLAUDE.md — 作業を引き継ぐための要点

ユーザーは日本語で話す。返答も日本語で。

## このプロジェクト

国会会議録の発言から、言葉ごとの長期の動き（いつ熱く、今も熱いか）、会派ごとの特徴、総理大臣の時期を
可視化する。narou_trend_radar（なろうのトレンド分析、GitHub: hamatz/narou_trend_radar）の「キーワード図鑑」の手法を国会に移したもの。
概要は README.md、数え方は docs/methodology.md、結果は docs/findings.md、次の作業は docs/roadmap.md。

## 必ず守ること

- **中立**: 言葉の多さを賛否や評価として書かない。因果関係を付けない。会派をイメージカラーで塗らない。
  人名は語として数えない。除外語や会派のまとめ方は config/ に公開の形で置き、コードに埋め込まない
- **取得は Claude の作業環境からはできない**: kokkai.ndl.go.jp は Claude の作業環境（クラウドのコンテナ・Mac 上の Claude 用 VM の両方）
  から接続できない。取得は GitHub Actions（毎週）か、ユーザーが Mac のターミナルで行う。API に負担をかけない（1.5 秒間隔を守る）
- 指標や除外の定義を変えたら docs/methodology.md も直す

## 作業の流れ

```
python3 scripts/fetch_kokkai.py [--meeting 予算委員会]   # Actions（直近の取り直し）か Mac（過去分のまとめ取得）で
./run.sh                                                 # prep → build_book → render_site
```

- 公開: GitHub Pages。`.github/workflows/update.yml` が毎週取得 → 集計 → コミット → 公開。main への push でも集計・公開
- Git の操作（commit・push）はユーザーが Mac のターミナルで行う（Claude 用 VM では削除ができず git がロックファイルを残す）

- 形態素解析は fugashi + unidic-lite（`pip install -r requirements.txt`）。Mac 上の Claude 用 VM でも
  `pip install --user fugashi unidic-lite` で入る（2026-12-20）。VM のコマンドは 3 分で止まるが、prep.py は月ごとに
  キャッシュし並列で解析するので、止まっても再実行すれば続きから進む（全件の解析し直しは 3 回ほど）。
  build_book.py の全範囲は約 110 万発言で 3〜5 分・2GB かかり VM の 3 分を超えるので、speeches.pkl をクラウドの
  コンテナに移して回した（2026-12-21）
- 除外語の見直し: `python3 scripts/build_book.py --scope 予算委員会 --candidates` で候補の上位 400 を見て、
  一般語を config/stopwords_general.txt に足す
- ページの確認: site/index.html を開く（Playwright でライト／ダーク／幅 390px のスクリーンショットを撮って確認してきた）

## データの形

- data/raw/<会議名>/YYYY-MM.jsonl.gz: 1 行 1 発言（API の speechRecord から一部の項目）
- config/meetings.tsv: 取り込む会議（区分・範囲・API の会議名・短い発言の基準・一致）。保存先は data/raw/<会議名>/。
  「部分」の行（特別委員会）は名前を含む会議をまとめて保存し、範囲は config/committee_groups.tsv で会議ごとに決める（common.scope_for）
- data/work/speeches.pkl: タプル (date, family, speaker, position, speakerGroup, terms, scope, committee) のリスト。
  scope・committee は meetings.tsv の範囲と委員会
- 範囲は「全体」＋ meetings.tsv の範囲。発言 300 件未満の範囲は作らない。1 万件未満は最少件数を比例して下げる
- data/book/<範囲>.json: sources[]（scope, committee, n）, years, year_n, recent_from, last, n, eras（総理）, era_top[]（name, from, to, n, top[20]）, rules, words[120]（k, share×10000,
  now, speakers, n, peak_year, hot, momentum, kind, fam{系統: [件数, 倍率]}）, party[]（f, n, years, top[15]）, fams
- data/book/党首討論_回.json: sessions[]（date, people[]（name, pm, fam, n, chars, words[8], links[]））
- site/search/: index.json（years, scopes, kinds, n[範囲][年], fams, words[[語, 件数]]）と w/NNN.json（語 → c[[範囲,年,件数]], f[[会派,件数]]）。
  分け方は FNV-1a % 128（build_search.py とページの JS で同じ計算）
- data/book/topics.json: 議論の天気図（months, scopes, topics[]（id, match, w[10], now, mom, was, mom_was, series[], cur[], base[]）,
  n_cur, n_base, cur_from, base_from, base_to, provisional_from）。topics_model.json は次回の学び直しの出発点（Git に入れる）
- data/book/bills.json: last, session, cover{院|会議: 今の国会の会議録の最終日}, bills[]（n 名前, w 提出, f・t 期間, s 国会回次, p 両院で可決,
  sp 賛否が割れた 1/0/null, wd 撤回, a 衆・b 参{d 日数, k 発言, cm 委員会, v[日付, 方法, 賛成, 反対, 結果], r 委員会の賛否,
  st 記録の状態 ok/missing/skip/outside/pending, l[] [会議録の該当箇所, 発言数]}）。`__BILLS__` に入る。判定は build_bills.py の judge()
- site/template.html の `__DATA__` に {範囲: book JSON}、`__DEBATES__` に党首討論の各回、`__TOPICS__` に天気図が入る
- build_topics.py は numpy・scipy・scikit-learn が要る（Mac 上の Claude 用 VM にはないので、コンテナで回した）

## ユーザーとの決めごと・好み

- 何かを作るときは、まず実データで試作して見せ、気づきと一緒に提案する進め方を好む
- 見た目は「和紙と墨」（2026-12-26）。余白を広く、言葉は最小限にし、説明は「図の読み方」「くわしく読む」に畳む。
  色は墨の濃淡だけで、選んだものにだけ臙脂を使う。写真は出典の確かな自由に使えるものだけ（site/img/README.md）。
  賛否を示さないこと、会議録が出そろっていないことの注意は、畳まずに見えるところへ残す
- 図は「卒業アルバム」のように事実を淡々と並べる方針（narou 版の歴史年表と同じ）
- 新しいフォルダで本格的に作ることになった（2026-12-20）。GitHub Pages で常に公開し、Actions で定期更新する方針（同日）

## 関連

- narou_trend_radar のフォルダ（同じ Mac）: ~/Documents/develop/narou_trend_radar
  試作の残り: `Claude outputs/kokkai/`（raw.tar, raw_yosan.tar は不要）
- 試作ページ（claude.ai の artifact、非公開）: https://claude.ai/artifact/QASiXhB9gohDXxZ3jsiiSL
