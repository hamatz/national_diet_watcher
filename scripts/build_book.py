#!/usr/bin/env python3
"""data/work/speeches.pkl → data/book/<範囲>.json（キーワード図鑑のデータ）

    python3 scripts/build_book.py              # 全範囲（全体と config/meetings.tsv の範囲）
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

from common import ALL_SCOPE, BOOK, MEETINGS, NOT_PARTY, SCOPES, WORK, read_list

N_WORDS = 120          # 図鑑に載せる語の数
MIN_TOTAL = 40         # 全期間でこの件数未満の語は候補にしない
FLAT_RATIO = 1.45      # 年ごとの占有率の「最大 ÷ 平均」がこれ未満の語は、どの年にも出る一般語として除く
SUBSUME = 0.7          # 短い語の発言の 7 割以上に、それを含む長い語も出るなら、長い語だけ残す
LONG, HOT, NOW = 4, 0.5, 0.5   # 熱かった年数の区切り／「熱かった年」の基準（最大比）／今の勢いの区切り
PARTY_MIN = 30         # 会派の比較に出す最少発言数（100 未満はページで「参考」と表示）
PARTY_MIN_O = 12       # 会派の特徴語に必要な最少件数
SCOPE_MIN = 300        # 発言がこれより少ない範囲はページに出さない（まだ取得していない会議など）
SMALL = 10000          # 発言がこれより少ない範囲（党首討論など）は、上の最少件数を発言数に比例して下げる


TITLE_RE = re.compile(r"(内閣|政権|総理|首相|総裁|政治|氏|議員|大臣|君|さん)+")     # 姓 +「内閣」「総理」「さん」など
POST_RE = re.compile(r".{1,4}(大臣|長官|政務官|理事長|検事長|委員長)")             # 姓 +「総務大臣」「理事長」など
SHORT_TITLES = {"大臣", "議員", "総理", "さん", "君", "氏"}                         # 1 字の姓 +（「平大臣」など）


def scaled(base: int, n: int, floor: int) -> int:
    """小さな範囲の最少件数。n が SMALL 以上なら base のまま、未満なら比例して下げる（floor まで）。"""
    return base if n >= SMALL else max(floor, round(base * n / SMALL))
ERA_TOP = 20           # 総理大臣の時期ごとに出す特徴語の数
ERA_MIN_O = 12         # 時期の特徴語に必要な最少件数


_ALL = None


def load(scope: str):
    """範囲の発言。委員会（本会議以外）の議事進行の発言は除く。speeches.pkl は 1 回だけ読む。"""
    global _ALL
    if _ALL is None:
        proc = read_list("procedural_terms.txt")
        S = pickle.load(open(WORK / "speeches.pkl", "rb"))
        _ALL = [s for s in S if not (s[6] != "本会議" and proc & set(s[5]))]
    return _ALL if scope == ALL_SCOPE else [s for s in _ALL if s[7] == scope]


_SPEAKERS = None


def all_speakers() -> set[str]:
    global _SPEAKERS
    if _SPEAKERS is None:
        _SPEAKERS = {s[2] for s in load(ALL_SCOPE)}
    return _SPEAKERS


_BAD = None


def make_bad():
    """図鑑・検索に載せない語の判定（config の除外語・会派名・人名・数字など）。全範囲の発言者と会派名を使う。"""
    global _BAD
    if _BAD is not None:
        return _BAD
    stop = read_list("stopwords_general.txt")
    groups = {s[4] for s in load(ALL_SCOPE) if s[4]}
    names = all_speakers()                                   # 人名の判定は全範囲の発言者で（範囲にいない人の名前も除く）
    name_prefix = {nm[:L] for nm in names for L in (2, 3)}   # 発言者名の先頭 2〜3 字（姓の代わり）
    name_first = {nm[:1] for nm in names}                      # 発言者名の先頭 1 字（1 字の姓の代わり）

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
        if t in name_prefix or t in names:                            # 人名（姓・氏名）らしい語
            return True
        if any(t[:k] in name_prefix and (TITLE_RE.fullmatch(t[k:]) or POST_RE.fullmatch(t[k:]))
               for k in range(2, len(t))):                    # 「〇〇内閣」「〇〇総理」「〇〇総務大臣」など
            return True
        if t[:1] in name_first and t[1:] in SHORT_TITLES:      # 「平大臣」など
            return True
        return False

    _BAD = bad
    return bad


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


def subsumed(S, cand: list[str], dfy) -> set[str]:
    """短い語の発言の SUBSUME 以上に、それを含む長い語も出るなら、短い語を落とす（コロナ → コロナ禍 など）。

    語ごとに発言の集合を持つとメモリが足りないので、「短い語と長い語が同じ発言に出た数」だけを数える。
    """
    cs = set(cand)
    shorter = {}                                    # 長い語 → その中に含まれる短い候補語（数個）
    for b in cand:
        sub = {b[i:j] for i in range(len(b)) for j in range(i + 1, len(b) + 1)} & cs
        sub.discard(b)
        if sub:
            shorter[b] = tuple(sub)
    co = collections.Counter()
    for s in S:
        ts = s[5]
        bs = [b for b in ts if b in shorter]
        if not bs:
            continue
        tset = set(ts)
        for b in bs:
            for a in shorter[b]:
                if a in tset:
                    co[a, b] += 1
    return {a for (a, b), n in co.items() if n >= SUBSUME * sum(dfy[a].values())}


def build(scope: str, show_candidates: bool = False) -> dict | None:
    S = load(scope)
    if len(S) < SCOPE_MIN:
        return None
    min_total, party_min_o, era_min_o = scaled(MIN_TOTAL, len(S), 8), scaled(PARTY_MIN_O, len(S), 4), \
        scaled(ERA_MIN_O, len(S), 4)
    years = sorted({s[0][:4] for s in S})
    last = max(s[0] for s in S)
    recent_from = (dt.date.fromisoformat(last) - dt.timedelta(days=365)).isoformat()
    ny = collections.Counter(s[0][:4] for s in S)
    n_recent = sum(1 for s in S if s[0] > recent_from)

    # ---- 除外のルール ----
    stop = read_list("stopwords_general.txt")
    pstop = read_list("stopwords_party.txt")
    bad = make_bad()
    groups = {s[4] for s in S if s[4]}

    # ---- 数える ----
    # 1 回目: 全部の語の件数だけ。候補（件数と除外ルール）を先に決め、細かい数え方は候補の語だけにする
    # （語の種類は数百万になるので、全部の語について年・会派・話した人を持つとメモリが足りなくなる）
    fam_n = collections.defaultdict(collections.Counter)                                 # 系統 → 年 → 発言数
    total = collections.Counter()
    for s in S:
        fam_n[s[1] or "（会派なし）"][s[0][:4]] += 1
        total.update(s[5])
    cand = [t for t, c in total.items() if c >= min_total and not bad(t)]
    del total
    cset = set(cand)

    # 2 回目: 候補の語だけ、年・会派・話した人・発言ごとに数える
    dfy = collections.defaultdict(collections.Counter)                                   # 語 → 年 → 発言数
    spk = collections.defaultdict(lambda: collections.defaultdict(set))                  # 語 → 年 → 話した人
    fam_y = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))  # 語 → 系統 → 年
    recent = collections.Counter()
    for s in S:
        y, f = s[0][:4], s[1] or "（会派なし）"
        for t in s[5]:
            if t not in cset:
                continue
            dfy[t][y] += 1
            spk[t][y].add(s[2])
            fam_y[t][f][y] += 1
            if s[0] > recent_from:
                recent[t] += 1

    share = {t: [dfy[t][y] / ny[y] for y in years] for t in cand}
    cand = [t for t in cand if max(share[t]) / (sum(share[t]) / len(years)) >= FLAT_RATIO]
    drop = subsumed(S, cand, dfy)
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
            if O < party_min_o or t in pstop or any(t in g for g in groups):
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
    # 総理大臣の時期は全範囲から（総理が発言しない委員会もあるため）
    eras = prime_ministers(load(ALL_SCOPE), years, last)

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
            if O < era_min_o or t in pstop or N == ne:
                continue
            E = ne * (tot - O) / (N - ne)
            sc.append(((O - E) / math.sqrt(E + 1), t, O, (O + 1) / (E + 1)))
        sc.sort(reverse=True)
        era.append({"name": k, "from": e["from"], "to": e["to"], "n": ne,
                    "top": [{"k": t, "lift": round(l, 1), "o": O} for z, t, O, l in sc[:ERA_TOP]]})

    return {"scope": scope, "years": years, "year_n": [ny[y] for y in years], "recent_from": recent_from,
            "last": last, "n": len(S), "eras": eras, "era_top": era,
            "rules": {"long_years": LONG, "hot_ratio": HOT, "now_ratio": NOW, "min_total": min_total},
            "words": words, "party": party, "fams": fams,
            "sources": sources(S)}


def sources(S) -> list[dict]:
    """範囲に入っている会議（範囲・委員会と発言数）。config/meetings.tsv の順。"""
    c = collections.Counter((s[6], s[7]) for s in S)
    order = {sc: i for i, sc in enumerate(SCOPES)}
    return [{"kind": k, "scope": sc, "n": n} for (k, sc), n in sorted(c.items(), key=lambda kv: order.get(kv[0][1], 999))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=SCOPES)
    ap.add_argument("--candidates", action="store_true")
    a = ap.parse_args()
    BOOK.mkdir(parents=True, exist_ok=True)
    for sc in [a.scope] if a.scope else SCOPES:
        d = build(sc, a.candidates)
        if d is None:
            print(f"{sc}: 発言が {SCOPE_MIN} 件未満なので作りません")
            (BOOK / f"{sc}.json").unlink(missing_ok=True)
            continue
        (BOOK / f"{sc}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        kinds = collections.Counter(w["kind"] for w in d["words"])
        print(f"{sc}: 発言 {d['n']} 件・{len(d['words'])} 語 {dict(kinds)}・会派 {len(d['party'])}")
        for e in d["era_top"]:
            print(f"  {e['name']}: " + "・".join(t["k"] for t in e["top"][:10]))


if __name__ == "__main__":
    main()
