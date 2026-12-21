# 試し: 議論の天気図 2/3 話題ごとの 12 か月移動の割合と勢い（data/work/nmf80.pkl → data/work/mom.pkl）
import pickle, numpy as np, collections, json, sys
d = pickle.load(open("data/work/nmf80.pkl", "rb")); V, H, W, meta = d["V"], d["H"], d["W"], d["meta"]
K = H.shape[0]
rs = W.sum(1, keepdims=True); rs[rs == 0] = 1; Wn = W / rs          # 1 発言 = 合計 1 を話題に配る
ms = sorted({m[0][:7] for m in meta}); y0, y1 = int(ms[0][:4]), int(ms[-1][:4])
months = [f"{y}-{mm:02d}" for y in range(y0, y1 + 1) for mm in range(1, 13) if ms[0] <= f"{y}-{mm:02d}" <= ms[-1]]
MI = {m: i for i, m in enumerate(months)}
mi = np.array([MI[m[0][:7]] for m in meta])
T = np.zeros((len(months), K)); n = np.bincount(mi, minlength=len(months)).astype(float)
np.add.at(T, mi, Wn)
# 12 か月の移動合計で割合（会期の有無をならす）
def roll(a, w=12):
    c = np.cumsum(np.vstack([np.zeros((1,) + a.shape[1:]), a]), 0); return c[w:] - c[:-w]
R = roll(T) / roll(n[:, None])
rm = months[11:]
cur, prev6, base = R[-1], R[-7], R[-1 - 12 - 36:-1 - 12].mean(0)   # 今・半年前・その前の3年（1〜4年前）の平均
mom = np.log(cur / base)
label = [" ・".join(V[i] for i in np.argsort(-H[k])[:4]) for k in range(K)]
o = np.argsort(-mom)
print("直近12か月:", rm[-1], " 比べる期間:", rm[-1-12-36], "〜", rm[-1-12-1])
print("▲ 伸びている"); [print(f"  {mom[k]:+.2f} 今{cur[k]*100:.2f}% 前{base[k]*100:.2f}%  {label[k]}") for k in o[:15]]
print("▼ 縮んでいる"); [print(f"  {mom[k]:+.2f} 今{cur[k]*100:.2f}% 前{base[k]*100:.2f}%  {label[k]}") for k in o[::-1][:12]]
pickle.dump({"months": rm, "R": R, "label": label, "T": T, "n": n, "allmonths": months}, open("data/work/mom.pkl", "wb"))
