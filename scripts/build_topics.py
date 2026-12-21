#!/usr/bin/env python3
"""議論の天気図: 全発言を話題に自動で分け、話題ごとの大きさと勢いを出す → data/book/topics.json

1. 語: 全期間で DF_MIN 発言以上・全発言の DF_MAX 以下の語（除外の判定は build_book.py と同じ）のうち、
   範囲（委員会）ごとの出方が偏っている語（KL ダイバージェンス ≥ KL_MIN）。どの委員会でも同じように出る
   話し方・手続きの言葉（「部分」「段階」「自分」など）を除くため
2. 話題: 発言×語（TF-IDF、発言ごとに長さ 1）を NMF で K 個に分ける。SAMPLE 発言で学習し、全発言に当てる
3. 前回の話題との対応づけ: data/book/topics_model.json（前回の話題ごとの言葉の重み）があれば、それを出発点に学習し、
   学習後に前回の話題と言葉の重みのコサイン類似度で 1 対 1 に対応づける（ハンガリー法）。MATCH_MIN 以上なら
   前回の番号を引き継ぎ、未満なら新しい番号を振る
4. 大きさと勢い: 1 発言を合計 1 として話題に配り、12 か月の移動合計で「発言に占める割合」を月ごとに出す。
   勢い = 直近 12 か月の割合 ÷ 1〜4 年前（その前の 36 か月）の割合の平均

numpy・scipy・scikit-learn が要る。
"""
from __future__ import annotations

import collections
import json
import time

import numpy as np
import scipy.sparse as sp
from scipy.optimize import linear_sum_assignment
from sklearn.decomposition import NMF, non_negative_factorization

from build_book import ALL_SCOPE, load, make_bad
from common import BOOK, read_list

K = 80             # 話題の数
SAMPLE = 200000    # 学習に使う発言の数（乱数の種は固定）
SEED = 0
DF_MIN, DF_MAX = 300, 0.06
KL_MIN = 0.25
MAX_ITER = 300
TOP_SAVE = 300     # topics_model.json に残す、話題ごとの言葉の数
MATCH_MIN = 0.3    # 前回の話題の番号を引き継ぐコサイン類似度の下限
PROVISIONAL = 2    # 直近のこの月数は会議録が出そろっていない可能性がある（ページで注意を出す）
MODEL = BOOK / "topics_model.json"


def months_between(a: str, b: str) -> list[str]:
    y, m = int(a[:4]), int(a[5:7])
    out = []
    while f"{y:04d}-{m:02d}" <= b:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def vocabulary(S):
    bad, pstop = make_bad(), read_list("stopwords_party.txt")
    N = len(S)
    df = collections.Counter()
    for s in S:
        df.update(s[5])
    V0 = [t for t, c in df.items() if DF_MIN <= c <= DF_MAX * N and not bad(t) and t not in pstop]
    scopes = sorted({s[7] for s in S})
    SC = {c: i for i, c in enumerate(scopes)}
    base = np.bincount([SC[s[7]] for s in S], minlength=len(scopes)).astype(float)
    base /= base.sum()
    VI = {t: i for i, t in enumerate(V0)}
    cnt = np.zeros((len(V0), len(scopes)))
    for s in S:
        c = SC[s[7]]
        for t in s[5]:
            j = VI.get(t)
            if j is not None:
                cnt[j, c] += 1
    p = (cnt + 0.5) / (cnt + 0.5).sum(1, keepdims=True)
    kl = (p * np.log(p / base)).sum(1)
    return [t for t, k in zip(V0, kl) if k >= KL_MIN]


def matrix(S, V):
    VI = {t: i for i, t in enumerate(V)}
    rows, cols = [], []
    for i, s in enumerate(S):
        ids = [VI[t] for t in s[5] if t in VI]
        rows += [i] * len(ids)
        cols += ids
    X = sp.csr_matrix((np.ones(len(rows), dtype=np.float32), (rows, cols)), shape=(len(S), len(V)))
    idf = np.log(len(S) / np.maximum(np.asarray(X.sum(0)).ravel(), 1)).astype(np.float32)
    X = X @ sp.diags(idf)
    norm = np.sqrt(np.asarray(X.multiply(X).sum(1)).ravel())
    norm[norm == 0] = 1
    return (sp.diags(1 / norm) @ X).tocsr()


def main():
    t0 = time.time()
    S = load(ALL_SCOPE)
    V = vocabulary(S)
    VI = {t: i for i, t in enumerate(V)}
    X = matrix(S, V)
    print(f"話題: 発言 {len(S)}・語 {len(V)}（{time.time() - t0:.0f} 秒）", flush=True)
    rng = np.random.default_rng(SEED)
    Xs = X[rng.choice(X.shape[0], min(SAMPLE, X.shape[0]), replace=False)]

    # 前回の話題を出発点にする
    prev = json.loads(MODEL.read_text(encoding="utf-8")) if MODEL.exists() else None
    if prev and len(prev["topics"]) == K:
        H0 = np.full((K, len(V)), 1e-6, dtype=np.float32)   # X と同じ型にする
        for k, t in enumerate(prev["topics"]):
            for w, v in t["words"]:
                if w in VI:
                    H0[k, VI[w]] = v
        W0, _, _ = non_negative_factorization(Xs, H=H0, n_components=K, init="custom", update_H=False,
                                              max_iter=200, random_state=SEED)
        W0 = np.maximum(W0, 1e-6).astype(np.float32)
        nmf = NMF(K, init="custom", max_iter=MAX_ITER, random_state=SEED)
        nmf.fit(Xs, W=W0, H=H0)
        how = "前回の話題から"
    else:
        nmf = NMF(K, init="nndsvda", max_iter=MAX_ITER, random_state=SEED)
        nmf.fit(Xs)
        how = "はじめから"
    H = nmf.components_
    print(f"話題: 学習（{how}、{time.time() - t0:.0f} 秒）", flush=True)

    # 前回の番号との対応づけ
    ids, sims = list(range(K)), [None] * K
    next_id = K
    if prev:
        words = sorted({w for t in prev["topics"] for w, _ in t["words"]} | set(V))
        WI = {w: i for i, w in enumerate(words)}
        P = np.zeros((len(prev["topics"]), len(words)))
        for k, t in enumerate(prev["topics"]):
            for w, v in t["words"]:
                P[k, WI[w]] = v
        Q = np.zeros((K, len(words)))
        Q[:, [WI[w] for w in V]] = H
        Pn = P / (np.linalg.norm(P, axis=1, keepdims=True) + 1e-12)
        Qn = Q / (np.linalg.norm(Q, axis=1, keepdims=True) + 1e-12)
        sim = Qn @ Pn.T
        r, c = linear_sum_assignment(-sim)
        next_id = prev.get("next_id", len(prev["topics"]))
        ids = [None] * K
        for i, j in zip(r, c):
            if sim[i, j] >= MATCH_MIN:
                ids[i], sims[i] = prev["topics"][j]["id"], round(float(sim[i, j]), 3)
        for i in range(K):
            if ids[i] is None:
                ids[i], next_id = next_id, next_id + 1
        kept = sum(1 for x in sims if x is not None)
        print(f"話題: 前回の番号を引き継いだ話題 {kept}/{K}（類似度の中央値 "
              f"{np.median([x for x in sims if x is not None] or [0]):.2f}）", flush=True)

    # 全発言に当てる
    W = nmf.transform(X).astype(np.float32)
    rs = W.sum(1, keepdims=True)
    rs[rs == 0] = 1
    W /= rs
    months = months_between(min(s[0] for s in S)[:7], max(s[0] for s in S)[:7])
    MI = {m: i for i, m in enumerate(months)}
    mi = np.array([MI[s[0][:7]] for s in S])
    T = np.zeros((len(months), K))
    np.add.at(T, mi, W)
    n = np.bincount(mi, minlength=len(months)).astype(float)

    def roll(a, w=12):
        c = np.cumsum(np.vstack([np.zeros((1,) + a.shape[1:]), a]), 0)
        return c[w:] - c[:-w]

    R = roll(T) / np.maximum(roll(n[:, None]), 1)          # 行 i = months[i + 11] までの 12 か月
    rm = months[11:]

    def at(i):
        b = R[max(0, i - 48):i - 11].mean(0) if i >= 12 else R[:i + 1].mean(0)
        return R[i], np.log(np.maximum(R[i], 1e-9) / np.maximum(b, 1e-9))

    now, mom = at(len(rm) - 1)
    was, mom_was = at(len(rm) - 7)
    L = len(months)
    scopes = list(dict.fromkeys(s[7] for s in S))
    SI = {c: i for i, c in enumerate(scopes)}
    si = np.array([SI[s[7]] for s in S])
    cur, base = mi >= L - 12, (mi >= L - 48) & (mi < L - 12)

    def by_scope(mask):
        A = np.zeros((len(scopes), K))
        np.add.at(A, si[mask], W[mask])
        return A

    Tc, Tb = by_scope(cur), by_scope(base)
    topics = []
    for k in np.argsort(ids):
        top = np.argsort(-H[k])
        topics.append({"id": int(ids[k]), "match": sims[k], "w": [V[i] for i in top[:10]],
                       "now": round(float(now[k]) * 100, 3), "mom": round(float(mom[k]), 3),
                       "was": round(float(was[k]) * 100, 3), "mom_was": round(float(mom_was[k]), 3),
                       "series": [round(float(x) * 100, 3) for x in R[:, k]],
                       "cur": [round(float(x), 1) for x in Tc[:, k]], "base": [round(float(x), 1) for x in Tb[:, k]]})
    out = {"months": rm, "scopes": scopes, "topics": topics, "n_cur": int(cur.sum()), "n_base": int(base.sum()),
           "cur_from": months[L - 12], "base_from": months[L - 48], "base_to": months[L - 13],
           "provisional_from": months[L - PROVISIONAL], "last": max(s[0] for s in S),
           "k": K, "vocab": len(V), "how": how}
    (BOOK / "topics.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    model = {"k": K, "next_id": next_id,
             "topics": [{"id": int(ids[k]), "words": [[V[i], round(float(H[k, i]), 5)] for i in np.argsort(-H[k])[:TOP_SAVE]]}
                        for k in np.argsort(ids)]}
    MODEL.write_text(json.dumps(model, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    o = sorted(topics, key=lambda t: -t["mom"])
    print(f"話題: {K} → data/book/topics.json（{time.time() - t0:.0f} 秒）")
    print("  伸びている: " + " / ".join("・".join(t["w"][:3]) for t in o[:5]))
    print("  縮んでいる: " + " / ".join("・".join(t["w"][:3]) for t in o[::-1][:5]))


if __name__ == "__main__":
    main()
