# 試し: 話題（キーワード）ごとに、各党がその話題を話すとき特に一緒に使う言葉（2026-12-21）
#   python3 scripts/explore/party_topics.py [補正の強さ 0〜1、既定 0.5]   numpy・scipy が要る。メモリ 4GB ほど
# 見込み = その党のその話題の発言数 × 話題での語の割合（全党）×（その党がふだんその語を使う度合い）^補正
# 補正 0 だと党のいつもの言葉が混ざり、1 だと話題と関係の薄い言葉が浮く。0.5 が読みやすかった
import collections, sys, json, time, gc, numpy as np, scipy.sparse as sp
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))  # scripts/
import build_book as B
from common import read_list, NOT_PARTY
t0 = time.time()
S = B.load("全体"); bad = B.make_bad(); pstop = read_list("stopwords_party.txt")
M = [s for s in S if s[1] and s[1] not in NOT_PARTY]
parties = [f for f, n in collections.Counter(s[1] for s in M).most_common() if n >= 3000]
M = [s for s in M if s[1] in parties]
del S; gc.collect()
df = collections.Counter(); [df.update(s[5]) for s in M]
EXTRA = set("緑風 新選 所属 本当 伺い お考え 自由 朗読 案文 各派 決議 お聞き 聞き お話 資料 パネル 先ほど 人たち 中道 お尋ね 委員 質問 答弁 大臣 総理 政府 議論".split())   # 試しのための追加の除外（会派名のかけら・口癖・手続き）
V = [t for t, c in df.items() if c >= 50 and not bad(t) and t not in pstop and t not in EXTRA]
VI = {t: i for i, t in enumerate(V)}
K = [t for t in V if df[t] >= 300]; KI = np.array([VI[t] for t in K])
rows, cols = [], []
for i, s in enumerate(M):
    ids = [VI[t] for t in s[5] if t in VI]; rows += [i] * len(ids); cols += ids
X = sp.csr_matrix((np.ones(len(rows), dtype=np.float32), (rows, cols)), shape=(len(M), len(V)))
del rows, cols
pa = np.array([parties.index(s[1]) for s in M]); ntot = [int((pa == p).sum()) for p in range(len(parties))]
del M; gc.collect()
Xk = X[:, KI].T.tocsr()
nall = np.asarray(Xk.sum(1)).ravel()
Call = (Xk @ X).tocsr(); Call.sort_indices()
R = sp.diags(1 / nall) @ Call; R = R.tocsr(); R.sort_indices()
print(f"語 {len(V)}・キーワード {len(K)}・全体 nnz {Call.nnz} {time.time()-t0:.0f}秒", flush=True)
TOP = 8; MIN_O = 8
TILT = float(sys.argv[1]) if len(sys.argv) > 1 else 0.5
out = {k: {} for k in K}
for p in range(len(parties)):
    m = sp.diags((pa == p).astype(np.float32))
    Xkp = Xk @ m
    nk = np.asarray(Xkp.sum(1)).ravel()
    Cp = (Xkp @ X).tocsr(); Cp.sort_indices()
    # 見込み = その党のその話題の発言数 × 話題での語の割合（全党）× その党がふだんその語を使う度合い（全体比）
    rp = np.asarray(X[pa == p].sum(0)).ravel() / ntot[p]; rt = np.asarray(X.sum(0)).ravel() / X.shape[0]
    tilt = ((rp + 1 / ntot[p]) / (rt + 1 / X.shape[0])) ** TILT
    Ep = sp.diags(nk) @ R.multiply(Cp > 0) @ sp.diags(tilt); Ep = Ep.tocsr(); Ep.sort_indices()
    assert (Ep.indices == Cp.indices).all()
    O, E = Cp.data, Ep.data
    z = (O - E) / np.sqrt(E + 1); z[O < MIN_O] = -1e9
    for r in range(len(K)):
        if nk[r] < 30: continue
        a, b = Cp.indptr[r], Cp.indptr[r + 1]
        if b == a: continue
        idx = np.argpartition(-z[a:b], min(TOP * 3, b - a - 1))[:TOP * 3] if b - a > TOP * 3 else np.arange(b - a)
        idx = idx[np.argsort(-z[a:b][idx])]
        k = K[r]; words = []
        for j in idx:
            if z[a + j] <= 0: break
            t = V[Cp.indices[a + j]]
            if t in k or k in t: continue
            words.append([t, round(float((O[a + j] + 1) / (E[a + j] + 1)), 1), int(O[a + j])])
            if len(words) >= TOP: break
        out[k][parties[p]] = {"n": int(nk[r]), "w": words}
    print(parties[p], f"{time.time()-t0:.0f}秒", flush=True)
    del Cp, Ep, Xkp, z; gc.collect()
json.dump({"parties": parties, "ntot": ntot, "nall": {k: int(n) for k, n in zip(K, nall)}, "topics": out},
          open(f"data/work/topics_{TILT}.json", "w"), ensure_ascii=False)
print("done", f"{time.time()-t0:.0f}秒")
