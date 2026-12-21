"""답변 근거 검증(G1~G3).

G1 시각·전화번호·날짜·소요시간(분)은 이 질문의 근거 개체 데이터에 있어야 한다.
G2 온톨로지에 있는 개체 이름이 답에 나오면, 그 개체가 이 질문의 근거 개체(또는 그 위치 건물 등)여야 한다.
G3 'N층' 은 근거 개체의 floor 여야 한다.

템플릿 답변은 항상 이 검사를 통과해야 하고, LLM 이 다시 쓴 문장은 통과하지 못하면 버린다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .textutil import normalize

TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
PHONE_RE = re.compile(r"\d{2,4}-\d{3,4}-\d{4}")
FLOOR_RE = re.compile(r"(지하\s*)?(?<!\d)(\d{1,2})\s*층")
DATE_KO_RE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")
ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MIN_RE = re.compile(r"(?<!\d)(\d{1,3})\s*분")


@dataclass
class Grounding:
    names_ok: set[str] = field(default_factory=set)   # 이름을 말해도 되는 개체
    times: set[str] = field(default_factory=set)
    phones: set[str] = field(default_factory=set)
    dates: set[str] = field(default_factory=set)
    floors: set[int] = field(default_factory=set)
    minutes: set[int] = field(default_factory=set)
    texts: str = ""                                    # 근거 개체 데이터의 글(정규화): 안에 든 다른 이름은 지어낸 게 아님
    words_ok: set[str] = field(default_factory=set)    # 이름처럼 보여도 괜찮은 말(예: 범주 이름 '복사실')


def _strings(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)
    elif isinstance(obj, str):
        yield obj


def _numbers(obj, g: Grounding) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "floor" and isinstance(v, int):
                g.floors.add(v)
            if k == "minutes" and isinstance(v, (int, float)):
                g.minutes.add(int(v))
            _numbers(v, g)
    elif isinstance(obj, list):
        for v in obj:
            _numbers(v, g)


def _absorb_strings(s: str, g: Grounding) -> None:
    for h, m in TIME_RE.findall(s):
        g.times.add(f"{int(h):02d}:{m}")
    g.phones.update(PHONE_RE.findall(s))
    g.dates.update(ISO_RE.findall(s))
    for y, mo, d in DATE_KO_RE.findall(s):
        g.dates.add(f"{y}-{int(mo):02d}-{int(d):02d}")
    for jiha, n in FLOOR_RE.findall(s):
        g.floors.add(-int(n) if jiha else int(n))
    g.minutes.update(int(x) for x in MIN_RE.findall(s))


def grounding_for(campus, entity_ids, extra_minutes=()) -> Grounding:
    data_ids: set[str] = set()

    def add(eid):
        if eid and eid in campus.entities and eid not in data_ids:
            data_ids.add(eid)
            e = campus.entities[eid]
            add(campus.building_of(eid))
            add(e.get("department"))
            add(e.get("period"))
            add(e.get("office"))
            for p in e.get("places") or []:
                add(p)

    for eid in entity_ids:
        add(eid)
    g = Grounding(names_ok=set(data_ids), minutes={int(m) for m in extra_minutes})
    texts = []
    for eid in data_ids:
        e = campus.entities[eid]
        for k, s in ((k, v) for k, v in e.items() if k not in ("id", "source")):
            for x in _strings(s):
                texts.append(normalize(x))
        for s in _strings(e):
            _absorb_strings(s, g)
        _numbers(e, g)
    g.texts = "|".join(texts)
    return g


def check_text(text: str, campus, g: Grounding) -> list[str]:
    v: list[str] = []
    for h, m in TIME_RE.findall(text):
        t = f"{int(h):02d}:{m}"
        if t not in g.times:
            v.append(f"G1: 근거에 없는 시각 {t}")
    for p in PHONE_RE.findall(text):
        if p not in g.phones:
            v.append(f"G1: 근거에 없는 전화번호 {p}")
    for y, mo, d in DATE_KO_RE.findall(text):
        iso = f"{y}-{int(mo):02d}-{int(d):02d}"
        if iso not in g.dates:
            v.append(f"G1: 근거에 없는 날짜 {iso}")
    for x in MIN_RE.findall(text):
        if int(x) not in g.minutes:
            v.append(f"G1: 근거에 없는 소요시간 {x}분")
    for jiha, n in FLOOR_RE.findall(text):
        f = -int(n) if jiha else int(n)
        if f not in g.floors:
            v.append(f"G3: 근거에 없는 층 {f}")

    nt = normalize(text)
    allowed_alias = [normalize(a) for eid in g.names_ok
                     for a in [campus.entities[eid]["name"], *campus.entities[eid]["aliases"]]]
    covering = [a for a in allowed_alias if a and a in nt] + [w for w in g.words_ok if w and w in nt]
    for eid, e in campus.entities.items():
        if eid in g.names_ok:
            continue
        for a in [e["name"], *e["aliases"]]:
            na = normalize(a)
            if len(na) >= 3 and na in nt and not any(na in c for c in covering) and na not in g.texts:
                v.append(f"G2: 근거에 없는 개체 {e['name']}")
                break
    return v
