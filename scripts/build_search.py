#!/usr/bin/env python3
"""data/work/speeches.pkl → site/search/（「言葉を探す」の索引）

図鑑（data/book）は範囲ごとに上位 120 語だけを載せる。それ以外の語も、どの範囲（委員会）で、いつ、
どの会派によって話されたかを引けるように、全期間で MIN_TOTAL 発言以上の語すべての件数を書き出す。

    site/search/index.json   年・範囲・会派の一覧、範囲×年の発言数、語の一覧（[語, 発言数]、多い順）
    site/search/w/NN.json    語 → {"c": [[範囲, 年, 発言数], ...], "f": [[会派, 発言数], ...]}（128 個に分ける）

分け方は語の文字コードの FNV-1a（ページの JavaScript と同じ計算）。除外の判定は build_book.py と同じ。
"""
from __future__ import annotations

import collections
import json
import shutil

from build_book import ALL_SCOPE, load, make_bad
from common import NOT_PARTY, SCOPES, SITE

MIN_TOTAL = 20     # 全期間でこの発言数未満の語は載せない
SHARDS = 128


def shard(word: str) -> int:
    """FNV-1a（UTF-16 の単位ごと。JavaScript の charCodeAt と同じ）。"""
    h = 2166136261
    b = word.encode("utf-16-le")
    for i in range(0, len(b), 2):
        h ^= b[i] | (b[i + 1] << 8)
        h = (h * 16777619) & 0xFFFFFFFF
    return h % SHARDS


def main():
    S = load(ALL_SCOPE)
    bad = make_bad()
    years = sorted({s[0][:4] for s in S})
    scopes = [sc for sc in SCOPES if sc != ALL_SCOPE]
    Y, C = {y: i for i, y in enumerate(years)}, {c: i for i, c in enumerate(scopes)}
    kinds = {}
    n = [[0] * len(years) for _ in scopes]
    total = collections.Counter()
    for s in S:
        kinds[s[7]] = s[6]
        n[C[s[7]]][Y[s[0][:4]]] += 1
        total.update(s[5])
    words = sorted((t for t, c in total.items() if c >= MIN_TOTAL and not bad(t)), key=lambda t: -total[t])
    keep = set(words)
    fams = [f for f, _ in collections.Counter(s[1] for s in S if s[1]).most_common() if f not in NOT_PARTY]
    F = {f: i for i, f in enumerate(fams)}

    cells = collections.defaultdict(collections.Counter)   # 語 → (範囲, 年) → 発言数
    fam = collections.defaultdict(collections.Counter)     # 語 → 会派 → 発言数
    for s in S:
        c, y, f = C[s[7]], Y[s[0][:4]], F.get(s[1])
        for t in s[5]:
            if t in keep:
                cells[t][c, y] += 1
                if f is not None:
                    fam[t][f] += 1

    out = SITE / "search"
    if out.exists():
        shutil.rmtree(out)
    (out / "w").mkdir(parents=True)
    index = {"years": years, "scopes": scopes, "kinds": [kinds.get(sc, "") for sc in scopes], "n": n,
             "fams": fams, "min_total": MIN_TOTAL, "words": [[t, total[t]] for t in words]}
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    parts = collections.defaultdict(dict)
    for t in words:
        parts[shard(t)][t] = {"c": [[c, y, v] for (c, y), v in sorted(cells[t].items())],
                              "f": [[f, v] for f, v in fam[t].most_common()]}
    for k, d in parts.items():
        (out / "w" / f"{k:03d}.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")),
                                                 encoding="utf-8")
    size = sum(p.stat().st_size for p in out.rglob("*.json"))
    print(f"site/search/: {len(words)} 語・{len(parts)} ファイル・{size // 1024} KB")


if __name__ == "__main__":
    main()
