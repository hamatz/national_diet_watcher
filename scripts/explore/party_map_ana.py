# 試し: 主成分分析で2次元に落とし、党のまとまりを測る（party_map_vec.py の後に）
import json, numpy as np, collections
from sklearn.decomposition import PCA
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score, StratifiedKFold
from sklearn.metrics import silhouette_score
d = np.load("data/work/mat.npz"); O, E, n = d["O"], d["E"], d["n"]
meta = json.load(open("data/work/meta.json")); pts = [tuple(p) for p in meta["pts"]]; vocab = meta["vocab"]
party = np.array([p[1] for p in pts])
p_t = O.sum(0) / n.sum()
X = {"そのまま": (O / n) / np.sqrt(p_t), "委員会・年をそろえた": ((O - E) / n) / np.sqrt(p_t)}
keep = np.isin(party, [k for k, v in collections.Counter(party).items() if v >= 8])
out = {}
for name, M in X.items():
    M = M - M.mean(0)
    pca = PCA(50, random_state=0).fit(M[keep]); Z = pca.transform(M)
    y = party[keep]
    acc = cross_val_score(LogisticRegression(max_iter=3000, C=0.5), Z[keep], y, cv=StratifiedKFold(5, shuffle=True, random_state=0)).mean()
    base = collections.Counter(y).most_common(1)[0][1] / len(y)
    sil2 = silhouette_score(Z[keep][:, :2], y); sil50 = silhouette_score(Z[keep], y)
    print(f"■ {name}: 党の当てやすさ（50次元・5分割）{acc:.0%}（全部を最多の党と答えると {base:.0%}）  まとまり（シルエット）2次元 {sil2:.2f} / 50次元 {sil50:.2f}  説明率 第1 {pca.explained_variance_ratio_[0]:.1%} 第2 {pca.explained_variance_ratio_[1]:.1%}")
    for k in range(2):
        l = pca.components_[k]; o = np.argsort(l)
        print(f"   第{k+1}軸 −: {'・'.join(vocab[i] for i in o[:12])}")
        print(f"   第{k+1}軸 ＋: {'・'.join(vocab[i] for i in o[::-1][:12])}")
    cen = {}
    for f in sorted(set(y), key=lambda f: -sum(party == f)):
        z = Z[party == f][:, :2]; cen[f] = z.mean(0)
        print(f"   {f:8s} {len(z):3d}人 重心 ({z[:,0].mean():+.2f}, {z[:,1].mean():+.2f}) 広がり ({z[:,0].std():.2f}, {z[:,1].std():.2f})")
    out[name] = {"xy": Z[:, :2].round(3).tolist(), "axes": [[[vocab[i] for i in np.argsort(pca.components_[k])[:10]], [vocab[i] for i in np.argsort(pca.components_[k])[::-1][:10]]] for k in range(2)],
                 "acc": acc, "base": base, "sil2": sil2, "ev": pca.explained_variance_ratio_[:2].tolist()}
json.dump({"pts": [[a, b, int(n[i, 0])] for i, (a, b) in enumerate(pts)], "maps": out}, open("data/work/party_map.json", "w"), ensure_ascii=False)
