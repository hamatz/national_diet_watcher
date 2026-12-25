"""（使わない: scripts/build_bills.py に置き換えた。この試作は採決の取り違えがある）
試し: 法案ごとの審議の量と採決（2026-12-24）
会議録から取り出す:
  委員会: 委員長が「…法律案…を議題」とした会議（issueID）→ 法案ごとの審議の日数と、その日の発言の数・字数
  本会議: 議長が議題にした法案 → 委員長報告の「全会一致／賛成多数…可決／修正／否決」、議長の採決（異議なし／起立多数／投票の賛否）
    python3 scripts/explore/bills.py   → data/work/bills.json
"""
import collections, gzip, json, re, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import MEETINGS, RAW, WORK
from prep import CHAIR_HEAD_RE, CHAIR_RE

KAN = {c: i for i, c in enumerate("〇一二三四五六七八九")}
def kan2int(s):
    s = s.replace("　", "")
    if s.isdigit(): return int(s)
    total, cur = 0, 0
    for ch in s:
        if ch in KAN: cur = cur * 10 + KAN[ch] if cur and False else KAN[ch] if not cur else cur * 10 + KAN[ch]
        elif ch == "十": total += (cur or 1) * 10; cur = 0
        elif ch == "百": total += (cur or 1) * 100; cur = 0
        elif ch == "千": total += (cur or 1) * 1000; cur = 0
    return total + cur

PREFIX = re.compile(r"^(?:日程第[〇一二三四五六七八九十百]+|まず|次に|これより|ただいま議題となりました|内閣提出|衆議院提出|参議院提出|参議院送付|衆議院送付|"
                    r"第[〇一二三四五六七八九十百]+回国会|[^、]{1,30}君外[〇一二三四五六七八九十百]+名提出|[^、]{1,20}君提出|"
                    r"[^、]{0,10}提出|の両案|両案|各案|右|及び|並びに)[、，]?")
def bill_names(text):
    """文から「…法律案」の名前を取り出す（提出者の注記も）。"""
    out = []
    pos = 0
    for m in re.finditer(r"法律案|法案", text):
        seg = text[pos:m.end()]
        # 直前の区切り（、。「」 空白 括弧）より後ろが名前。「法律案及び…」は「及び」の後ろから
        cut = max(seg.rfind(c) for c in "、。「」 　（）\n")
        name = seg[cut + 1:]
        if name.startswith("及び") or name.startswith("並びに"): name = re.sub(r"^(及び|並びに)", "", name)
        name = re.sub(r"^.*?(の件|件)(及び|並びに)", "", name)   # 「…承認を求めるの件及び〇〇法律案」
        for _ in range(4): name = PREFIX.sub("", name)
        tail = text[m.end():m.end() + 60]
        who = ""
        mm = re.match(r"[（(]([^）)]{1,60})[）)]", tail)
        if mm:
            who = ("委員長提出" if "委員長" in mm.group(1) else "議員" if ("君" in mm.group(1) or "議員" in mm.group(1))
                   else "内閣" if "内閣" in mm.group(1) else mm.group(1))
        if "内閣提出" in seg[max(0, cut - 6):cut + 1] or "内閣提出" in text[max(0, pos):m.start()][-40:]: who = who or "内閣"
        if 6 <= len(name) <= 120 and "の両案" not in name and not re.match(r"(本|両|同|各|当該|この|その|政府|議員|与党|野党|対案|修正)", name):
            out.append((name, who))
        pos = m.end()
        # 「法律案及び」は次の名前の区切り
        tailm = re.match(r"[（(][^）)]{0,60}[）)]", text[pos:])      # （内閣提出、衆議院送付）などの注記を飛ばす
        if tailm: pos += tailm.end()
        if text[pos:pos + 2] == "及び": pos += 2
        elif text[pos:pos + 3] == "並びに": pos += 3
    return out

def is_chair(r, sp):
    pos = r.get("speakerPosition") or ""
    return bool(CHAIR_RE.fullmatch(pos)) or bool(CHAIR_HEAD_RE.match(sp)) or sp.startswith("○議長（") or sp.startswith("○副議長（")

def work(args):
    meeting, p = args
    plenary = meeting == "本会議"
    agenda, stats, events = [], collections.defaultdict(lambda: [0, 0]), []
    rows = [json.loads(l) for l in gzip.open(p, "rt", encoding="utf-8")]
    rows.sort(key=lambda r: (r["date"], r["issueID"] or "", r["speechOrder"] or 0))
    for r in rows:
        sp = r.get("speech") or ""
        key = (r["nameOfHouse"], r.get("nameOfMeeting") or meeting, r["issueID"], r["date"])
        chair = is_chair(r, sp)
        if chair and "議題" in sp and ("法律案" in sp or "法案" in sp):
            names = bill_names(sp[:3000])
            if names:
                if plenary: events.append({"k": "agenda", "key": key, "order": r["speechOrder"], "names": names})
                else: agenda.append({"key": key, "names": names})
        if not chair and len(sp) >= 100:
            stats[key][0] += 1; stats[key][1] += len(sp)
        if plenary and not chair and re.search(r"(審査|調査)の経過(及び|と)?.{0,6}結果.{0,6}(御)?報告", sp[:400]):
            cm = re.search(r"([^、。　]{2,30}委員会)における", sp[:400])
            res = re.search(r"(全会一致|賛成多数|多数)をもって(原案のとおり可決|修正議決|可決|否決)", sp)
            events.append({"k": "report", "key": key, "order": r["speechOrder"], "committee": cm.group(1) if cm else "",
                           "vote": res.group(1).replace("多数", "賛成多数").replace("賛成賛成", "賛成") if res else "", "result": res.group(2) if res else ""})
        if plenary and chair:
            # 採決の対象を名指しした部分（「次に、こども基本法案の採決をいたします」「…を一括して採決いたします」）
            mt = list(re.finditer(r"([^。]{0,400}?)(の採決をいたします|を一括して採決いたします|を採決いたします|について採決いたします)", sp))
            res_end = 0
            rm = re.search(r"(異議なしと認め|起立多数|起立総員|過半数と認め|総員起立|投票総数)[^。]*。[^。]*(可決|否決)", sp)
            if rm: res_end = rm.end()
            for x in mt:
                if x.start() >= res_end:
                    names = bill_names(x.group(1))
                    if names:
                        events.append({"k": "target", "key": key, "order": (r["speechOrder"] or 0) + 0.5, "names": names})
        if plenary and chair and re.search(r"異議なしと認め|起立多数|起立総員|過半数と認め|総員起立|投票総数", sp) and ("可決" in sp or "否決" in sp):
            v = {"k": "vote", "key": key, "order": r["speechOrder"]}
            if "投票総数" in sp:
                mm = re.search(r"賛成[　\s]*([〇一二三四五六七八九十百千0-9０-９]+)[　\s]*反対[　\s]*([〇一二三四五六七八九十百千0-9０-９]+)", sp)
                if mm: v["yes"], v["no"] = kan2int(mm.group(1)), kan2int(mm.group(2))
                v["how"] = "投票"
            elif "起立総員" in sp or "総員起立" in sp: v["how"] = "起立総員"
            elif "起立多数" in sp or "過半数と認め" in sp: v["how"] = "起立多数"
            else: v["how"] = "異議なし"
            v["result"] = "否決" if "否決" in sp and "可決" not in sp else "可決"
            events.append(v)
    return agenda, {"|".join(k): v for k, v in stats.items()}, events

def main():
    files = [(m, p) for m in MEETINGS for p in sorted((RAW / m).glob("*.jsonl.gz")) if (RAW / m).is_dir()]
    agenda, stats, events = [], {}, []
    with ProcessPoolExecutor() as ex:
        for a, s, e in ex.map(work, files, chunksize=4):
            agenda += a; stats.update(s); events += e
    json.dump({"agenda": agenda, "stats": stats, "events": events}, open(WORK / "bills_raw.json", "w"), ensure_ascii=False)
    print(len(agenda), "委員会の議題", len(stats), "会議", len(events), "本会議の出来事")

if __name__ == "__main__" and len(sys.argv) == 1:
    main()


def aggregate():
    """bills_raw.json → 法案ごと（同じ名前でも 150 日以上あいたら別の法案とみなす。毎年出る法案を分けるため）→ data/work/bills.json"""
    d = json.load(open(WORK / "bills_raw.json"))
    stats = d["stats"]
    apps = collections.defaultdict(list)    # 名前 → 出来事
    for a in d["agenda"]:
        h, m, iss, date = a["key"]
        st = stats.get("|".join(a["key"]), [0, 0])
        for name, who in a["names"]:
            apps[name].append({"t": "cm", "date": date, "house": h, "meeting": m, "issue": iss, "n": st[0], "chars": st[1],
                               "share": len(a["names"]), "who": who})
    by_issue = collections.defaultdict(list)
    for e in d["events"]:
        by_issue[tuple(e["key"])].append(e)
    for key, es in by_issue.items():
        h, m, iss, date = key
        cur, target = [], None
        for e in sorted(es, key=lambda e: e["order"] or 0):
            if e["k"] == "target":
                target = e["names"]
                continue
            if e["k"] == "agenda":
                cur, target = e["names"], None
                for name, who in cur:
                    apps[name].append({"t": "pl_agenda", "date": date, "house": h, "who": who})
            elif e["k"] == "report":
                for name, _ in cur:
                    apps[name].append({"t": "report", "date": date, "house": h, "committee": e["committee"], "vote": e["vote"], "result": e["result"]})
            elif e["k"] == "vote":
                for name, _ in (target or cur):
                    apps[name].append({"t": "vote", "date": date, "house": h, "how": e["how"], "yes": e.get("yes"), "no": e.get("no"), "result": e["result"]})
    bills = []
    for name, xs in apps.items():
        xs.sort(key=lambda x: x["date"])
        groups, g = [], [xs[0]]
        for x in xs[1:]:
            if (int(x["date"][:4]) * 365 + int(x["date"][5:7]) * 30 + int(x["date"][8:10])) - (int(g[-1]["date"][:4]) * 365 + int(g[-1]["date"][5:7]) * 30 + int(g[-1]["date"][8:10])) > 150:
                groups.append(g); g = [x]
            else:
                g.append(x)
        groups.append(g)
        for g in groups:
            # 提出の注記は会議録の書き方のまま（内閣／委員長提出＝委員会が提出／議員＝議員の名前つき／衆議院提出・参議院提出＝院の議員立法）
            whos = [x.get("who") or "" for x in g]
            who = ("内閣" if "内閣" in whos else "委員長提出" if any("委員長" in w for w in whos) else "議員" if "議員" in whos
                   else "衆議院提出" if "衆議院提出" in whos else "参議院提出" if "参議院提出" in whos else "")
            cms = [x for x in g if x["t"] == "cm"]
            sess = {}
            for x in cms:
                sess[(x["house"], x["issue"])] = x
            house = {}
            for hs in ("衆議院", "参議院"):
                ss = [x for (h, _), x in sess.items() if h == hs]
                rep = [x for x in g if x["t"] == "report" and x["house"] == hs]
                vote = [x for x in g if x["t"] == "vote" and x["house"] == hs]
                house[hs] = {"days": len({x["date"] for x in ss}), "sessions": len(ss),
                             "speeches": sum(x["n"] for x in ss), "chars": sum(x["chars"] for x in ss),
                             "speeches_share": round(sum(x["n"] / x["share"] for x in ss), 1),
                             "committees": sorted({x["meeting"] for x in ss}),
                             "report": rep[-1] if rep else None, "vote": vote[-1] if vote else None}
            reported = {x["committee"] for x in g if x["t"] == "report" and x["committee"]}
            covered = None if not reported else any(c in MEETINGS or "特別委員会" in c for c in reported)
            passed = all(house[h]["vote"] and house[h]["vote"]["result"] == "可決" for h in house)
            def split(h):
                v, r = house[h]["vote"], house[h]["report"]
                if v and v["how"] == "投票" and v.get("no") is not None: return v["no"] > 0
                if v and v["how"] == "起立多数": return True
                if v and v["how"] in ("異議なし", "起立総員"): return False
                if r and r["vote"]: return r["vote"] != "全会一致"
                return None
            sp = [split(h) for h in house]
            bills.append({"name": name, "who": who, "from": g[0]["date"], "to": g[-1]["date"], "passed": passed, "reported": sorted(reported), "covered": covered,
                          "split": True if any(x is True for x in sp) else (False if all(x is False for x in sp) else None),
                          "house": house})
    json.dump(bills, open(WORK / "bills.json", "w"), ensure_ascii=False)
    P = [b for b in bills if b["passed"]]
    print(len(bills), "法案（名前×時期）", len(P), "成立（両院の本会議で可決）",
          sum(1 for b in P if b["split"]), "うち賛否が割れた", sum(1 for b in P if b["split"] is False), "全会一致")


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "agg":
    aggregate()
