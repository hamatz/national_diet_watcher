"""発言の本文から、数える語を取り出す。

- 形態素解析（fugashi + unidic-lite）で単語に分け、名詞（と接頭辞・接尾辞）のつながりを 1 つの塊にする。
- 塊が形態素 2〜4 個なら、その複合語（例: 物価高騰・少子化対策・防衛費）を語として数える。
- 塊の中の普通名詞・固有名詞（2 字以上、ひらがなだけ・数字だけは除く）も語として数える。
- 人名は数えない（塊もそこで切る）。
- 1 つの発言の中で何回出ても 1 回（返すのは集合）。
- 解析の前に、config/normalize.tsv の表記の置き換えを本文に適用する（カ月→か月、国交省→国土交通省 など）。
- 会派名の塊（config/party_name_parts.txt の目印を含む塊）からは、単独の語を取らない（「自由民主党」の「自由」など）。
"""
from __future__ import annotations

import re

import fugashi

from common import CONFIG

_tagger = fugashi.Tagger()


def _read_normalize():
    rules = []
    for line in (CONFIG / "normalize.tsv").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            a, b = line.split("\t")
            rules.append((re.compile(a), b))
    return rules


NORMALIZE = _read_normalize()
PARTY_PARTS = [l.strip() for l in (CONFIG / "party_name_parts.txt").read_text(encoding="utf-8").splitlines()
               if l.strip() and not l.startswith("#")]


def normalize(text: str) -> str:
    for rx, to in NORMALIZE:
        text = rx.sub(to, text)
    return text
NOUNISH = {"名詞", "接尾辞", "接頭辞"}


def terms(text: str) -> set[str]:
    text = normalize(text)
    text = re.sub(r"^○\S+　", "", text)                       # 冒頭の発言者名（○山田太郎君　）
    text = re.sub(r"[〔（(][^〕）)]{0,40}[〕）)]", "", text)   # （拍手）などの注記
    seen: set[str] = set()
    chunk: list[tuple[str, str, str, str]] = []

    def flush():
        if not chunk:
            return
        if any(w[1] == "名詞" for w in chunk) and chunk[0][1] != "接尾辞":
            if 2 <= len(chunk) <= 4 and not any(w[2] == "数詞" for w in chunk):
                seen.add("".join(w[0] for w in chunk))
            joined = "".join(w[0] for w in chunk)
            party = any(x in joined for x in PARTY_PARTS)        # 会派名の塊からは単独の語を取らない
            for s, p1, p2, p3 in chunk:
                if (not party and p1 == "名詞" and p2 in ("普通名詞", "固有名詞") and p3 != "人名"
                        and len(s) >= 2 and not re.fullmatch(r"[ぁ-ん]+|[0-9０-９]+", s)):
                    seen.add(s)
        chunk.clear()

    for w in _tagger(text):
        f = w.feature
        p1, p2, p3 = f.pos1, f.pos2, getattr(f, "pos3", "")
        if p1 in NOUNISH and not (p1 == "名詞" and p2 == "代名詞"):
            if p3 == "人名" or p2 == "助動詞語幹":
                flush()
                continue
            chunk.append((w.surface, p1, p2, p3))
        else:
            flush()
    flush()
    return seen
