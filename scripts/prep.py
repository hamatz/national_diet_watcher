#!/usr/bin/env python3
"""data/raw/<会議名>/*.jsonl.gz → data/work/speeches.pkl

各発言を、会派の系統と、含まれる語の集合に変える（形態素解析。全期間で数分）。

出力: 発言ごとのタプルのリスト
    (date, family, speaker, position, speakerGroup, terms(sorted list), kind, scope)
    kind と scope は config/meetings.tsv の「区分」と「範囲」。

形態素解析の結果は月ごとに data/work/terms_cache/<会議名>/YYYY-MM.pkl に保存する。
raw のファイルの中身と terms.py・config/normalize.tsv が変わっていなければ再解析しないので、
新しい月を足したときは、その月の分だけ解析すれば済む。
"""
from __future__ import annotations

import gzip
import hashlib
import multiprocessing
import os
import json
import pickle
import re
import sys
from sys import intern

from pathlib import Path

from common import CONFIG, MEETINGS, RAW, WORK, family, read_parties, scope_for
from terms import terms

CACHE = WORK / "terms_cache"
# terms.py か表記の置き換え表を変えたら、キャッシュは自動で無効になる
TERMS_VER = hashlib.sha1((Path(__file__).parent / "terms.py").read_bytes()
                         + (CONFIG / "normalize.tsv").read_bytes()
                         + (CONFIG / "party_name_parts.txt").read_bytes()).hexdigest()[:12]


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
# 委員会の委員長・会長の発言は、肩書きの項目が空のことが多い。本文の冒頭で見分ける
#   衆議院「○竹内委員長　」、参議院「○委員長（小川克巳君）　」。国家公安委員長（大臣）は除かない
CHAIR_HEAD_RE = re.compile(r"○(?!\S*公安)(\S{1,6}(委員長|委員長代理|会長|会長代理)|(委員長|委員長代理|会長|会長代理)（[^）]+）)[　\s]")
REPORT_RE = re.compile(r"(審査|調査)の経過(及び|と)?.{0,6}結果.{0,6}(御)?報告")


def rows(p: Path, meeting: str, cfg: dict):
    """集計に使う発言（議長・委員長と短い発言を除く）を (r, 本文, 肩書き, 役割) で返す。"""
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
            if meeting != "本会議" and CHAIR_HEAD_RE.match(sp):   # 委員会の委員長・会長の議事進行
                continue
            if meeting == "本会議":
                # 本会議の委員長報告は肩書きが入っていないことが多いので本文から判定
                h = re.match(r"○([^（　]+)（", sp)
                if h and "委員長" in h.group(1):
                    pos = pos or h.group(1)
                if REPORT_RE.search(sp[:400]):
                    pos = (pos or "") + "委員長"
            yield r, sp, pos, role


def cache_path(meeting: str, p: Path) -> Path:
    return CACHE / meeting / (p.name[:-len(".jsonl.gz")] + ".pkl")


def parse_file(job) -> tuple[str, str, int]:
    """1 か月分を形態素解析してキャッシュに保存する（別のプロセスで動く）。"""
    meeting, p = job
    cfg, cp = MEETINGS[meeting], cache_path(meeting, p)
    tm = load_cache(p, cp) or {}
    added = 0
    for r, sp, pos, role in rows(p, meeting, cfg):
        if r["speechID"] not in tm:
            tm[r["speechID"]] = sorted(terms(sp))
            added += 1
    if added:
        save_cache(p, cp, tm)
    return meeting, p.name, added


def main():
    parties = read_parties()
    files = []
    for meeting in MEETINGS:
        d = RAW / meeting
        if not d.is_dir():
            print(f"（{d} がないので {meeting} は飛ばします）", file=sys.stderr)
            continue
        files += [(meeting, p) for p in sorted(d.glob("*.jsonl.gz"))]

    # 1. キャッシュの無い月だけ、CPU の数だけ並べて解析する
    todo = [(m, p) for m, p in files if load_cache(p, cache_path(m, p)) is None]
    if todo:
        print(f"{len(todo)} か月分を解析します（{os.cpu_count()} 並列）", file=sys.stderr, flush=True)
        with multiprocessing.Pool() as pool:
            for i, (m, name, added) in enumerate(pool.imap_unordered(parse_file, todo, chunksize=1), 1):
                print(f"  [{i}/{len(todo)}] {m} {name}: {added} 件", file=sys.stderr, flush=True)

    # 2. キャッシュから発言の一覧を作る
    out = []
    for meeting, p in files:
        cfg = MEETINGS[meeting]
        tm = load_cache(p, cache_path(meeting, p)) or {}
        for r, sp, pos, role in rows(p, meeting, cfg):
            t = tm.get(r["speechID"])
            if t is None:                      # 念のため（キャッシュが途中で変わったとき）
                t = sorted(terms(sp))
            # 同じ語を 1 つの文字列にまとめ、タプルで持つ（件数が増えてもメモリと pickle を小さく保つ）
            out.append((r["date"], family(r.get("speakerGroup"), pos, role, parties), r["speaker"],
                        pos, r.get("speakerGroup"), tuple(intern(x) for x in t), cfg["kind"], scope_for(cfg, r.get("nameOfMeeting") or meeting)))
    WORK.mkdir(parents=True, exist_ok=True)
    with open(WORK / "speeches.pkl", "wb") as f:
        pickle.dump(out, f, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"{len(out)} 件 → {WORK / 'speeches.pkl'}")


if __name__ == "__main__":
    main()
