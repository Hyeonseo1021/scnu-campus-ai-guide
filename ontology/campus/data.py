"""학교 데이터(YAML) 읽기와 검증.

모든 사실에는 출처(source)가 있어야 한다. 출처가 없는 정보는 도우미가 답에 쓰지 못하게 막는다.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .textutil import normalize

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_KO = dict(zip(DAYS, "월화수목금토일"))
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
PHONE_HINT = re.compile(r"\d{2,4}-\d{3,4}-\d{4}")
SECTIONS = ("buildings", "areas", "facilities", "departments", "rooms", "procedures", "calendar", "academic_units")
KIND = {"buildings": "building", "areas": "area", "facilities": "facility", "departments": "department",
        "rooms": "room", "procedures": "procedure", "calendar": "calendar",
        # 학과·전공·스쿨: 위치(사무실)와 전화가 있으면 부서처럼 답한다. 사무실이 없는 단위도 있다.
        "academic_units": "department"}


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def normalize_scalars(obj):
    """YAML 이 자동으로 바꾼 날짜 객체를 문자열로 되돌린다."""
    if isinstance(obj, dict):
        return {k: normalize_scalars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [normalize_scalars(v) for v in obj]
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    return obj


def load_yaml(path: str | Path) -> dict:
    path = Path(path)
    data = normalize_scalars(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    # RAG 문서 목록(tools/crawl_docs.py 가 만듦)은 따로 두고 같이 읽는다. 문서 본문 파일은 이 폴더 기준 상대 경로
    docs = path.with_name("documents.yaml")
    if "documents" not in data and docs.exists():
        data["documents"] = (yaml.safe_load(docs.read_text(encoding="utf-8")) or {}).get("documents") or []
        data["documents_root"] = str(path.parent)
    return data


def _iso(s) -> bool:
    try:
        dt.date.fromisoformat(str(s))
        return isinstance(s, str)
    except ValueError:
        return False


def _hours_errors(label: str, hours, errors: list[str]) -> None:
    if hours is None:
        return
    if not isinstance(hours, list):
        errors.append(f"{label}: hours 는 목록이어야 함")
        return
    for i, h in enumerate(hours):
        days = h.get("days") if isinstance(h, dict) else None
        if not days or not isinstance(days, list) or any(d not in DAYS for d in days):
            errors.append(f"{label}: hours[{i}].days 는 {DAYS} 중에서 골라야 함")
            continue
        o, c = h.get("open"), h.get("close")
        if not (isinstance(o, str) and isinstance(c, str) and TIME_RE.match(o) and TIME_RE.match(c)):
            errors.append(f"{label}: hours[{i}] open/close 는 따옴표로 감싼 'HH:MM' 형식이어야 함 (예: \"09:00\")")
            continue
        if o >= c:
            errors.append(f"{label}: hours[{i}] open 이 close 보다 빨라야 함")


def validate(data: dict) -> Report:
    r = Report()
    meta = data.get("meta") or {}
    if not meta.get("school"):
        r.errors.append("meta.school(학교 이름)이 필요함")
    default_source = meta.get("default_source")

    by_id: dict[str, str] = {}
    entries: dict[str, list[dict]] = {s: [] for s in SECTIONS}
    for sec in SECTIONS:
        for i, e in enumerate(data.get(sec) or []):
            if not isinstance(e, dict):
                r.errors.append(f"{sec}[{i}]: 항목은 'key: value' 형태여야 함")
                continue
            eid = e.get("id")
            if not isinstance(eid, str) or not eid:
                r.errors.append(f"{sec}[{i}]: id(문자열)가 필요함")
                continue
            label = f"{sec}:{eid}"
            if eid in by_id:
                r.errors.append(f"{label}: id 가 {by_id[eid]} 쪽과 중복됨")
            by_id[eid] = sec
            entries[sec].append(e)
            if not e.get("name"):
                r.errors.append(f"{label}: name 이 필요함")
            if not (e.get("source") or default_source):
                r.errors.append(f"{label}: source(출처)가 필요함 — 공통 출처는 meta.default_source 에 적을 수 있음")
            al = e.get("aliases", [])
            if not isinstance(al, list) or not all(isinstance(a, str) for a in al):
                r.errors.append(f"{label}: aliases 는 문자열 목록이어야 함")
            _hours_errors(label, e.get("hours"), r.errors)
            for cl in e.get("closures") or []:
                if not (isinstance(cl, dict) and _iso(cl.get("start")) and (cl.get("end") is None or _iso(cl["end"]))):
                    r.errors.append(f"{label}: closures 는 {{start: \"YYYY-MM-DD\", end?: \"YYYY-MM-DD\", note?}} 목록이어야 함")
            fl = e.get("floor")
            if fl is not None and (not isinstance(fl, int) or isinstance(fl, bool)):
                r.errors.append(f"{label}: floor 는 정수여야 함 (지하는 -1)")

    B = {e["id"] for e in entries["buildings"]}
    D = {e["id"] for e in entries["departments"]}
    C = {e["id"] for e in entries["calendar"]}

    for sec in ("facilities", "departments", "rooms"):
        for e in entries[sec]:
            if sec == "departments" and e.get("building") is None:
                # 전화번호안내에만 있고 캠퍼스맵에 위치가 없는 부서: 전화 안내만 함(위치를 추측하지 않음)
                if not e.get("phone"):
                    r.errors.append(f"{sec}:{e['id']}: building 도 phone 도 없음")
                continue
            if e.get("building") not in B:
                r.errors.append(f"{sec}:{e['id']}: building '{e.get('building')}' 이(가) buildings 에 없음")
            if e.get("floor") is None:
                r.warnings.append(f"{sec}:{e['id']}: floor 가 없어서 층 안내를 못 함")
    offices = D | {e["id"] for e in entries["academic_units"]}
    for e in entries["areas"]:  # 여러 건물을 묶는 이름(예: 학생생활관). building = 대표 건물(안내·길찾기 기준)
        members = e.get("members")
        if not (isinstance(members, list) and members and all(m in B for m in members)):
            r.errors.append(f"areas:{e['id']}: members 는 buildings id 목록이어야 함")
        if e.get("building") not in B:
            r.errors.append(f"areas:{e['id']}: building(대표 건물) '{e.get('building')}' 이(가) buildings 에 없음")
        if e.get("office") is not None and e["office"] not in offices:
            r.errors.append(f"areas:{e['id']}: office '{e['office']}' 이(가) departments 에 없음")
    for e in entries["academic_units"]:
        if e.get("building") is not None and e["building"] not in B:
            r.errors.append(f"academic_units:{e['id']}: building '{e['building']}' 이(가) buildings 에 없음")
    for e in entries["buildings"]:
        for n in e.get("near") or []:
            if isinstance(n, str):
                nid, minutes = n, None
            elif isinstance(n, dict):
                nid, minutes = n.get("id"), n.get("minutes")
            else:
                nid, minutes = None, None
            if nid not in B:
                r.errors.append(f"buildings:{e['id']}: near '{nid}' 이(가) buildings 에 없음")
            elif nid == e["id"]:
                r.errors.append(f"buildings:{e['id']}: near 에 자기 자신이 들어 있음")
            if minutes is not None and (isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes <= 0):
                r.errors.append(f"buildings:{e['id']}: near.minutes 는 0보다 큰 숫자여야 함")
    from .owl import FACILITY_TYPES
    for e in entries["facilities"]:
        if e.get("type") is not None and e["type"] not in FACILITY_TYPES:
            r.errors.append(f"facilities:{e['id']}: type '{e['type']}' 은(는) owl.py FACILITY_TYPES 에 없음")
    for sec in SECTIONS:  # 요약은 원문 소개(description, 출처 있음)를 줄인 것이라 원문 없이 둘 수 없다
        for e in entries[sec]:
            if e.get("summary") and not e.get("description"):
                r.errors.append(f"{sec}:{e['id']}: summary 는 description(홈페이지 원문)이 있어야 함")
    fac_ids = {e["id"] for e in entries["facilities"]}
    for e in entries["facilities"]:  # 프로그램을 제공하는 시설은 실제 시설이어야 함
        if e.get("servedAt") is not None and (e["servedAt"] not in fac_ids or e["servedAt"] == e["id"]):
            r.errors.append(f"facilities:{e['id']}: servedAt '{e['servedAt']}' 이(가) facilities 에 없음")
    orgs = {e["id"]: e for e in entries["departments"] + entries["academic_units"]}
    for e in orgs.values():
        if e.get("partOf") is not None and e["partOf"] not in orgs:
            r.errors.append(f"{e['id']}: partOf '{e['partOf']}' 이(가) departments·academic_units 에 없음")
    for eid in orgs:  # partOf 순환 금지(이행 관계라 순환이면 자기 자신의 일부가 됨)
        seen, x = set(), eid
        while x in orgs and orgs[x].get("partOf"):
            if x in seen:
                r.errors.append(f"{eid}: partOf 가 순환함")
                break
            seen.add(x)
            x = orgs[x]["partOf"]
    for e in entries["procedures"]:
        label = f"procedures:{e['id']}"
        if e.get("department") not in D:
            r.errors.append(f"{label}: department '{e.get('department')}' 이(가) departments 에 없음")
        steps = e.get("steps")
        if not (isinstance(steps, list) and steps and all(isinstance(s, str) for s in steps)):
            r.errors.append(f"{label}: steps 는 비어 있지 않은 문자열 목록이어야 함")
        docs = e.get("documents")
        if docs is not None and not (isinstance(docs, list) and all(isinstance(d, str) for d in docs)):
            r.errors.append(f"{label}: documents 는 문자열 목록이어야 함")
        for p in e.get("places") or []:
            if p not in by_id:
                r.errors.append(f"{label}: places '{p}' 이(가) 데이터에 없음")
        if e.get("period") is not None and e["period"] not in C:
            r.errors.append(f"{label}: period '{e['period']}' 이(가) calendar 에 없음")
    for e in entries["calendar"]:
        label = f"calendar:{e['id']}"
        s, t = e.get("start"), e.get("end")
        if not (_iso(s) and _iso(t)):
            r.errors.append(f"{label}: start/end 는 'YYYY-MM-DD' 형식이어야 함")
        elif s > t:
            r.errors.append(f"{label}: start 가 end 보다 늦음")

    for e in entries["facilities"] + entries["departments"]:
        if e.get("hours") is None and e in entries["facilities"]:
            r.warnings.append(f"facilities:{e['id']}: hours 가 없어서 운영시간 질문에 답하지 못함")
        if e in entries["departments"] and not e.get("phone"):
            r.warnings.append(f"departments:{e['id']}: phone 이 없어서 연락처 질문에 답하지 못함")
        if e.get("phone") and not PHONE_HINT.search(str(e["phone"])):
            r.warnings.append(f"{e['id']}: phone '{e['phone']}' 이 '000-0000-0000' 형태가 아님 (검증기가 번호로 인식 못 함)")

    root = Path(data.get("documents_root") or ".")
    seen_docs = set()
    for i, d in enumerate(data.get("documents") or []):
        label = f"documents:{d.get('id', i)}"
        if not d.get("id") or d["id"] in by_id or d["id"] in seen_docs:
            r.errors.append(f"{label}: id 가 없거나 다른 개체와 겹침")
        seen_docs.add(d.get("id"))
        if not str(d.get("url", "")).startswith("https://"):
            r.errors.append(f"{label}: url(출처)이 필요함")
        if not (root / str(d.get("file", ""))).exists():  # 본문은 tools/crawl_docs 로 받는다(공개 저장소에는 없음)
            r.warnings.append(f"{label}: 본문 파일 '{d.get('file')}' 이(가) 없어 이 문서는 검색하지 않음")
        for x in (d.get("about") or []) + (d.get("publishedBy") or []):
            if x not in by_id:
                r.errors.append(f"{label}: about/publishedBy '{x}' 이(가) 데이터에 없음")

    for i, s in enumerate(data.get("services") or []):  # 업무: 번호는 맡은 부서 자료(전화·메모)에 있는 것만
        label = f"services:{s.get('id', i)}"
        prov = next((e for sec in SECTIONS for e in entries[sec] if e.get("id") == s.get("provider")), None)
        if not s.get("id") or s["id"] in by_id or not s.get("name") or not s.get("words"):
            r.errors.append(f"{label}: id·name·words 가 필요하고 id 는 다른 개체와 겹치면 안 됨")
        if not prov:
            r.errors.append(f"{label}: provider '{s.get('provider')}' 이(가) 데이터에 없음")
        elif not PHONE_HINT.fullmatch(str(s.get("phone", ""))) or str(s["phone"]) not in f"{prov.get('phone')} {prov.get('note') or ''}":
            r.errors.append(f"{label}: phone 은 provider 의 phone 이나 note 에 적힌 번호여야 함(출처 없는 번호 금지)")

    owners: dict[str, set[str]] = {}
    for sec in SECTIONS:
        for e in entries[sec]:
            for a in [e.get("name"), *(e.get("aliases") or [])]:
                if isinstance(a, str) and normalize(a):
                    owners.setdefault(normalize(a), set()).add(e["id"])
    for a, ids in sorted(owners.items()):
        if len(ids) > 1:
            r.warnings.append(f"이름/별칭 '{a}' 이(가) 여러 개체({', '.join(sorted(ids))})에 쓰임 — 질문 시 키오스크에서 가까운 곳을 골라 답함")
    return r
