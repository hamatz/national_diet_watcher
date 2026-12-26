# National Diet Watcher（国会 キーワード図鑑）

国会会議録から「どんな言葉が、いつ、どれだけ、誰（どの会派）によって話されたか」を年単位で数え、
淡々と並べて見るためのプロジェクトです。賛否や評価、因果関係は付けません。

もとは小説家になろうのトレンド分析（[narou_trend_radar](https://github.com/hamatz/narou_trend_radar)）の
「キーワード図鑑」を、国会の発言に当てはめた試作から始まりました。

## 見られるもの（site/index.html）

範囲を「全体／本会議／予算委員会／党首討論」と、一覧から選ぶ委員会・審査会（常任委員会、決算・行政監視、
特別委員会を話題ごとにまとめたもの、憲法審査会）で切り替え、5 つの図で見ます。
図鑑に載らない言葉は「言葉を探す」で、どの委員会でいつ話されたかを引けます（全期間で 20 発言以上の約 7 万語）。
党首討論では、回ごと・人ごとの言葉と会議録の原文へのリンクを並べます。
「法案ごとの審議」タブでは、法案ごとに委員会で話された量と、委員会・本会議の採決を見られます。会議録がまだ公開されて
いない委員会があるときは、どの委員会の何日までしか入っていないかを出します。
「議論の天気図」では、全会議の発言を約 80 の話題に自動で分け、今どの話題が多く話され、1〜4 年前と比べて伸びているか縮んでいるかを見られます。
取り込む会議は `config/meetings.tsv` にあります（衆参の本会議・予算委員会・主要な常任委員会・党首討論、2015 年〜）。

| 図 | 何が分かるか |
|---|---|
| 持続性と今の勢い | 横＝熱かった年数、縦＝今の勢い。言葉を「定番／新興／長く続いたが下火／一過性」に分ける |
| ブームの年表 | 上位の語を熱くなった年の順に並べたヒートマップ。上に総理大臣の帯 |
| 順位の推移 | 年ごとの順位の入れ替わり。上に総理大臣の帯 |
| 会派ごとの特徴 | 各会派が、同じ年の全体と比べて何倍多く使ったか |
| 総理大臣ごとの特徴 | 各総理の時期に、ほかの時期と比べて何倍多く使われたか |

言葉を選ぶと、年ごとの占有率（総理大臣の帯つき）と、どの会派がよく使ったかが出ます。

## 公開と自動更新（GitHub Pages ＋ GitHub Actions）

`.github/workflows/update.yml` が、毎週月曜 3:17（日本時間）に次を行います。

1. 国会会議録検索システムの API から直近 3 か月を取り直す（保存済みの月は飛ばす。1.5 秒間隔）
   それより前の 12 か月は、API の会議の一覧と突き合わせ、遅れて公開された会議がある月だけを取り直す
2. `run.sh`（集計してページを作る）
3. 変わった `data/raw`・`data/book`・`site/index.html` をコミット
4. `site/index.html` を GitHub Pages に公開

Actions タブの「Run workflow」で手動でも動かせます。`config/`・`scripts/`・テンプレート・`data/raw` を
main に push したときは、取得はせずに集計し直して公開します。

API に Actions から届かなかったときは、保存済みのデータで公開まで行い、実行を失敗扱いにします（GitHub から通知が届きます）。
続くようなら Mac で取得して push してください（push で集計・公開が走ります）:

```sh
python3 scripts/fetch_kokkai.py && git add data/raw && git commit -m "データ取得" && git push
```

### 会議を足したとき（過去分のまとめ取得）

週 1 回の自動更新は、まだ取得していない過去の月を取りに行きません（Actions の実行時間を超えるため）。
`config/meetings.tsv` に会議を足したら、過去分は Mac でまとめて取ります。途中で止めても、もう一度実行すれば続きから取ります。

```sh
git pull
caffeinate -i python3 scripts/fetch_kokkai.py     # スリープさせずに実行。取得済みの月は飛ばす
git pull --no-rebase -X theirs                    # その間に Actions が直近の月を更新していたら、そちらを使う
git add data/raw && git commit -m "過去分を取得" && git push   # push で集計・公開が走る
```

Mac を使わない場合は、Actions タブの Run workflow で「backfill」に印を付けると、90 分ずつ過去分を取ります。

### はじめの設定（1 回だけ）

```sh
cd ~/Documents/develop/national_diet_watcher
git init -b main && git add . && git commit -m "はじめのコミット"
gh repo create national_diet_watcher --public --source=. --push   # gh が無ければ GitHub の画面で作って git remote add / git push
```

その後、GitHub のリポジトリの Settings → Pages → Build and deployment の Source を「GitHub Actions」にし、
Actions タブから「更新と公開」を Run workflow で 1 回動かします（最初の公開と、Actions から API に届くかの確認）。
無料プランで Pages を使うにはリポジトリを公開（public）にする必要があります。

## 使い方（手元で）

```sh
pip install -r requirements.txt          # fugashi + unidic-lite（形態素解析）

# 1. 取得（1.5 秒間隔で API を呼ぶ。途中で止めても続きから再開。保存済みの月は飛ばし、直近 2 か月は取り直す）
python3 scripts/fetch_kokkai.py                         # config/meetings.tsv の全会議（初回は合計 10〜20 時間ほど）
python3 scripts/fetch_kokkai.py --meeting 予算委員会     # 会議を指定

# 2〜4. 集計してページを作る（./run.sh でまとめて実行できます）
python3 scripts/prep.py          # 発言 → 語の集合（data/work/speeches.pkl。初回 3〜4 分、以降は月ごとのキャッシュで約 30 秒）
python3 scripts/build_book.py    # 指標の計算（data/book/<範囲>.json）
python3 scripts/build_topics.py  # 議論の天気図（data/book/topics.json、前回の話題 topics_model.json から学び直す。数分）
python3 scripts/build_debates.py # 党首討論の各回（data/book/党首討論_回.json）
python3 scripts/build_bills.py   # 法案ごとの審議と採決（data/book/bills.json、20 秒ほど）
python3 scripts/build_search.py  # 言葉を探すの索引（site/search/、約 30MB。Git には入れない）
python3 scripts/render_site.py   # site/index.html（図鑑のデータを埋め込んだページ）
```

`site/index.html` はブラウザで直接開けます。「言葉を探す」は索引を読み込むので、手元では
`cd site && python3 -m http.server` で http://localhost:8000/ を開いてください。

## フォルダ

```
scripts/
  fetch_kokkai.py   国会会議録検索システム API → data/raw/<会議名>/YYYY-MM.jsonl.gz（標準ライブラリのみ）
  common.py         パス、取り込む会議、発言者の分類（会派の系統・政府・参考人など）
  terms.py          発言 → 語の集合（形態素解析）
  prep.py           raw → data/work/speeches.pkl
  build_book.py     speeches.pkl → data/book/<範囲>.json（指標の定義はここと docs/methodology.md）
  explore/          試作用（総理ごとの特徴語・政府答弁の言い回し）
  render_site.py    template + JSON → site/index.html
config/
  meetings.tsv            取り込む会議（区分・範囲・会議名・短い発言の基準・一致の仕方）
  committee_groups.tsv    特別委員会を範囲に振り分ける規則（会議名に含む言葉 → 範囲）
  normalize.tsv           表記の置き換え（会議録の表記の変更をそろえる。カ月→か月、国交省→国土交通省 など）
  party_name_parts.txt    会派名の塊の目印（塊の中の名詞を単独の語として数えない）
  stopwords_general.txt   集計から除く一般語（人の手で選んだリスト。見直しはここで）
  stopwords_party.txt     会派の特徴からだけ除く語
  procedural_terms.txt    委員会で議事進行とみなす発言の目印
  parties.tsv             会派名 → 系統のまとめ方
site/template.html  ページ（HTML/CSS/JS。__DATA__ に JSON が入る）
site/img/           写真（出典と加工の説明は site/img/README.md）と和紙の模様
site/font/          見出しの書体（しっぽり明朝の抜き出し、OFL）
data/raw/           取得した会議録（約 360MB、2015〜。自動更新のため Git に入れる）
data/work/          中間ファイル（Git 対象外。terms_cache/ は形態素解析の月ごとのキャッシュ）
data/book/          集計結果
docs/               方法・分かったこと・これから
.github/workflows/  定期更新と公開
CLAUDE.md           作業を引き継ぐときの要点
```

## データの出典

[国会会議録検索システム](https://kokkai.ndl.go.jp/)（国立国会図書館）の検索用 API。
