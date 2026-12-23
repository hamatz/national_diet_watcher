"""パスと設定の共通部分。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"          # data/raw/<会議名>/YYYY-MM.jsonl.gz（fetch_kokkai.py が作る）
WORK = ROOT / "data" / "work"        # 中間ファイル（prep.py が作る。Git 対象外）
BOOK = ROOT / "data" / "book"        # 集計結果 JSON（build_book.py が作る）
SITE = ROOT / "site"                 # template.html と、render_site.py が作る index.html
CONFIG = ROOT / "config"



def read_meetings() -> dict[str, dict]:
    """config/meetings.tsv: 会議名 → {kind: 区分, scope: 範囲, min_len: 短い発言の基準, partial: 部分一致}（書いた順）。"""
    out = {}
    for line in (CONFIG / "meetings.tsv").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            cols = [x.strip() for x in line.split("\t")]
            kind, scope, name, min_len = cols[:4]
            out[name] = {"kind": kind, "scope": scope, "min_len": int(min_len),
                         "partial": len(cols) > 4 and cols[4] == "部分"}
    return out


GROUP_OTHER = "特別委員会（その他）"


def read_groups() -> list[tuple[str, str]]:
    """config/committee_groups.tsv: 会議名に含む文字列 → 範囲（上から順に判定）。"""
    rows = []
    for line in (CONFIG / "committee_groups.tsv").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            k, v = line.split("\t")
            rows.append((k.strip(), v.strip()))
    return rows


# 取り込む会議（会議名 → 設定）と、ページで切り替える範囲（"全体" はすべての会議の合算）
MEETINGS = read_meetings()
GROUPS = read_groups()
ALL_SCOPE = "全体"


def scope_for(cfg: dict, name: str) -> str:
    """発言の範囲。部分一致の会議（特別委員会）は、実際の会議名を committee_groups.tsv で振り分ける。"""
    if not cfg["partial"]:
        return cfg["scope"]
    for k, v in GROUPS:
        if k in name:
            return v
    return GROUP_OTHER


SCOPES = [ALL_SCOPE] + list(dict.fromkeys(
    sc for m in MEETINGS.values()
    for sc in ([v for _, v in GROUPS] + [GROUP_OTHER] if m["partial"] else [m["scope"]])))


def read_list(name: str) -> set[str]:
    """config/ の 1 行 1 語のリスト。# の行と空行は無視。"""
    out = set()
    for line in (CONFIG / name).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(line)
    return out


def read_parties() -> list[tuple[str, str]]:
    rows = []
    for line in (CONFIG / "parties.tsv").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            k, v = line.split("\t")
            rows.append((k.strip(), v.strip()))
    return rows


GOV_RE = re.compile(r"大臣|長官|政務官|政府|委員会委員長|局長|次官|審議官|部長|統括官|官房|室長|総監|本部長")


def family(group: str | None, pos: str, role: str, parties: list[tuple[str, str]]) -> str | None:
    """発言者を、会派の系統・政府・その他に分ける。

    - 参考人・公述人・証人 → "（参考人）"（会派の比較から除く）
    - 委員長（本会議での審査結果の報告） → "（委員長報告）"（除く）
    - 肩書きのある答弁者: 大臣・副大臣・政務官・局長など（政府参考人＝官僚を含む） → "政府"
      国家公安委員会委員長などの「〜委員会委員長」も政府。日銀総裁・会計検査院などは "（その他の答弁者）"
    - 肩書きのない発言者は議員。会派名を parties.tsv で系統にまとめる
    """
    pr = pos + role
    if ("参考人" in pr and "政府参考人" not in pr) or "公述人" in pr or "証人" in pr:
        return "（参考人）"
    if "委員長" in pos and "委員会委員長" not in pos:
        return "（委員長報告）"
    if pos:
        return "政府" if GOV_RE.search(pos) else "（その他の答弁者）"
    if not group:
        return None
    for k, v in parties:
        if k in group:
            return v
    return None if group in ("無所属", "各派に属しない議員") else "その他"


# 会派の比較に出さない区分
NOT_PARTY = {"（会派なし）", "（委員長報告）", "その他", "（参考人）", "（その他の答弁者）"}
