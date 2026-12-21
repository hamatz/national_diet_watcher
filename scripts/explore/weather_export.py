# 試し: 議論の天気図 3/3 ページ用の JSON（data/work/weather.json）
import pickle, numpy as np, json
d = pickle.load(open("data/work/nmf80.pkl", "rb")); V, H, W, meta = d["V"], d["H"], d["W"], d["meta"]
m = pickle.load(open("data/work/mom.pkl", "rb")); months, R, n = m["months"], m["R"], m["n"]
K = H.shape[0]
rs = W.sum(1, keepdims=True); rs[rs == 0] = 1; Wn = W / rs
allm = m["allmonths"]; MI = {x: i for i, x in enumerate(allm)}
scopes = list(dict.fromkeys(x[3] for x in meta)); SI = {s: i for i, s in enumerate(scopes)}
mi = np.array([MI[x[0][:7]] for x in meta]); si = np.array([SI[x[3]] for x in meta])
L = len(allm)
cur_m = mi >= L - 12; base_m = (mi >= L - 12 - 36) & (mi < L - 12)
def by_scope(mask):
    T = np.zeros((len(scopes), K)); np.add.at(T, si[mask], Wn[mask]); return T
Tc, Tb = by_scope(cur_m), by_scope(base_m)
def pos(i):   # i: 月の位置（R の行）。その時点の大きさと、その時点から見た1〜4年前の平均との比
    b = R[max(0, i - 12 - 36):i - 12 + 1].mean(0) if i - 12 >= 0 else R[: i + 1].mean(0)
    return R[i], np.log(R[i] / b)
now, mom_now = pos(len(months) - 1); was, mom_was = pos(len(months) - 7)
topics = []
for k in range(K):
    top = np.argsort(-H[k])[:10]
    topics.append({"w": [V[i] for i in top], "now": round(float(now[k]) * 100, 3), "mom": round(float(mom_now[k]), 3),
                   "was": round(float(was[k]) * 100, 3), "mom_was": round(float(mom_was[k]), 3),
                   "series": [round(float(x) * 100, 3) for x in R[:, k]],
                   "cur": [round(float(x), 1) for x in Tc[:, k]], "base": [round(float(x), 1) for x in Tb[:, k]]})
out = {"months": months, "scopes": scopes, "topics": topics, "n_cur": int(cur_m.sum()), "n_base": int(base_m.sum()),
       "cur_from": allm[L - 12], "base_from": allm[L - 48], "base_to": allm[L - 13]}
json.dump(out, open("data/work/weather.json", "w"), ensure_ascii=False, separators=(",", ":"))
print(len(json.dumps(out, ensure_ascii=False)) // 1024, "KB", out["cur_from"], out["base_from"], out["base_to"])
