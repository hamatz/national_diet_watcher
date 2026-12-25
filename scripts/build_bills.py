#!/usr/bin/env python3
"""会議録から、法案ごとの審議の量と採決を取り出す → data/book/bills.json（ページの「法案」タブ）

語の集計（speeches.pkl）は使わず、data/raw を直接読む（委員長・議長の発言が手がかりなので）。

委員会: 委員長が「〇〇法律案を議題」と述べてから次の議題に移るまでの発言（100 字未満と委員長を除く）を、その法案の審議とする。
        委員長の「…可決すべきもの／修正議決／否決すべきもの」を委員会の採決とする
本会議: 議長が議題にした法案について、委員長報告（全会一致／賛成多数）と議長の採決（異議なし・起立・投票）
記録がそろっているか（院ごと。judge() を参照）:
    ok       委員会の採決まで会議録があり、その間に号数の抜けがない
    missing  本会議で採決されたのに、委員会の採決の記録がない、または号数に抜けがある → 審議の量は実際より少ない
    skip     委員長提出などで、委員会の審査を経ていない
    outside  取り込んでいない委員会で審査した
    pending  本会議の採決の記録がない（今の国会なら、まだ公開されていないだけかもしれない）
数え方は docs/methodology.md の「7e」。
"""
from __future__ import annotations

import collections
import datetime as dt
import gzip
import json
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from common import BOOK, MEETINGS, RAW
from prep import CHAIR_HEAD_RE, CHAIR_RE

MIN_LEN = 100
HOUSES = ("衆議院", "参議院")
CARRY_DAYS = 200      # 次の国会に出てきた同じ名前の法案を、続き（継続審査）とみなす間隔の上限
N = "〇一二三四五六七八九十百千"
KAN = {c: i for i, c in enumerate("〇一二三四五六七八九")}


def kan2int(s: str) -> int:
    s = re.sub(r"[　\s]", "", s)
    if s.isdigit():
        return int(s)
    total = cur = 0
    for ch in s:
        if ch in KAN:
            cur = cur * 10 + KAN[ch]
        else:
            total += (cur or 1) * {"十": 10, "百": 100, "千": 1000}[ch]
            cur = 0
    return total + cur


PREFIX = re.compile(rf"^(?:日程第[{N}]+|第[{N}]+回国会(?:閣法|衆法|参法)第[{N}]+号|第[{N}]+回国会|まず|次に|初めに|最初に|これより|直ちに|それでは|この際|"
                    rf"ただいま(?:議題となりました|日程に追加されました|可決されました)|[^、]{{1,30}}君外[{N}]+名提出|[^、]{{1,20}}君提出|[^、]{{0,10}}(?:提出|送付)|"
                    r"[^、]{2,14}委員会において審査中の|の両案|両案|各案|右|及び|並びに)[、，　]?")
NOT_NAME = re.compile(r"(本|両|同|各|当該|この|その|政府|議員|与党|野党|対案|修正|以上|右)")
NOTE = re.compile(r"[（(]([^）)]{1,80})[）)]")


def sponsor(note: str) -> str:
    if "委員長" in note:
        return "委員長提出"
    if "内閣" in note:
        return "内閣"
    if "君" in note:
        return "議員"
    return "衆議院提出" if "衆議院提出" in note else "参議院提出" if "参議院提出" in note else ""


def bill_names(text: str) -> list[tuple[str, str]]:
    """文から「〇〇法律案」の名前と、提出者の注記を取り出す。名前の中の「、」より前は落ちる（restore() で補う）。"""
    out, pos = [], 0
    for m in re.finditer(r"法律案|法案", text):
        if m.start() < pos:
            continue
        seg = text[pos:m.end()]
        cut = max(seg.rfind(c) for c in "、。「」 　（）\n")
        name = re.sub(r"^.*?の件(?:及び|並びに)", "", seg[cut + 1:])
        for _ in range(4):
            name = PREFIX.sub("", name)
        end = m.end()
        note = NOTE.match(text, end)
        who = sponsor(note.group(1)) if note else ""
        before = seg[:cut + 1][-60:]
        if not who:
            who = "内閣" if "内閣提出" in before else "議員" if re.search(r"君(外.{1,5}名)?提出", before) else ""
        if 6 <= len(name) <= 160 and not NOT_NAME.match(name):
            out.append((name, who))
        pos = note.end() if note else end
        for w in ("及び", "並びに"):
            if text.startswith(w, pos):
                pos += len(w)
    return out


VOTE_ON = re.compile(r"([^。]*?)(?:の採決|について採決|を一括して採決|を採決|につき採決)(?:を行い|をいたし|いたし|に入り|します)")
YES = re.compile(rf"(?:賛成|可とする者|白色票)(?:（白票）)?[　\s]*([{N}]+)")
NO = re.compile(rf"(?:反対|否とする者|青色票)(?:（青票）)?[　\s]*([{N}]+)")
PL_DONE = re.compile(r"(異議なしと認め|起立多数|起立総員|総員起立|過半数と認め|起立少数|少数と認め|投票総数)")
CM_DONE = re.compile(r"(原案のとおり可決|原案どおり可決|修正議決|可決|否決)すべきもの")
REPORT = re.compile(r"(審査|調査)の経過(及び|と)?.{0,6}結果.{0,6}(御)?報告")


def is_chair(r: dict, sp: str) -> bool:
    return bool(CHAIR_RE.fullmatch(r.get("speakerPosition") or "") or CHAIR_HEAD_RE.match(sp)
                or re.match(r"○(副?議長|仮議長)（", sp))


def agenda(sp: str) -> list | None:
    """議長・委員長の発言が議題を変えるなら、新しい議題の法案（法案でなければ空）。変えないなら None。"""
    if "議題" not in sp:
        return [] if re.search(r"調査を(進め|行い)", sp) else None
    names: list = []
    for sent in re.split(r"(?<=。)", sp):
        if "議題" in sent:
            names += bill_names(sent)
    if not names and re.search(r"(両案|各案|三案|四案|五案|以上)", sp):
        names = bill_names(sp[:4000])
    if not names and re.search(r"本案|両案|各案|修正案|動議|休憩前", sp):
        return None
    return list(dict.fromkeys(names))


def schedule(sp: str) -> dict[int, list]:
    """議題を述べた文の「日程第二、〇〇法律案」→ {2: [〇〇法律案]}（採決を番号で呼ぶときのため）。"""
    out = {}
    for sent in re.split(r"(?<=。)", sp):
        if "議題" not in sent:
            continue
        ms = list(re.finditer(rf"日程第([{N}]+)", sent))
        for m, nx in zip(ms, ms[1:] + [None]):
            out[kan2int(m.group(1))] = bill_names(sent[m.end():nx.start() if nx else len(sent)])
    return out


def targets(sp: str, start: int, sched: dict[int, list]) -> list | None:
    """次の採決の対象。名指し、または「日程第二につき」の番号。どちらも無ければ None（議題の法案すべて）。"""
    out = None
    for m in VOTE_ON.finditer(sp, start):
        seg = m.group(1)
        nm = bill_names(seg)
        if nm:
            out = nm
        elif sched and "日程第" in seg:
            tail = seg[seg.index("日程第"):]
            no = [kan2int(x) for x in re.findall(rf"第([{N}]+)", tail)]
            if re.search(r"乃至|ないし|から", tail) and len(no) == 2:
                no = list(range(no[0], no[1] + 1))
            # 条約などなら空（法案の採決ではない）。番号と法案の対応が取れなければ、議題の法案すべて
            out = [x for i in no for x in sched[i]] if no and all(i in sched for i in no) else None
        elif re.search(r"両案|各案|三案|四案|五案", seg):
            out = None
    return out


def work(job):
    """1 か月分のファイル → 出来事のリスト。"""
    meeting, p = job
    plenary = meeting == "本会議"
    with gzip.open(p, "rt", encoding="utf-8") as f:
        rs = [json.loads(line) for line in f]
    rs.sort(key=lambda r: (r["issueID"], r["speechOrder"] or 0))
    ev, sittings, full, who = [], set(), set(), []
    cur, target, issue, talk, sched = [], None, None, {}, {}
    motion = False                                  # 今の採決が、法案ではなく動議・決議案についてのものか
    for r in rs:
        sp = r.get("speech") or ""
        if r["issueID"] != issue:
            issue, cur, target, sched = r["issueID"], [], None, {}
        base = {"house": r["nameOfHouse"], "meeting": r.get("nameOfMeeting") or meeting, "issue": issue, "date": r["date"]}
        sittings.add((base["house"], base["meeting"], issue, base["date"]))
        if not is_chair(r, sp):
            if plenary:
                if cur and REPORT.search(sp[:400]):
                    c = re.search(r"([^、。　]{2,40}委員会)における", sp[:400])
                    vs = set(re.findall(r"全会一致|多数(?=をもって|で|により|と)", "".join(
                        re.findall(r"[^。]*(?:可決|議決|否決|提出)[^。]*。", sp))))
                    vs = vs.pop() if len(vs) == 1 else ""       # 法案ごとに違うときは使わない
                    for n, _ in cur:
                        ev.append({**base, "t": "report", "name": n, "committee": c.group(1) if c else "",
                                   "vote": {"全会一致": "全会一致", "多数": "賛成多数"}.get(vs, "")})
            elif len(sp) >= MIN_LEN:
                for n, _ in cur:
                    k = (n, issue)
                    if k not in talk:
                        talk[k] = {**base, "t": "talk", "name": n, "n": 0, "chars": 0, "order": r["speechOrder"],
                                   "with": len(cur)}
                        ev.append(talk[k])
                    talk[k]["n"] += 1
                    talk[k]["with"] = max(talk[k]["with"], len(cur))
                    talk[k]["chars"] += len(sp)
            continue
        # 議長・委員長の発言
        if plenary:
            for m in re.finditer(r"(?:^|[\n　])([^\n。（）　]{6,200}法(?:律)?案)（([^）]{1,80})）", sp):
                full.add(m.group(1))
            who += [(n, w, base["date"], base["house"], issue) for n, w in bill_names(sp) if w]
        if "撤回" in sp and re.search(r"撤回.{0,40}許可", sp, re.S):
            for n, _ in bill_names(sp):
                ev.append({**base, "t": "withdrawn", "name": n})
        keep = target
        # 前の採決の結果 → 次の採決の対象・次の議題、の順に述べられる
        done = None
        if plenary:
            d = PL_DONE.search(sp)
            y, no = YES.search(sp), NO.search(sp)
            if d:
                # 結果を述べた文だけを見る（後ろに続く、次の法案の「委員長の報告は可決であります」を拾わない）
                win = re.match(r"[^。]*。[^。]*(?:。|$)|[\s\S]*", sp[d.start():]).group(0)
                done = d.start() + len(win)
                # 委員会で修正された法案は「委員長報告のとおり決しました」と述べられ、「可決」と言わない
                res = re.search(r"(可決|否決|報告のとおり決しました|報告のとおり議決|修正議決)", win)
                res = res.group(1) if res else ""
                if not res and d.group(1) == "投票総数" and y and no:       # 衆議院の記名投票は数だけが載る
                    res = "可決" if kan2int(y.group(1)) > kan2int(no.group(1)) else "否決"
            else:
                res = ""
            if res and not motion:
                k = d.group(1)
                how = ("投票" if k == "投票総数" else "起立総員" if k in ("起立総員", "総員起立")
                       else "異議なし" if k == "異議なしと認め" else "起立")
                for n, _ in cur if target is None else target:
                    ev.append({**base, "t": "vote", "name": n, "how": how,
                               "result": "否決" if res == "否決" else "可決",
                               "yes": kan2int(y.group(1)) if how == "投票" and y else None,
                               "no": kan2int(no.group(1)) if how == "投票" and no else None})
        else:
            d = CM_DONE.search(sp)
            if d:
                done = d.end()
                head = sp[:d.start()]
                cv = "全会一致" if re.search(r"総員|全会一致|異議なし", head) else "賛成多数" if "多数" in head else ""
                for n, _ in cur if target is None else target:
                    ev.append({**base, "t": "cvote", "name": n, "vote": cv, "result": "否決" if d.group(1) == "否決" else "可決"})
        a = agenda(sp)
        if a is not None:
            cur, target, sched = a, None, schedule(sp) or sched
            for n, w in a:
                ev.append({**base, "t": "agenda", "name": n, "who": w, "draft": "草案" in sp})
        if "採決" in sp[done or 0:]:
            motion = bool(re.search(r"動議|決議案", sp[done or 0:]))
        if VOTE_ON.search(sp, done or 0):
            target = targets(sp, done or 0, sched)
            if target is None and not re.search(r"両案|各案|三案|四案|五案", sp[done or 0:]):
                target = keep
    return ev, sorted(sittings), sorted(full), who


def restore(names: set[str], full: set[str]) -> dict[str, str]:
    """「、」で切れた名前（有効性及び安全性の…法律案）を、本会議の議事日程にある正式な名前に戻す。"""
    clean = set()
    for f in full:
        for _ in range(3):
            f = PREFIX.sub("", f)
        clean.add(f)
    tail = collections.defaultdict(set)
    for f in clean:
        for i, ch in enumerate(f):
            if ch == "、":
                tail[f[i + 1:]].add(f)
    fix = {n: next(iter(tail[n])) for n in names if n not in clean and len(tail.get(n, ())) == 1}
    # 前置きが残った名前（「御異議もないようですので〇〇法律案」）は、正式な名前で終わっていればそちらに
    for n in names - clean - set(fix):
        for i in range(1, min(len(n) - 6, 40)):
            if n[i:] in clean and "法" not in n[:i] and re.search(r"[ぁ-ん]$", n[:i]):
                fix[n] = n[i:]
                break
    return fix


def parse_issue(issue: str) -> tuple[str, str, int]:
    """issueID 例 122205254X01020261126 = 国会回次 222・会議 05254X・第 10 号・2026-11-26。"""
    return issue[1:4], issue[4:10], int(issue[10:13])


def judge(ss: list[dict], first: bool, who: str, gaps: dict) -> dict:
    """その院の記録がそろっているかを判定する（ss: その法案の、その院での出来事、first: 先に採決した院）。"""
    votes = [e for e in ss if e["t"] == "vote"]
    reps = [e for e in ss if e["t"] == "report"]
    talk = [e for e in ss if e["t"] in ("talk", "agenda", "cvote") and e["meeting"] != "本会議"]
    cvotes = [e for e in ss if e["t"] == "cvote"]
    com = next((e["committee"] for e in reps if e["committee"]), "")
    lost = []                                       # 審議の間にある号数の抜け
    if talk:
        last_vote = max((e["date"] for e in cvotes), default=None)
        lo, hi = min(e["date"] for e in talk), last_vote or max(e["date"] for e in talk)
        for key in {(parse_issue(e["issue"])[:2]) for e in talk}:
            lost += [no for no, (a, b) in gaps.get(key, {}).items() if b >= lo and b <= hi]
    if not votes:
        return {"st": "pending", "gap": len(lost)}
    if first and not cvotes and (who == "委員長提出" or any(e.get("draft") for e in ss)):
        return {"st": "skip"}                       # 委員会が自ら提出した院では、委員会の審査を省略する
    if cvotes and not lost:
        return {"st": "ok"}
    if cvotes or talk:
        return {"st": "missing", "gap": len(lost), "novote": int(not cvotes), "com": com}
    if com and not (com in MEETINGS or "特別委員会" in com):
        return {"st": "outside", "com": com}
    if com:
        return {"st": "missing", "gap": 0, "novote": 1, "com": com}
    return {"st": "skip"}


def main(raw: Path = RAW, out: Path | None = None, keep=None) -> dict:
    files = [(m, p) for m in MEETINGS if (raw / m).is_dir() for p in sorted((raw / m).glob("*.jsonl.gz"))]
    ev, sittings, full, who = [], set(), set(), []
    with ProcessPoolExecutor() as ex:
        for e, s, f, w in ex.map(work, files, chunksize=8):
            ev += e
            sittings |= set(s)
            full |= set(f)
            who += w
    if keep:                                        # 検証用: 会議録の一部を「まだ公開されていない」ことにする
        ev = [e for e in ev if keep(e["meeting"], e["issue"], e["date"])]
        sittings = {s for s in sittings if keep(s[1], s[2], s[3])}
    fix = restore({e["name"] for e in ev}, full)
    for e in ev:
        e["name"] = fix.get(e["name"], e["name"])
    sponsors = collections.defaultdict(list)
    for n, w, d, h, issue in who:
        sponsors[fix.get(n, n)].append((d, w))

    # 号数の抜け: (国会, 会議) → {号: (前の号の日, 次の号の日)}
    seq = collections.defaultdict(dict)
    for h, m, issue, d in sittings:
        ses, code, no = parse_issue(issue)
        seq[ses, code][no] = d
    gaps = collections.defaultdict(dict)
    for k, v in seq.items():
        for no in range(1, max(v)):
            if no not in v:
                gaps[k][no] = (max((v[x] for x in v if x < no), default="0000"), min(v[x] for x in v if x > no))
    last_ses = max(k[0] for k in seq)

    by = collections.defaultdict(list)
    for e in ev:
        by[e["name"]].append(e)
    bills = []
    for name, xs in by.items():
        if re.match(rf"の|第[{N}]+の|ただいま|これら", name):      # 名前になっていない断片
            continue
        xs.sort(key=lambda e: (e["date"], e["issue"]))
        groups: list[list[dict]] = []
        for e in xs:
            g = groups[-1] if groups else None
            if g:
                ok = {x["house"]: x["date"] for x in g if x["t"] == "vote" and x["result"] == "可決"}
                # 両院で可決した後に同じ名前が出てきたら別の法案（数日内は、送り返された同じ法案の採決）
                done = len(ok) == 2 and (dt.date.fromisoformat(e["date"])
                                         - dt.date.fromisoformat(max(ok.values()))).days > 5
                far = (e["issue"][1:4] != g[-1]["issue"][1:4]
                       and (dt.date.fromisoformat(e["date"]) - dt.date.fromisoformat(g[-1]["date"])).days > CARRY_DAYS)
                if done or far or any(x["t"] == "withdrawn" for x in g) and e["t"] != "withdrawn":
                    g = None
            if g is None:
                groups.append(g := [])
            g.append(e)
        for g in groups:
            if not any(e["t"] in ("agenda", "vote") for e in g):
                continue
            a, b = g[0]["date"], g[-1]["date"]
            ws = {e["who"] for e in g if e.get("who")} | {w for d, w in sponsors[name] if a <= d <= b}
            w = next((x for x in ("委員長提出", "内閣", "議員", "衆議院提出", "参議院提出") if x in ws), "")
            row = {"n": name, "w": w, "f": a, "t": b, "s": g[-1]["issue"][1:4]}
            if "内閣" in ws and ws & {"議員", "委員長提出", "衆議院提出", "参議院提出"}:
                row["mix"] = 1                      # 同じ名前の別の法案が混ざっている可能性
            flags = []
            vd = {h: min((e["date"] for e in g if e["t"] == "vote" and e["house"] == h), default="9999") for h in HOUSES}
            for key, h in zip("ab", HOUSES):
                ss = [e for e in g if e["house"] == h]
                talk = [e for e in ss if e["t"] == "talk"]
                vote = [e for e in ss if e["t"] == "vote"]
                rep = [e for e in ss if e["t"] == "report"]
                v = vote[-1] if vote else None
                cv = [e["vote"] for e in ss if e["t"] == "cvote" and e["vote"]]
                r = cv[-1] if cv else rep[-1]["vote"] if rep else ""      # 委員会の賛否
                sp = None
                if v:
                    sp = ((v["no"] > 0) if v["how"] == "投票" and v["no"] is not None
                          else False if v["how"] in ("異議なし", "起立総員") else True if v["how"] == "起立" else None)
                if sp is not True and r == "賛成多数":
                    sp = True                        # 委員会で反対があった
                flags.append(sp)
                j = judge(ss, vd[h] == min(vd.values()) and vd["衆議院"] != vd["参議院"] or vd[h] == "9999", w, gaps)
                row[key] = {"d": len({e["date"] for e in talk}), "k": sum(e["n"] for e in talk),
                            "c": sum(e["chars"] for e in talk),
                            "l": [[f"{e['issue']}/{e['order']}", e["n"]] for e in talk],  # 会議録の該当箇所（txt/<これ>）と発言数
                            "w": max((e["with"] for e in talk), default=0),        # 一括して審議した法案の数（最大）
                            "cm": sorted({e["meeting"] for e in ss if e["t"] in ("talk", "agenda") and e["meeting"] != "本会議"}),
                            "v": [v["date"], v["how"], v["yes"], v["no"], v["result"]] if v else None,
                            "r": r, **j}
            row["p"] = int(all(row[k]["v"] and row[k]["v"][4] == "可決" for k in "ab"))
            row["sp"] = 1 if True in flags else 0 if row["p"] and None not in flags else None
            if any(e["t"] == "withdrawn" for e in g):
                row["wd"] = 1
            bills.append(row)
    bills.sort(key=lambda b: b["t"], reverse=True)

    # 今の国会の、会議ごとの会議録の最終日
    cover = {}
    for h, m, issue, d in sittings:
        k = f"{h}|{m}"
        if k not in cover or d > cover[k][0]:
            cover[k] = [d, issue[1:4]]
    cover = {k: v[0] for k, v in sorted(cover.items()) if v[1] == last_ses}
    res = {"last": max(s[3] for s in sittings), "session": last_ses, "cover": cover, "bills": bills}
    if out:
        out.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        P = [b for b in bills if b["p"]]
        st = collections.Counter(b[k]["st"] for b in P for k in "ab")
        print(f"法案: {len(bills)} 件・両院で可決 {len(P)}（賛否が割れた {sum(b['sp'] == 1 for b in P)}）・記録 {dict(st)} → {out.name}")
    return res


if __name__ == "__main__":
    main(out=BOOK / "bills.json")
