#!/usr/bin/env python3
"""data/work/speeches.pkl → data/book/<範囲>.json（キーワード図鑑のデータ）

    python3 scripts/build_book.py              # 全範囲（本会議・予算委員会・両方）
    python3 scripts/build_book.py --scope 本会議
    python3 scripts/build_book.py --scope 予算委員会 --candidates   # 語の候補を上から 400 個表示（除外語の見直し用）

指標の定義は docs/methodology.md を参照。
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import math
import pickle
import re

from common import BOOK, NOT_PARTY, SCOPES, WORK, read_list

N_WORDS = 120          # 図鑑に載せる語の数
MIN_TOTAL = 40         # 全期間でこの件数未満の語は候補にしない
FLAT_RATIO = 1.45      # 年ごとの占有率の「最大 ÷ 平均」がこれ未満の語は、どの年にも出る一般語として除く
SUBSUME = 0.7          # 短い語の発言の 7 割以上に、それを含む長い語も出るなら、長い語だけ残す
LONG, HOT, NOW = 4, 0.5, 0.5   # 熱かった年数の区切り／「熱かった年」の基準（最大比）／今の勢いの区切り
PARTY_MIN = 30         # 会派の比較に出す最少発言数（100 未満はページで「参考」と表示）
PARTY_MIN_O = 12       # 会派の特徴語に必要な最少件数
ERA_TOP = 20           # 総理大臣の時期ごとに出す特徴語の数
ERA_MIN_O = 12         # 時期の特徴語に必要な最少件数


def load(scope: str):
    proc = read_list("procedural_terms.txt")
    S = pickle.load(open(WORK / "speeches.pkl", "rb"))
    return [s for s in S if (scope == "両方" or s[6] == scope) and not (s[6] != "本会議" and proc & set(s[5]))]


def prime_ministers(S, years, last):
    """会議録で「内閣総理大臣」として発言した人と日付から、総理の在任時期（の近似）を作る。"""
    pm = collections.defaultdict(list)
    for s in S:
        if s[3] == "内閣総理大臣":
            pm[s[2]].append(s[0])
    pms = sorted([min(v), max(v), k] for k, v in pm.items())
    eras = []
    for i, (a, b, k) in enumerate(pms):
        eras.append({"name": k, "from": years[0] + "-01-01" if i == 0 else a,
                     "to": pms[i + 1][0] if i + 1 < len(pms) else last, "first": a, "last": b})
    return eras


def build(scope: str, show_candidates: bool = False) -> dict:
    S = load(scope)
    years = sorted({s[0][:4] for s in S})
    last = max(s[0] for s in S)
    recent_from = (dt.date.fromisoformat(last) - dt.timedelta(days=365)).isoformat()
    ny = collections.Counter(s[0][:4] for s in S)
    n_recent = sum(1 for s in S if s[0] > recent_from)

    # ---- 除外のルール ----
    stop = read_list("stopwords_general.txt")
    pstop = read_list("stopwords_party.txt")
    groups = {s[4] for s in S if s[4]}
    name_prefix = {nm[:L] for nm in {s[2] for s in S} for L in (2, 3)}   # 発言者名の先頭 2〜3 字（姓の代わり）

    def bad(t: str) -> bool:
        if t in stop or len(t) < 2:
            return True
        if "御指摘" in t or t.startswith("御") or t.startswith("議員御") or t.startswith("今後とも"):
            return True
        if len(t) >= 3 and any(t in g for g in groups):              # 会派名の一部
            return True
        if "無所属" in t or "委員会" in t or "法律案" in t or "党" in t:
            return True
        if re.fullmatch(r"[ぁ-んー]+|[0-9０-９一二三四五六七八九十百千万億兆]+.*|.*[0-9０-９]+.*", t):
            return True
        if t in name_prefix:                                          # 人名（姓）らしい語
            return True
        if any(t.startswith(p) and re.fullmatch(r"(内閣|政権|総理|首相|総裁|政治|氏|議員|大臣|君)+", t[len(p):])
               for p in name_prefix if len(p) >= 2):                  # 「〇〇内閣」「〇〇総理」など
            return True
        return False

    # ---- 数える ----
    dfy = collections.defaultdict(collections.Counter)                                   # 語 → 年 → 発言数
    spk = collections.defaultdict(lambda: collections.defaultdict(set))                  # 語 → 年 → 話した人
    fam_y = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))  # 語 → 系統 → 年
    fam_n = collections.defaultdict(collections.Counter)                                 # 系統 → 年 → 発言数
    recent = collections.Counter()
    docs = collections.defaultdict(set)
    for i, s in enumerate(S):
        y, f = s[0][:4], s[1] or "（会派なし）"
        fam_n[f][y] += 1
        for t in s[5]:
            dfy[t][y] += 1
            spk[t][y].add(s[2])
            fam_y[t][f][y] += 1
            docs[t].add(i)
            if s[0] > recent_from:
                recent[t] += 1

    cand = [t for t, c in dfy.items() if sum(c.values()) >= MIN_TOTAL and not bad(t)]
    share = {t: [dfy[t][y] / ny[y] for y in years] for t in cand}
    cand = [t for t in cand if max(share[t]) / (sum(share[t]) / len(years)) >= FLAT_RATIO]
    drop = {a for a in cand for b in cand if a != b and a in b and len(docs[a] & docs[b]) >= SUBSUME * len(docs[a])}
    cand = [t for t in cand if t not in drop]

    rows = []
    for t in cand:
        ys = share[t]
        now = recent[t] / n_recent
        rows.append((t, ys, now, max(max(ys), now)))
    # 大きさ（最大の占有率）と、時期による変化の大きさ（1 − 最小/最大）の両方が大きい語を上に
    rows.sort(key=lambda r: -r[3] * (1 - min(r[1]) / max(max(r[1]), 1e-9)) ** 0.5)
    if show_candidates:
        print(" ".join(r[0] for r in rows[:400]))
        raise SystemExit

    words = []
    for t, ys, now, peak in rows[:N_WORDS]:
        hot = sum(1 for v in ys if v >= HOT * peak)
        mom = now / peak
        kind = ("定番" if mom >= NOW else "下火") if hot >= LONG else ("新興" if mom >= NOW else "一過性")
        words.append({"k": t, "share": [round(v * 10000) for v in ys], "now": round(now * 10000),
                      "speakers": [len(spk[t][y]) for y in years], "n": [dfy[t][y] for y in years],
                      "peak_year": years[max(range(len(ys)), key=lambda i: ys[i])],
                      "hot": hot, "momentum": round(mom, 3), "kind": kind})

    # ---- 会派の系統ごとの特徴: 同じ年の全体の割合から見込まれる件数と比べる ----
    fams = [f for f, c in sorted(fam_n.items(), key=lambda kv: -sum(kv[1].values()))
            if sum(c.values()) >= PARTY_MIN and f not in NOT_PARTY]

    def lift(t, f):
        O = sum(fam_y[t][f].values())
        E = sum(fam_n[f][y] * dfy[t][y] / ny[y] for y in years)
        return O, E

    party = []
    for f in fams:
        sc = []
        for t in cand:
            O, E = lift(t, f)
            if O < PARTY_MIN_O or t in pstop or any(t in g for g in groups):
                continue
            sc.append(((O - E) / math.sqrt(E + 1), t, O, (O + 1) / (E + 1)))
        sc.sort(reverse=True)
        yrs = [y for y in years if fam_n[f][y] > 0]
        party.append({"f": f, "n": sum(fam_n[f].values()), "years": [yrs[0], yrs[-1]],
                      "top": [{"k": t, "lift": round(l, 2), "o": O} for z, t, O, l in sc[:15]]})
    for w in words:
        w["fam"] = {}
        for f in fams:
            O, E = lift(w["k"], f)
            if E >= 3 or O >= 3:
                w["fam"][f] = [O, round((O + 1) / (E + 1), 2)]

    # ---- 総理大臣の時期ごとの特徴: その時期以外の割合から見込まれる件数と比べる ----
    eras = prime_ministers(S, years, last)

    def era_of(d):
        for e in reversed(eras):
            if d >= e["from"]:
                return e["name"]
        return eras[0]["name"]

    era_n = collections.Counter()
    era_c = collections.defaultdict(collections.Counter)    # 語 → 時期 → 発言数
    cset = set(cand)
    for s in S:
        e = era_of(s[0])
        era_n[e] += 1
        for t in s[5]:
            if t in cset:
                era_c[t][e] += 1
    N = len(S)
    era = []
    for e in eras:
        k, ne = e["name"], era_n[e["name"]]
        sc = []
        for t in cand:
            O, tot = era_c[t][k], sum(era_c[t].values())
            if O < ERA_MIN_O or t in pstop or N == ne:
                continue
            E = ne * (tot - O) / (N - ne)
            sc.append(((O - E) / math.sqrt(E + 1), t, O, (O + 1) / (E + 1)))
        sc.sort(reverse=True)
        era.append({"name": k, "from": e["from"], "to": e["to"], "n": ne,
                    "top": [{"k": t, "lift": round(l, 1), "o": O} for z, t, O, l in sc[:ERA_TOP]]})

    return {"scope": scope, "years": years, "year_n": [ny[y] for y in years], "recent_from": recent_from,
            "last": last, "n": len(S), "eras": eras, "era_top": era,
            "rules": {"long_years": LONG, "hot_ratio": HOT, "now_ratio": NOW},
            "words": words, "party": party, "fams": fams}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=SCOPES)
    ap.add_argument("--candidates", action="store_true")
    a = ap.parse_args()
    BOOK.mkdir(parents=True, exist_ok=True)
    for sc in [a.scope] if a.scope else SCOPES:
        d = build(sc, a.candidates)
        (BOOK / f"{sc}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        kinds = collections.Counter(w["kind"] for w in d["words"])
        print(f"{sc}: 発言 {d['n']} 件・{len(d['words'])} 語 {dict(kinds)}・会派 {len(d['party'])}")
        for e in d["era_top"]:
            print(f"  {e['name']}: " + "・".join(t["k"] for t in e["top"][:10]))


if __name__ == "__main__":
    main()
