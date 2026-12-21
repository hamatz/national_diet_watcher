#!/usr/bin/env python3
"""党首討論（国家基本政策委員会合同審査会）を、回ごと・人ごとにまとめる → data/book/党首討論_回.json

各回（日付）について、発言した人（総理・各党の党首）ごとに:
    会派の系統、発言数、字数、その人がその回に使った特徴的な語、会議録の該当箇所へのリンク
特徴的な語: その人のその回の発言のうち語を含む数 × log(党首討論の全発言数 ÷ 語を含む発言数) が大きい順に 8 語
（その回にその人がよく使い、党首討論全体ではあまり使われない語）。除外の判定は build_book.py と同じ。
"""
from __future__ import annotations

import collections
import json
import math

from build_book import make_bad
from common import BOOK, MEETINGS, RAW, read_list, read_parties, family
from prep import cache_path, load_cache, rows

KIND = "党首討論"
N_WORDS = 8
URL = "https://kokkai.ndl.go.jp/txt/{issue}/{order}"


def main():
    parties = read_parties()
    bad = make_bad()
    pstop = read_list("stopwords_party.txt")
    speeches = []
    for m, cfg in MEETINGS.items():
        if cfg["kind"] != KIND or not (RAW / m).is_dir():
            continue
        for p in sorted((RAW / m).glob("*.jsonl.gz")):
            tm = load_cache(p, cache_path(m, p)) or {}
            for r, sp, pos, role in rows(p, m, cfg):
                speeches.append({"date": r["date"], "issue": r["issueID"], "order": r["speechOrder"],
                                 "speaker": r["speaker"], "pos": pos, "len": len(sp),
                                 "fam": family(r.get("speakerGroup"), pos, role, parties) or "",
                                 "terms": set(tm.get(r["speechID"], ()))})
    if not speeches:
        print("党首討論のデータがありません")
        return
    N = len(speeches)
    df = collections.Counter(t for s in speeches for t in s["terms"])
    by = collections.defaultdict(lambda: collections.defaultdict(list))   # 日付 → 人 → 発言
    for s in speeches:
        by[s["date"]][s["speaker"]].append(s)
    sessions = []
    for d in sorted(by):
        people = []
        for who, ss in sorted(by[d].items(), key=lambda kv: min(x["order"] for x in kv[1])):
            tf = collections.Counter(t for s in ss for t in s["terms"] if not bad(t) and t not in pstop)
            sc = sorted(tf, key=lambda t: (-tf[t] * math.log(N / df[t]), t))
            people.append({"name": who, "pm": any(s["pos"] == "内閣総理大臣" for s in ss),
                           "fam": "政府" if any(s["pos"] == "内閣総理大臣" for s in ss) else ss[0]["fam"],
                           "n": len(ss), "chars": sum(s["len"] for s in ss),
                           "words": sc[:N_WORDS],
                           "links": [URL.format(issue=s["issue"], order=s["order"]) for s in ss]})
        sessions.append({"date": d, "people": people})
    out = {"n": N, "sessions": sessions}
    (BOOK / "党首討論_回.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"党首討論: {len(sessions)} 回・{N} 発言 → data/book/党首討論_回.json")
    for s in sessions[-3:]:
        print(" ", s["date"], " / ".join(f"{p['name']}（{p['fam']}）{'・'.join(p['words'][:5])}" for p in s["people"]))


if __name__ == "__main__":
    main()
