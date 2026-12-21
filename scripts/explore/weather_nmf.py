# 試し: 議論の天気図 1/3 話題を自動で分ける（NMF）。python3 scripts/explore/weather_nmf.py [話題の数 80] [KL の下限 0.25]
#   numpy・scipy・scikit-learn が要る。メモリ 4GB・5 分ほど。出力 data/work/nmf<話題の数>.pkl
import collections, sys, time, pickle, numpy as np, scipy.sparse as sp
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))  # scripts/
import build_book as B
from common import read_list
from sklearn.decomposition import NMF
K = int(sys.argv[1]) if len(sys.argv) > 1 else 50
t0 = time.time()
S = B.load("全体"); bad = B.make_bad(); pstop = read_list("stopwords_party.txt")
EXTRA = set("緑風 新選 所属 本当 伺い お考え 自由 朗読 案文 各派 決議 お聞き 聞き お話 資料 パネル 先ほど 人たち 中道 お尋ね".split())
N = len(S)
df = collections.Counter(); [df.update(s[5]) for s in S]
V0 = [t for t, c in df.items() if 300 <= c <= 0.06 * N and not bad(t) and t not in pstop and t not in EXTRA]
# どの委員会でも同じ割合で出る言葉（話し方・手続き）を除く: 範囲ごとの出方と発言数の比の KL ダイバージェンスが小さい語
scopes = sorted({s[7] for s in S}); SC = {c: i for i, c in enumerate(scopes)}
base = np.bincount([SC[s[7]] for s in S], minlength=len(scopes)).astype(float); base /= base.sum()
V0I = {t: i for i, t in enumerate(V0)}; cnt = np.zeros((len(V0), len(scopes)))
for s in S:
    c = SC[s[7]]
    for t in s[5]:
        j = V0I.get(t)
        if j is not None: cnt[j, c] += 1
p = (cnt + 0.5) / (cnt + 0.5).sum(1, keepdims=True)
kl = (p * np.log(p / base)).sum(1)
KL_MIN = float(sys.argv[2]) if len(sys.argv) > 2 else 0.25
V = [t for t, k in zip(V0, kl) if k >= KL_MIN]
gone = sorted([(k, t) for t, k in zip(V0, kl) if k < KL_MIN], key=lambda x: -df[x[1]])
print("除いた語", len(gone), "例:", "・".join(t for k, t in gone[:80]), flush=True)
print("残した中で偏りの小さい語:", "・".join(t for k, t in sorted([(k, t) for t, k in zip(V0, kl) if k >= KL_MIN])[:40]), flush=True)
VI = {t: i for i, t in enumerate(V)}
rows, cols = [], []
for i, s in enumerate(S):
    ids = [VI[t] for t in s[5] if t in VI]; rows += [i] * len(ids); cols += ids
X = sp.csr_matrix((np.ones(len(rows), dtype=np.float32), (rows, cols)), shape=(N, len(V)))
del rows, cols
idf = np.log(N / np.asarray(X.sum(0)).ravel()).astype(np.float32)
X = X @ sp.diags(idf)
norm = np.sqrt(np.asarray(X.multiply(X).sum(1)).ravel()); norm[norm == 0] = 1
X = sp.diags(1 / norm) @ X; X = X.tocsr()
print(f"発言 {N}・語 {len(V)}・nnz {X.nnz} {time.time()-t0:.0f}秒", flush=True)
rng = np.random.default_rng(0); samp = rng.choice(N, 200000, replace=False)
nmf = NMF(K, init="nndsvda", max_iter=300, random_state=0, alpha_W=0.0, l1_ratio=0)
nmf.fit(X[samp]); print(f"学習 {time.time()-t0:.0f}秒", flush=True)
W = nmf.transform(X).astype(np.float32); print(f"全件 {time.time()-t0:.0f}秒", flush=True)
H = nmf.components_
meta = [(s[0], s[1], s[6], s[7]) for s in S]   # 日付・会派・区分・範囲
pickle.dump({"V": V, "H": H, "W": W, "meta": meta}, open(f"data/work/nmf{K}.pkl", "wb"), protocol=4)
for k in range(K):
    top = np.argsort(-H[k])[:12]
    print(k, round(float(W[:, k].sum() / N * 100), 2), "・".join(V[i] for i in top))
print("done", f"{time.time()-t0:.0f}秒")
