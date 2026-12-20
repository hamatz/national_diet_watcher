import gzip, json, re, sys, collections
from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/scripts")  # 使い方: python3 scripts/explore/<このファイル> . [予算委員会 all|gov|members]
from common import RAW, GOV_RE
PH = {
 "注視":r"注視", "緊張感を持って":r"緊張感を持", "スピード感":r"スピード感", "丁寧に説明":r"丁寧に(御)?説明",
 "真摯に":r"真摯に", "重く受け止め":r"重く受け止め", "総合的に勘案":r"総合的に(勘案|判断)",
 "答えを差し控え":r"(答え|答弁|コメント)(を|は)?差し控え", "仮定の質問":r"仮定の(御)?質問",
 "個別の事案":r"個別(の|具体的な)(事案|案件)", "検討を進め/検討してまいり":r"検討(を進め|してまいり)",
 "適切に対応":r"適切に(対応|対処)", "万全を期":r"万全を期", "躊躇なく":r"躊躇なく", "あらゆる選択肢":r"あらゆる選択肢",
 "記録が残っていない/廃棄":r"(記録|資料)が(残って|存在して)(いない|おりません)|廃棄", "承知していない":r"承知(して)?(いない|おりません)",
 "いずれにせよ":r"いずれにせよ|いずれにしても", "しっかりと":r"しっかり", "まさに":r"まさに",
}
R = {k: re.compile(v) for k,v in PH.items()}
ny = collections.Counter(); c = collections.defaultdict(collections.Counter)
for d in RAW.iterdir():
    for p in sorted(d.glob("*.jsonl.gz")):
        for line in gzip.open(p,"rt",encoding="utf-8"):
            r = json.loads(line); pos = r.get("speakerPosition") or ""
            if not pos or not GOV_RE.search(pos): continue
            sp = r.get("speech") or ""
            if len(sp) < 100: continue
            y = r["date"][:4]; ny[y]+=1
            for k,rx in R.items():
                if rx.search(sp): c[k][y]+=1
ys = sorted(ny)
print("年     " + " ".join(y[2:] for y in ys)); print("政府発言 " + " ".join(str(ny[y]) for y in ys))
out = {"years": ys, "n":[ny[y] for y in ys], "ph":{}}
for k in PH:
    v = [c[k][y]/ny[y]*100 for y in ys]; out["ph"][k]=[round(x,2) for x in v]
    print(f"{k:16s} " + " ".join(f"{x:4.1f}" for x in v))
json.dump(out, open(Path.home()/"proto/phrases.json","w"), ensure_ascii=False)
