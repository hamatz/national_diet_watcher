"""試作: 総理大臣の在任期間ごとの特徴語（その期間以外と比べて多い語）"""
import sys, math, collections, json
sys.path.insert(0, sys.argv[1] + "/scripts")  # 使い方: python3 scripts/explore/<このファイル> . [予算委員会 all|gov|members]
import build_book as B
from common import read_list

scope = sys.argv[2]
who = sys.argv[3] if len(sys.argv) > 3 else "all"   # all / gov / members
S = B.load(scope)
years = sorted({s[0][:4] for s in S}); last = max(s[0] for s in S)
eras = B.prime_ministers(S, years, last)
if who == "gov": S = [s for s in S if s[1] == "政府"]
elif who == "members": S = [s for s in S if s[1] and s[1] not in B.NOT_PARTY and s[1] != "政府"]
stop = read_list("stopwords_general.txt")
import re
names = {nm[:L] for nm in {s[2] for s in S} for L in (2,3)}
groups = {s[4] for s in S if s[4]}
def bad(t):
    if t in stop or len(t) < 2 or t.startswith("御") or "御指摘" in t: return True
    if "党" in t or "委員会" in t or "法律案" in t or "無所属" in t: return True
    if len(t) >= 3 and any(t in g for g in groups): return True
    if re.fullmatch(r"[ぁ-んー]+|.*[0-9０-９].*|[一二三四五六七八九十百千万億兆]+.*", t): return True
    if t in names: return True
    if any(t.startswith(p) and re.fullmatch(r"(内閣|政権|総理|首相|総裁|政治|氏|議員|大臣|君)+", t[len(p):]) for p in names if len(p)>=2): return True
    return False
def era_of(d):
    for e in eras:
        if e["from"] <= d < e["to"] or (e is eras[-1] and d >= e["from"]): return e["name"]
N = collections.Counter(); C = collections.defaultdict(collections.Counter); tot = collections.Counter()
for s in S:
    e = era_of(s[0]); N[e] += 1
    for t in s[5]:
        C[t][e] += 1; tot[t] += 1
NT = sum(N.values())
out = {}
NOTATION = {'カ月','申しわけ','入れかえ','申しわけない'}
for e in eras:
    k = e["name"]; ne = N[k]; sc = []
    for t, c in tot.items():
        if c < 40 or bad(t): continue
        O = C[t][k]
        if O < 12: continue
        E = ne * (c - O) / (NT - ne)
        sc.append(((O-E)/math.sqrt(E+1), t, O, (O+1)/(E+1)))
    sc.sort(reverse=True)
    top = sc[:60]
    # 断片の整理: 長い語に 7 割以上含まれる短い語は落とす（新社→東北新社）。表記の変わり目の語も落とす
    keep = [r for r in top if r[1] not in NOTATION and not any(r[1] != b[1] and r[1] in b[1] and b[2] >= 0.7*r[2] for b in top)]
    out[k] = {"from": e["from"], "to": e["to"], "n": ne, "top": [{"k":t,"lift":round(l,1),"o":O} for z,t,O,l in keep[:20]]}
    continue
    print(f"\n■ {k} {e['from']}〜{e['to']} 発言{ne}")
    print("  " + "  ".join(f"{t}({l:.1f}倍)" for z,t,O,l in sc[:25]))

json.dump(out, open(f"era_{scope}_{who}.json","w"), ensure_ascii=False)
print(scope, who, {k:[w["k"] for w in v["top"][:8]] for k,v in out.items()})
