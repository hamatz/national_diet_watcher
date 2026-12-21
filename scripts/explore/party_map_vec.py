# 試し: 議員ごとの言葉の使い方の表を作る（政党の言葉の地図）。プロジェクトのフォルダで
#   python3 scripts/explore/party_map_vec.py && python3 scripts/explore/party_map_ana.py（numpy・scipy・scikit-learn が要る）
import pickle, collections, sys, json, numpy as np, scipy.sparse as sp
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))  # scripts/
import build_book as B
from common import read_list, NOT_PARTY
S = B.load("全体")
bad = B.make_bad(); pstop = read_list("stopwords_party.txt")
# 議員の発言だけ（政府・参考人・委員長報告などは除く）
M = [s for s in S if s[1] and s[1] not in NOT_PARTY and s[1] != "政府"]
print("議員の発言", len(M))
# 点 = (議員, 会派)。会派を移った人は別の点
key = lambda s: (s[2], s[1])
cnt = collections.Counter(key(s) for s in M)
pts = [k for k, n in cnt.items() if n >= 150]
P = {k: i for i, k in enumerate(pts)}
print("点（150発言以上）", len(pts))
df = collections.Counter()
for s in M: df.update(s[5])
vocab = [t for t, c in df.items() if c >= 300 and not bad(t) and t not in pstop]
V = {t: i for i, t in enumerate(vocab)}
print("語", len(vocab))
# 観測: 点 × 語 の発言数。見込み: 点の (範囲, 年) の構成 × その (範囲, 年) での語の割合
cell = collections.Counter((s[7], s[0][:4]) for s in M)
cellterm = collections.defaultdict(collections.Counter)
rows, cols = [], []
pcell = collections.defaultdict(collections.Counter)
for s in M:
    c = (s[7], s[0][:4])
    ids = [V[t] for t in s[5] if t in V]
    cellterm[c].update(ids)
    k = key(s)
    if k in P:
        pcell[P[k]][c] += 1
        rows += [P[k]] * len(ids); cols += ids
O = sp.coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(pts), len(vocab))).tocsr().toarray()
cells = list(cell); CI = {c: i for i, c in enumerate(cells)}
R = np.zeros((len(cells), len(vocab)))
for c, ct in cellterm.items():
    for j, v in ct.items(): R[CI[c], j] = v / cell[c]
W = np.zeros((len(pts), len(cells)))
for i, pc in pcell.items():
    for c, v in pc.items(): W[i, CI[c]] = v
E = W @ R
n = W.sum(1, keepdims=True)
np.savez_compressed("data/work/mat.npz", O=O, E=E, n=n)
json.dump({"pts": pts, "vocab": vocab}, open("data/work/meta.json", "w"), ensure_ascii=False)
