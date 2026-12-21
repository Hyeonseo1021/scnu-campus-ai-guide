"""개체 연결: 질문 속 말을 온톨로지의 개체와 이어 준다.

1) 이름·별칭이 그대로 들어 있으면 100점. 2) 아니면 자모 단위로 비슷한 부분을 찾는다(음성 인식 오류 보정).
같은 자리를 서로 다른 개체가 비슷한 점수로 차지하면 '모호함'으로 표시해서 되묻게 한다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from .textutil import normalize, to_jamo


@dataclass
class Mention:
    eid: str
    alias: str
    score: float
    start: int
    end: int


# 캠퍼스맵 건물 번호: "B2 어디야?", "b2가 어디지", 음성 인식이 한글로 적은 "비2". A1 과 A10 을 헷갈리지 않게 앞뒤 경계를 본다
NUM = {"원": "1", "투": "2", "쓰리": "3", "포": "4", "파이브": "5", "식스": "6", "세븐": "7", "에잇": "8", "나인": "9", "텐": "10"}
CODE_RE = re.compile(r"(?<![a-z0-9가-힣])(에이|비|씨|디|이|에프|[a-f])(\d{1,2}(?!\d)|" + "|".join(NUM) + ")")
CODE_RE_LATIN = re.compile(r"(?<![a-z0-9])([a-f])(\d{1,2})(?!\d)")  # 영문 번호는 앞에 한글이 붙어도 됨("건물b2")
LETTER = {"에이": "a", "비": "b", "씨": "c", "디": "d", "이": "e", "에프": "f"}


class Linker:
    FUZZY_MIN_JAMO = 7      # 이보다 짧은 이름은 오인식 보정 없이 정확히 들어 있을 때만 인정
    FUZZY_MIN_CHARS = 4     # 3글자 이하 이름('학생과')은 긴 단어('학생생활관') 속에서 잘못 잡히므로 정확할 때만
    FUZZY_THRESHOLD = 85    # 자모 유사도 하한

    def __init__(self, campus):
        self.items: list[tuple[str, str, str, str]] = []
        for eid, e in campus.entities.items():
            for alias in [e["name"], *e["aliases"]]:
                na = normalize(alias)
                if na:
                    self.items.append((eid, alias, na, to_jamo(na)[0]))
        self.codes = {e["mapCode"].lower(): eid for eid, e in campus.entities.items() if e.get("mapCode")}

    def code_mentions(self, q: str) -> list[Mention]:
        out = []
        for rx in (CODE_RE_LATIN, CODE_RE):
            for m in rx.finditer(q):
                if m.group(1) == "이" and m.group(2).isdigit():
                    continue  # "이2층"의 '이'는 E 가 아님: 한글 '이'는 '이원'처럼 숫자도 한글로 읽을 때만
                code = LETTER.get(m.group(1), m.group(1)) + NUM.get(m.group(2), m.group(2))
                eid = self.codes.get(code)
                if eid and not any(x.start == m.start() for x in out):
                    out.append(Mention(eid, code.upper(), 100.0, m.start(), m.end()))
        return out

    def find_mentions(self, question: str) -> tuple[list[Mention], list[list[str]]]:
        q = normalize(question)
        qj, qmap = to_jamo(q)
        found: list[Mention] = self.code_mentions(q)
        for eid, alias, na, ja in self.items:
            i = q.find(na)
            if i >= 0:
                found.append(Mention(eid, alias, 100.0, i, i + len(na)))
                continue
            if len(na) >= self.FUZZY_MIN_CHARS and len(ja) >= self.FUZZY_MIN_JAMO and len(qj) >= len(ja):
                al = fuzz.partial_ratio_alignment(ja, qj)
                if al.score >= self.FUZZY_THRESHOLD:
                    found.append(Mention(eid, alias, float(al.score),
                                         qmap[al.dest_start], qmap[al.dest_end - 1] + 1))

        # 정확히 들어 있는 이름이 먼저, 그다음 긴 것. 오타 보정 후보가 더 길다고 정확한 이름을 밀어내면 안 된다
        found.sort(key=lambda m: (m.score < 100, -(m.end - m.start), -m.score))
        chosen: list[Mention] = []
        ambiguous: list[list[str]] = []
        for m in found:
            clash = [c for c in chosen if m.start < c.end and c.start < m.end]
            if not clash:
                chosen.append(m)
                continue
            for c in clash:
                same_span = (m.start, m.end) == (c.start, c.end)
                if c.eid != m.eid and same_span and abs(m.score - c.score) <= 3:
                    grp = next((g for g in ambiguous if c.eid in g), None)
                    if grp is None:
                        grp = [c.eid]
                        ambiguous.append(grp)
                    if m.eid not in grp:
                        grp.append(m.eid)
        chosen.sort(key=lambda m: m.start)
        return chosen, ambiguous
