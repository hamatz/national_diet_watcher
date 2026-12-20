#!/usr/bin/env python3
"""data/raw/<会議名>/*.jsonl.gz → data/work/speeches.pkl

各発言を、会派の系統と、含まれる語の集合に変える（形態素解析。全期間で数分）。

出力: 発言ごとのタプルのリスト
    (date, family, speaker, position, speakerGroup, terms(sorted list), scope, committee)
    scope と committee は config/meetings.tsv の「範囲」と「委員会」。

形態素解析の結果は月ごとに data/work/terms_cache/<会議名>/YYYY-MM.pkl に保存する。
raw のファイルの中身と terms.py・config/normalize.tsv が変わっていなければ再解析しないので、
新しい月を足したときは、その月の分だけ解析すれば済む。
"""
from __future__ import annotations

import gzip
import hashlib
import json
import pickle
import re
import sys
from sys import intern

from pathlib import Path

from common import CONFIG, MEETINGS, RAW, WORK, family, read_parties
from terms import terms

CACHE = WORK / "terms_cache"
# terms.py か表記の置き換え表を変えたら、キャッシュは自動で無効になる
TERMS_VER = hashlib.sha1((Path(__file__).parent / "terms.py").read_bytes()
                         + (CONFIG / "normalize.tsv").read_bytes()).hexdigest()[:12]


def digest(p: Path) -> str:
    # 更新時刻ではなく中身で判定する（GitHub Actions では checkout のたびに更新時刻が変わるため）
    return hashlib.sha1(p.read_bytes()).hexdigest()


def load_cache(p: Path, cp: Path) -> dict | None:
    try:
        with open(cp, "rb") as f:
            c = pickle.load(f)
    except (OSError, EOFError, pickle.UnpicklingError):
        return None
    if c.get("ver") == TERMS_VER and c.get("sha1") == digest(p):
        return c["terms"]
    return None


def save_cache(p: Path, cp: Path, tm: dict):
    cp.parent.mkdir(parents=True, exist_ok=True)
    tmp = cp.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        pickle.dump({"ver": TERMS_VER, "sha1": digest(p), "terms": tm}, f)
    tmp.replace(cp)

CHAIR_RE = re.compile(r"(副?議長|委員長(代理)?|会長(代理)?)")   # 会長: 党首討論（合同審査会）の進行役
REPORT_RE = re.compile(r"(審査|調査)の経過(及び|と)?.{0,6}結果.{0,6}(御)?報告")


def main():
    parties = read_parties()
    out = []
    for meeting, cfg in MEETINGS.items():
        scope, committee = cfg["scope"], cfg["committee"]
        d = RAW / meeting
        if not d.is_dir():
            print(f"（{d} がないので {meeting} は飛ばします）", file=sys.stderr)
            continue
        for p in sorted(d.glob("*.jsonl.gz")):
            cp = CACHE / meeting / (p.name[:-len(".jsonl.gz")] + ".pkl")
            cached = load_cache(p, cp)
            tm = cached if cached is not None else {}    # speechID → sorted terms
            added = 0
            with gzip.open(p, "rt", encoding="utf-8") as f:
                for line in f:
                    r = json.loads(line)
                    pos = r.get("speakerPosition") or ""
                    role = r.get("speakerRole") or ""
                    if CHAIR_RE.fullmatch(pos):          # 議長・委員長の議事進行
                        continue
                    sp = r.get("speech") or ""
                    if len(sp) < cfg["min_len"]:
                        continue
                    if meeting == "本会議":
                        # 本会議の委員長報告は肩書きが入っていないことが多いので本文から判定
                        h = re.match(r"○([^（　]+)（", sp)
                        if h and "委員長" in h.group(1):
                            pos = pos or h.group(1)
                        if REPORT_RE.search(sp[:400]):
                            pos = (pos or "") + "委員長"
                    key = r["speechID"]
                    if key not in tm:
                        tm[key] = sorted(terms(sp))
                        added += 1
                    # 同じ語を 1 つの文字列にまとめる（件数が増えてもメモリと pickle を小さく保つ）
                    ts = [intern(t) for t in tm[key]]
                    out.append((r["date"], family(r.get("speakerGroup"), pos, role, parties), r["speaker"],
                                pos, r.get("speakerGroup"), ts, scope, committee))
            if added:
                save_cache(p, cp, tm)
            print(f"{meeting} {p.name}: 累計 {len(out)}{f'（{added} 件を解析）' if added else ''}",
                  file=sys.stderr, flush=True)
    WORK.mkdir(parents=True, exist_ok=True)
    with open(WORK / "speeches.pkl", "wb") as f:
        pickle.dump(out, f)
    print(f"{len(out)} 件 → {WORK / 'speeches.pkl'}")


if __name__ == "__main__":
    main()
