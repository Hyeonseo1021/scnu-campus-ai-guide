"""국립순천대 홈페이지에서 온톨로지 원자료를 모으고 campus.yaml 과 비교한다.

사용법 (프로젝트 루트에서):
    set PYTHONUTF8=1
    .venv\\Scripts\\python.exe tools\\crawl_scnu.py            # 캐시가 있으면 다시 받지 않음
    .venv\\Scripts\\python.exe tools\\crawl_scnu.py --refresh  # 전부 새로 받음
    .venv\\Scripts\\python.exe tools\\crawl_scnu.py --only map,phones,calendar --no-candidates

출력 (ontology/crawl/):
    raw/                   원본 응답 캐시 (+ .meta.json 에 URL·받은 시각)
    buildings_floors.json  캠퍼스맵 건물별 층별 실 이름
    phones.json            전화번호안내(행정부서 menuCode=A, 부속시설 menuCode=C)
    calendar.json          학사일정 피드 전체
    REPORT.md              campus.yaml 과의 차이
    candidates.yaml        campus.yaml 형식의 추가 후보(제안일 뿐, 자동 반영 안 함)

원칙: 받아온 값만 쓴다. 받거나 해석하지 못한 부분은 건너뛰고 REPORT 에 적는다.
campus.yaml 은 읽기만 한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
YAML_PATH = ROOT / "ontology" / "campus.yaml"
OUT = ROOT / "ontology" / "crawl"
RAW = OUT / "raw"

BASE = "https://www.scnu.ac.kr"
UA = "campus-kiosk-crawler/0.1"
DELAY = 1.2          # 요청 사이 최소 간격(초)
TIMEOUT = 20.0
RETRIES = 2

MAP_PAGE = f"{BASE}/SCNU/campus/kakao/view.do?mi=1182"
MAP_LIST = f"{BASE}/SCNU/campus/list.do"
MAP_DETAIL = f"{BASE}/SCNU/campus/getData.do"
PHONE_MENUS = {
    "A": (1214, "행정부서"),
    "B": (1223, "스쿨(대학) 및 대학원"),   # 스쿨·대학 행정실. 전공별 번호는 여기 없음
    "C": (1224, "부속시설"),
}
PHONE_URL = BASE + "/SCNU/og/organiz/selectOrganizList.do?menuCode={menu}&mi={mi}"
PHONE_SUB_URL = BASE + "/SCNU/og/organiz/selectOrganizList.do?menuCode={menu}&prntDeptCode={code}&mi={mi}"
CAL_PAGE = f"{BASE}/haksa/sv/schdulView/schdulCalendarView.do?mi=1416"
CAL_FEED = f"{BASE}/haksa/sv/schdulView/selectSvList.do"

PHONE_RE = re.compile(r"0\d{1,2}-\d{3,4}-\d{4}")


# ───────────────────────────── 받기 (캐시·간격·재시도) ─────────────────────────────
class Fetcher:
    def __init__(self, refresh: bool):
        self.refresh = refresh
        self.last = 0.0
        self.client = httpx.Client(headers={"User-Agent": UA}, timeout=TIMEOUT, follow_redirects=True)
        self.network_calls = 0
        RAW.mkdir(parents=True, exist_ok=True)

    def _key(self, name: str) -> Path:
        return RAW / name

    def get(self, name: str, url: str, method: str = "GET", data: dict | None = None) -> tuple[str, str]:
        """(본문, 받은 시각 ISO) 를 돌려준다. name 은 캐시 파일 이름."""
        body_p = self._key(name)
        meta_p = body_p.with_name(body_p.name + ".meta.json")
        if body_p.exists() and meta_p.exists() and not self.refresh:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            return body_p.read_text(encoding="utf-8"), meta["fetched_at"]
        err: Exception | None = None
        for attempt in range(RETRIES + 1):
            wait = DELAY - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            self.network_calls += 1
            try:
                r = self.client.request(method, url, data=data)
                r.raise_for_status()
                text = r.text
                fetched = dt.datetime.now().astimezone().isoformat(timespec="seconds")
                body_p.write_text(text, encoding="utf-8")
                meta_p.write_text(json.dumps({"url": url, "method": method, "data": data, "status": r.status_code,
                                              "fetched_at": fetched}, ensure_ascii=False, indent=1), encoding="utf-8")
                return text, fetched
            except (httpx.HTTPError, httpx.InvalidURL) as e:
                err = e
                print(f"  ! {method} {url} 실패({attempt + 1}/{RETRIES + 1}): {e}", file=sys.stderr)
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"{url}: {err}")


# ───────────────────────────── 정규화 도구 ─────────────────────────────
def norm(s: str) -> str:
    """공백·괄호·기호를 지운다. '학생지원과(장애학생지원센터)' -> '학생지원과장애학생지원센터'."""
    return re.sub(r"[\s()\[\]{}<>（）·,./\-_:]+", "", html.unescape(s or "")).lower()


def norm_nobracket(s: str) -> str:
    """괄호 안 내용까지 지운다. '교직원식당(향림마루)' -> '교직원식당'."""
    return norm(re.sub(r"\([^)]*\)|（[^）]*）", "", html.unescape(s or "")))


def bracket_parts(s: str) -> list[str]:
    """'교직원식당(향림마루)' -> ['교직원식당', '향림마루']."""
    s = html.unescape(s or "")
    inner = re.findall(r"\(([^)]*)\)", s)
    outer = re.sub(r"\([^)]*\)", " ", s)
    return [p.strip() for p in [outer, *inner] if p.strip()]


def split_items(text: str) -> list[str]:
    """쉼표로 나누되 괄호 안 쉼표는 무시."""
    out, buf, depth = [], [], 0
    for ch in text:
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf))
    return [re.sub(r"\s+", " ", x).strip() for x in out if x.strip()]


# 층마다 반복되는 일반 실 이름: rooms 후보에서 뺀다(학과·부서 이름이 붙지 않아 안내에 쓸 수 없음).
GENERIC = {norm(x) for x in """
교수연구실 교수연수실 강의실 실험실 세미나실 학생회실 회의실 실습실 사무실 화장실 샤워실 탈의실 휴게실 연구실 연구소
행정실 학과사무실 대기실 문서고 창고 기계실 관리실 정독실 외래강사실 다용도실 보일러실 입주업체사무실 대회의실
중회의실 소회의실 세탁실 정보검색실 독서실 합동강의실 전산실 접견실 공급실 생활관 강사대기실 자료보관실 통신실
전기실 발전기실 소방펌프실 소방물탱크실 당직실 컴퓨터실습실 교양강의실 학생회실실험실 동아리실 열람실
""".split()}


OFFICE_SUFFIX = re.compile(r"(학과사무실|학과무실|사무실|행정실)$")
UNIT_SUFFIX = re.compile(r"(학전공|전공|학과|학부|과|학)$")


def office_of(n: str) -> str | None:
    """정규화된 지도 이름이 'X 학과사무실/행정실' 이면 X."""
    m = OFFICE_SUFFIX.search(n)
    if m and len(n) > len(m.group(1)):
        return n[: m.start()]
    return None


def stem(n: str) -> str:
    """'산림자원학전공'/'산림자원학과' -> '산림자원'. 너무 짧아지면 그대로."""
    s = UNIT_SUFFIX.sub("", n)
    return s if len(s) >= 2 else n


# ───────────────────────────── 1a. 캠퍼스맵 ─────────────────────────────
FLOOR_RE = re.compile(r"^\s*(?:(지하)\s*(\d*)\s*층?|(\d+)\s*층)\s*[:：]\s*(.*)$")
WING_RE = re.compile(r"^\s*<\s*([^<>]+?)\s*>\s*$")
COUNT_RE = re.compile(r"^\s*([^:：]+?)\s*[:：]\s*(\d+\s*실?.*)$")


def parse_detail(text: str) -> tuple[list[dict], list[str]]:
    """건물 상세 설명(cpDetailDc)을 [{name, floor, wing, segment, kind}] 로. 두 번째 값은 불확실 메모."""
    items: list[dict] = []
    notes: list[str] = []
    text = html.unescape(text or "").replace("\r\n", "\n").replace("\r", "\n")
    wing = None
    segment = 0
    seen_floors: set[tuple] = set()
    blank_before = False
    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            blank_before = True
            continue
        m = WING_RE.match(line)
        if m:
            wing = m.group(1)
            blank_before = False
            continue
        m = FLOOR_RE.match(line)
        if m:
            if m.group(1):
                floor = -int(m.group(2)) if m.group(2) else -1
            else:
                floor = int(m.group(3))
            key = (wing, segment, floor)
            if key in seen_floors:
                # 같은 건물 설명 안에서 같은 층이 다시 나옴 (예: 빈 줄 뒤 두 번째 목록). 어느 동인지 자료에 없음.
                segment += 1
                notes.append(f"'{line[:30]}' 부터 같은 층 번호가 다시 나옴(빈 줄 뒤 별도 목록) — 다른 동/별관일 수 있어 불확실")
            seen_floors.add((wing, segment, floor))
            for it in split_items(m.group(4)):
                items.append({"name": it, "floor": floor, "wing": wing, "segment": segment, "kind": "space"})
            blank_before = False
            continue
        m = COUNT_RE.match(line)
        if m:  # '아파트형 2인실 : 254실' 같은 객실 수 줄
            items.append({"name": m.group(1).strip(), "floor": None, "wing": wing, "segment": segment,
                          "kind": "room_type", "detail": m.group(2).strip()})
            continue
        if ":" in line or "：" in line:  # '공용실 : 세탁실, ...'
            head, _, rest = re.split(r"([:：])", line, maxsplit=1)
            for it in split_items(rest):
                items.append({"name": it, "floor": None, "wing": wing, "segment": segment, "kind": "space",
                              "group": head.strip()})
            continue
        for it in split_items(line):
            items.append({"name": it, "floor": None, "wing": wing, "segment": segment, "kind": "space"})
        blank_before = False
    return items, notes


def crawl_map(f: Fetcher) -> dict:
    text, fetched = f.get("map_list.json", MAP_LIST, method="POST")
    js = json.loads(text)
    if str(js.get("status")) != "200":
        raise RuntimeError(f"list.do status={js.get('status')}")
    out: dict = {}
    for b in js["list"]:
        code = f"{b['cpSe1']}{b['cpSe2']}"
        seq = b["cpImgSeq"]
        try:
            dtext, dfetched = f.get(f"map_detail_{seq}.json", MAP_DETAIL, method="POST", data={"cpImgSeq": str(seq)})
            d = json.loads(dtext)
            detail_src = f"{MAP_DETAIL} (POST cpImgSeq={seq})"
        except Exception as e:  # 상세가 안 되면 목록에 실린 설명으로 대신함
            print(f"  ! {code} 상세 실패, 목록 데이터 사용: {e}", file=sys.stderr)
            d, dfetched, detail_src = b, fetched, f"{MAP_LIST} (POST, 목록에 포함된 설명)"
        items, notes = parse_detail(d.get("cpDetailDc") or "")
        floors: dict[str, list[str]] = {}
        for it in items:
            fl = "unknown" if it["floor"] is None else str(it["floor"])
            if it.get("wing"):
                fl = f"{it['wing']}:{fl}"
            if it["segment"]:
                fl = f"{fl}#{it['segment'] + 1}"
            floors.setdefault(fl, []).append(it["name"])
        out[code] = {
            "mapCode": code, "name": d.get("cpNm"), "zone": b["cpSe1"], "cpImgSeq": seq,
            "lat": d.get("cpLat"), "lng": d.get("cpLng"), "vrUrl": d.get("cpVr") or None,
            "regDate": b.get("regDate"),
            "floors": floors, "items": items, "notes": notes,
            "raw": html.unescape(d.get("cpDetailDc") or ""),
            "source": MAP_PAGE, "endpoint": detail_src, "fetched_at": dfetched,
        }
    return out


# ───────────────────────────── 1b. 전화번호안내 ─────────────────────────────
class TableParser(HTMLParser):
    """'부서원' 캡션이 있는 표의 tbody 행만 [(tag, attrs, text)] 로 모은다."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[dict] = []
        self.tstack: list[dict] = []
        self.in_caption = False
        self.in_tbody = False
        self.row: list | None = None
        self.cell: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            t = {"caption": "", "rows": []}
            self.tstack.append(t)
            self.tables.append(t)
        elif not self.tstack:
            return
        elif tag == "caption":
            self.in_caption = True
        elif tag == "tbody":
            self.in_tbody = True
        elif tag == "tr" and self.in_tbody:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = {"tag": tag, "attrs": a, "text": []}
        elif tag == "br" and self.cell is not None:
            self.cell["text"].append("\n")

    def handle_endtag(self, tag):
        if not self.tstack:
            return
        if tag == "table":
            self.tstack.pop()
        elif tag == "caption":
            self.in_caption = False
        elif tag == "tbody":
            self.in_tbody = False
        elif tag == "tr" and self.row is not None:
            self.tstack[-1]["rows"].append(self.row)
            self.row = None
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.cell["text"] = re.sub(r"[ \t\r\f\v]+", " ", "".join(self.cell["text"])).strip()
            self.cell["text"] = re.sub(r"\s*\n\s*", " / ", self.cell["text"]).strip(" /")
            self.row.append(self.cell)
            self.cell = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"].append(data)
        elif self.in_caption and self.tstack:
            self.tstack[-1]["caption"] += data


def parse_phone_page(page: str) -> list[dict]:
    p = TableParser()
    p.feed(page)
    recs: list[dict] = []
    for t in p.tables:
        if "부서원" not in t["caption"]:
            continue
        # th 는 부서(colspan=2) 또는 부서/팀(colspan=1 두 개)일 수 있다. rowspan 으로 아래 행에 이어짐.
        level: list[list] = [[None, 0], [None, 0]]   # [이름, 남은 행 수]
        for row in t["rows"]:
            ths = [c for c in row if c["tag"] == "th"]
            tds = [c for c in row if c["tag"] == "td"]
            for lv in level:
                if lv[1] <= 0:
                    lv[0] = None
            if ths:
                rs = [int(c["attrs"].get("rowspan") or 1) for c in ths]
                cs = [int(c["attrs"].get("colspan") or 1) for c in ths]
                if len(ths) == 1 and cs[0] >= 2:
                    level[0] = [ths[0]["text"], rs[0]]
                    level[1] = [None, 0]
                elif len(ths) >= 2:
                    level[0] = [ths[0]["text"], rs[0]]
                    level[1] = [ths[1]["text"], rs[1]]
                elif level[0][0] is not None:   # colspan=1 하나: 하위 팀
                    level[1] = [ths[0]["text"], rs[0]]
                else:
                    level[0] = [ths[0]["text"], rs[0]]
            texts = [c["text"] for c in tds]
            phones = [i for i, x in enumerate(texts) if PHONE_RE.fullmatch(x.replace(" ", ""))]
            duty = texts[0] if texts and 0 not in phones else ""
            phone = texts[phones[0]] if phones else None
            fax = texts[phones[1]] if len(phones) > 1 else None
            if level[0][0] or phone:
                recs.append({"dept": level[0][0], "team": level[1][0], "duty": duty, "phone": phone,
                             "fax": fax})
            for lv in level:
                lv[1] -= 1
    return recs


def crawl_phones(f: Fetcher) -> list[dict]:
    out: list[dict] = []
    for menu, (mi, label) in PHONE_MENUS.items():
        root_url = PHONE_URL.format(menu=menu, mi=mi)
        page, _ = f.get(f"phones_{menu}_root.html", root_url)
        subs = []
        for m in re.finditer(r'href="[^"]*selectOrganizList\.do\?menuCode=' + menu
                             + r'&(?:amp;)?prntDeptCode=(\d+)&(?:amp;)?mi=' + str(mi) + r'"\s+title="([^"]+)"', page):
            code, title = m.group(1), re.sub(r"^\d+\.\s*", "", html.unescape(m.group(2))).strip()
            if title != "새창으로 열립니다." and code not in [s[0] for s in subs]:
                subs.append((code, title))
        if not subs:
            print(f"  ! 전화번호 {label}: 하위 메뉴(prntDeptCode)를 찾지 못함", file=sys.stderr)
        for code, title in subs:
            url = PHONE_SUB_URL.format(menu=menu, code=code, mi=mi)
            try:
                sp, fetched = f.get(f"phones_{menu}_{code}.html", url)
            except Exception as e:
                print(f"  ! 전화번호 {label} {title} 건너뜀: {e}", file=sys.stderr)
                continue
            recs = parse_phone_page(sp)
            if not recs:
                print(f"  ! 전화번호 {label} {title}: 표를 해석하지 못함", file=sys.stderr)
            for r in recs:
                out.append({"menu": label, "group": title, **r, "source": url, "fetched_at": fetched})
    return out


# ───────────────────────────── 1c. 학사일정 ─────────────────────────────
def crawl_calendar(f: Fetcher) -> list[dict]:
    page, _ = f.get("calendar_page.html", CAL_PAGE)
    m = re.search(r'id="sysId"[^>]*value="([^"]*)"', page)
    sys_id = (m.group(1) if m else "haksa")
    if sys_id == "haksa":   # 페이지 스크립트와 같은 규칙: haksa -> SCNU
        sys_id = "SCNU"
    text, fetched = f.get("calendar_feed.json", CAL_FEED, method="POST", data={"sysId": sys_id})
    out = []
    for e in json.loads(text):
        out.append({
            "seq": e.get("schdulSeq"), "title": (e.get("schdulTitle") or "").strip(),
            "start": (e.get("bgnde") or "").replace("/", "-"), "end": (e.get("endde") or "").replace("/", "-"),
            "allDay": e.get("alldayAt") == "Y", "content": (e.get("schdulCn") or "").strip() or None,
            "source": CAL_PAGE, "endpoint": f"{CAL_FEED} (POST sysId={sys_id})", "fetched_at": fetched,
        })
    out.sort(key=lambda x: (x["start"], x["end"], x["title"]))
    return out


# ───────────────────────────── 2. campus.yaml 읽기 ─────────────────────────────
def load_campus() -> dict:
    data = yaml.safe_load(YAML_PATH.read_text(encoding="utf-8")) or {}
    AREAS[:] = [a for a in data.get("areas") or [] if isinstance(a, dict)]
    return data


def entity_forms(e: dict, bname_forms: list[str]) -> tuple[set[str], set[str]]:
    """(어디서나 맞춰 볼 이름형, 자기 건물 안에서만 맞춰 볼 이름형)."""
    full: set[str] = set()
    local: set[str] = set()
    for a in [e.get("name"), *(e.get("aliases") or [])]:
        if not isinstance(a, str) or not a.strip():
            continue
        for v in {norm(a), norm_nobracket(a), *(norm(p) for p in bracket_parts(a))}:
            if v:
                full.add(v)
        for bf in bname_forms:
            n = norm(a)
            if bf and n.startswith(bf) and len(n) > len(bf):
                local.add(n[len(bf):])
    return full, local


def building_maps(campus: dict):
    by_code, by_id = {}, {}
    for b in campus.get("buildings") or []:
        by_id[b["id"]] = b
        if b.get("mapCode"):
            by_code[b["mapCode"]] = b
    return by_code, by_id


AREAS: list[dict] = []   # load_campus 가 채움: 여러 건물을 묶는 이름(학생생활관 등)


def building_name_forms(b: dict | None) -> list[str]:
    if not b:
        return []
    forms = {norm(b["name"]), norm_nobracket(b["name"])}
    for a in b.get("aliases") or []:
        forms.add(norm(a))
    for ar in AREAS:   # '학생생활관 식당' 처럼 묶음 이름이 앞에 붙은 경우
        if b["id"] in (ar.get("members") or []):
            forms |= {norm(x) for x in [ar.get("name"), *(ar.get("aliases") or [])] if isinstance(x, str)}
    return sorted((x for x in forms if x), key=len, reverse=True)


# ───────────────────────────── 3. 비교 ─────────────────────────────
def compare(campus: dict, bmap: dict | None, phones: list | None, cal: list | None) -> tuple[str, dict]:
    by_code, by_id = building_maps(campus)
    today = dt.date.today().isoformat()
    L: list[str] = []
    cand: dict = {}
    L.append("# 크롤링 결과와 campus.yaml 비교")
    L.append("")
    L.append(f"생성: {today} · 스크립트: `tools/crawl_scnu.py` · 기준 데이터: `ontology/campus.yaml` (읽기만 함)")
    L.append("")
    L.append("표시: **[불확실]** = 자동 비교라 사람이 확인해야 함. 이 보고서는 제안일 뿐이며 campus.yaml 을 바꾸지 않음.")
    L.append("")

    ents = []   # (section, e)
    for sec in ("facilities", "departments", "academic_units", "rooms", "areas"):
        for e in campus.get(sec) or []:
            if isinstance(e, dict) and e.get("id"):
                ents.append((sec, e))

    # ── (ii) 층/건물 불일치 ── (지도 기준)
    if bmap is not None:
        items_all = []  # (code, item)
        for code, b in bmap.items():
            for it in b["items"]:
                items_all.append((code, it))

        def item_forms(it) -> set[str]:
            nm = it["name"]
            forms = {x for x in {norm(nm), norm_nobracket(nm), *(norm(p) for p in bracket_parts(nm))} if x}
            # 'X 학과사무실' / 'X 행정실' 은 X 의 사무실로 봄
            forms |= {o for o in (office_of(x) for x in list(forms)) if o}
            return forms

        def item_stems(it) -> set[str]:
            return {stem(o) for o in (office_of(norm(it["name"])),) if o}

        ent_info = []
        for sec, e in ents:
            b = by_id.get(e.get("building"))
            full, local = entity_forms(e, building_name_forms(b))
            stems = {stem(x) for x in full} if sec == "academic_units" else set()
            ent_info.append((sec, e, b, full, local, stems))

        matched_items: set[int] = set()
        mism_floor, mism_bldg, notfound, nofloor_map = [], [], [], []
        fuzzy_ok, unplaced = [], []
        for sec, e, b, full, local, stems in ent_info:
            hits = []
            for idx, (code, it) in enumerate(items_all):
                f_it = item_forms(it)
                exact = bool(f_it & full)
                loc = b is not None and code == b.get("mapCode") and bool(f_it & local)
                fz = (not exact and not loc and b is not None and code == b.get("mapCode")
                      and bool(item_stems(it) & stems))
                if exact or loc or fz:
                    generic = bool(f_it & (full | local) and all(x in GENERIC for x in f_it & (full | local)))
                    hits.append((idx, code, it, exact, fz, generic))
            for idx, *_ in hits:
                matched_items.add(idx)
            label = f"`{sec}:{e['id']}` {e['name']}"
            if sec == "areas":
                continue
            if b is None:
                offs = [h for h in hits if h[3] and office_of(norm(h[2]["name"]))]
                if offs:
                    unplaced.append(f"- {label}: yaml 에 building 없음 → 지도 "
                                    + "; ".join(f"{bmap[h[1]]['name']}({h[1]}) {fmt_floor(h[2]['floor'])} '{h[2]['name']}'"
                                                for h in offs))
                continue
            bcode = b.get("mapCode")
            here = [h for h in hits if h[1] == bcode]
            elsewhere = [h for h in hits if h[1] != bcode and h[3]]
            fl = e.get("floor")
            src = str(e.get("source") or "")
            src_note = " (yaml 출처는 지도가 아님 — 공지 등 다른 자료 기준일 수 있음)" if src and "캠퍼스맵" not in src else ""
            if e.get("conflict"):
                src_note += " (yaml 에 conflict 로 이미 기록됨)"
            if here and all(h[4] for h in here):
                fz_floors = sorted({h[2]["floor"] for h in here if h[2]["floor"] is not None})
                tag = "" if (fl in fz_floors or not fz_floors) else f" **← 층 다름: yaml {fmt_floor(fl)}**"
                fuzzy_ok.append(f"- {label} ≈ 지도 {bcode} "
                                + ", ".join(f"{fmt_floor(h[2]['floor'])} '{h[2]['name']}'" for h in here) + tag)
                if tag:
                    mism_floor.append(f"- {label}: yaml {b['name']}({bcode}) {fmt_floor(fl)} ↔ 지도 "
                                      + ", ".join(fmt_floor(x) for x in fz_floors)
                                      + f" (지도 표기: {', '.join(sorted({h[2]['name'] for h in here}))}) "
                                      "**[불확실: 이름 어간만 일치]**")
                continue
            here = [h for h in here if not h[4]] or here
            if here:
                floors_here = sorted({h[2]["floor"] for h in here if h[2]["floor"] is not None})
                if fl is not None and floors_here and fl not in floors_here:
                    unsure = " **[불확실: 일반 이름으로 맞춤]**" if all(h[5] for h in here) else ""
                    mism_floor.append(f"- {label}: yaml {b['name']}({bcode}) {fmt_floor(fl)} ↔ 지도 "
                                      + ", ".join(fmt_floor(x) for x in floors_here)
                                      + f" (지도 표기: {', '.join(sorted({h[2]['name'] for h in here}))})"
                                      + unsure + src_note)
                elif fl is None and floors_here:
                    nofloor_map.append(f"- {label}: yaml 에 floor 없음 → 지도 {b['name']}({bcode}) "
                                       + ", ".join(fmt_floor(x) for x in floors_here)
                                       + (" **[불확실: 여러 층]**" if len(floors_here) > 1 else ""))
            elif elsewhere:
                where = "; ".join(f"{bmap[h[1]]['name']}({h[1]}) {fmt_floor(h[2]['floor'])} '{h[2]['name']}'"
                                  for h in elsewhere)
                mism_bldg.append(f"- {label}: yaml {b['name']}({bcode}) {fmt_floor(fl)} ↔ 지도에서는 {where}"
                                 + src_note + " **[불확실: 같은 이름의 다른 실이거나 지도가 오래됐을 수 있음]**")
            else:
                notfound.append(f"- {label}: yaml {b['name']}({bcode}) {fmt_floor(fl)} — 지도 상세에 같은 이름 없음"
                                + src_note)

        # 건물 자체 비교
        bdiff = []
        for code, mb in bmap.items():
            yb = by_code.get(code)
            if not yb:
                bdiff.append(f"- 지도 {code} {mb['name']}: campus.yaml buildings 에 mapCode {code} 없음")
                continue
            if norm(yb["name"]) != norm(mb["name"] or ""):
                bdiff.append(f"- {code}: 이름 yaml '{yb['name']}' ↔ 지도 '{mb['name']}'")
            for k in ("lat", "lng"):
                try:
                    if mb.get(k) and abs(float(mb[k]) - float(yb.get(k))) > 1e-6:
                        bdiff.append(f"- {code} {yb['name']}: {k} yaml {yb.get(k)} ↔ 지도 {mb[k]}")
                except (TypeError, ValueError):
                    bdiff.append(f"- {code} {yb['name']}: {k} 비교 불가 (yaml {yb.get(k)}, 지도 {mb.get(k)})")
            if (mb.get("vrUrl") or None) != (yb.get("vrUrl") or None):
                bdiff.append(f"- {code} {yb['name']}: vrUrl yaml {yb.get('vrUrl')} ↔ 지도 {mb.get('vrUrl')}")
        for code, yb in by_code.items():
            if code not in bmap:
                bdiff.append(f"- yaml {code} {yb['name']}: 지도 목록에 없음")

        L.append("## (ii) 이미 있는 개체의 층·건물 불일치 (캠퍼스맵 기준)")
        L.append("")
        L.append("이름/별칭을 공백·괄호를 빼고 맞춰 봄. 건물 이름이 앞에 붙은 별칭(예: '70주년기념관 농협은행')은 "
                 "그 건물 안에서만 앞부분을 떼고 맞춤. yaml 의 conflict/주석으로 이미 알려진 차이도 그대로 다시 나올 수 있음.")
        L.append("")
        L.append(f"### 층이 다름 ({len(mism_floor)})")
        L += mism_floor or ["- 없음"]
        L.append("")
        L.append(f"### 다른 건물에서만 발견됨 ({len(mism_bldg)})")
        L += mism_bldg or ["- 없음"]
        L.append("")
        L.append(f"### yaml 에 층이 없는데 지도에는 층이 있음 ({len(nofloor_map)})")
        L += nofloor_map or ["- 없음"]
        L.append("")
        L.append(f"### yaml 에 건물이 없는데 지도에는 사무실이 있음 ({len(unplaced)})")
        L += unplaced or ["- 없음"]
        L.append("")
        L.append(f"### 지도 상세에서 못 찾음 ({len(notfound)}) **[불확실]**")
        L.append("이름이 다르게 적혔거나 지도에 없는 정보(공지 등에서 옴)일 수 있음. 출처 칸을 확인할 것.")
        L += notfound or ["- 없음"]
        L.append("")
        L.append(f"### 참고: 이름 어간으로만 맞춘 학과·전공 ({len(fuzzy_ok)}) **[불확실]**")
        L.append("yaml '산림자원학전공' ↔ 지도 '산림자원학과 학과사무실' 처럼 전공/학과 꼬리를 떼고 같은 건물에서 맞춘 것.")
        L += fuzzy_ok or ["- 없음"]
        L.append("")
        L.append(f"### 건물 기본 정보 차이 ({len(bdiff)})")
        L += bdiff or ["- 없음 (49개 건물 이름·좌표·VR 링크 일치)"]
        L.append("")

        # ── (i) 지도에는 있지만 yaml 에 없는 실 ──
        L.append("## (i) 캠퍼스맵에 있지만 campus.yaml 에 없는 실·사무실·시설 (`rooms:` 후보)")
        L.append("")
        L.append("일반 이름(강의실·교수연구실·실험실·학생회실·화장실 등 앞에 학과명이 없는 것)과 객실 수 줄은 뺐음. "
                 "층이 '?' 인 것은 지도에 층 표기가 없는 것.")
        L.append("")
        rooms_cand = []
        total = 0
        for code, b in bmap.items():
            lines = []
            yb = by_code.get(code)
            bforms = building_name_forms(yb)
            seen = set()
            for it in b["items"]:
                idx = items_all.index((code, it))
                if idx in matched_items or it["kind"] != "space":
                    continue
                n = norm(it["name"])
                if n in GENERIC or norm_nobracket(it["name"]) in GENERIC or not n:
                    continue
                if n in bforms or (yb and n == norm(yb["name"])):
                    continue   # 건물 자기 이름(예: 체육관 안의 '체육관')
                key = (n, it["floor"], it.get("wing"), it["segment"])
                if key in seen:
                    continue
                seen.add(key)
                flag = []
                if it["segment"]:
                    flag.append("**[불확실: 같은 층이 다시 나온 두 번째 목록]**")
                if it.get("wing"):
                    flag.append(f"({it['wing']})")
                if re.search(r"학과무실|공학전공학 |학생회실 실험실", it["name"]):
                    flag.append("**[불확실: 원문 오타로 보임]**")
                lines.append(f"  - {fmt_floor(it['floor'])} {it['name']} {' '.join(flag)}".rstrip())
                rooms_cand.append((code, yb, it, b))
            if lines:
                total += len(lines)
                L.append(f"- **{code} {b['name']}** ({len(lines)})")
                L += lines
        L.append("")
        L.append(f"합계 {total}개.")
        L.append("")
        taken = set()
        for sec in ("buildings", "facilities", "departments", "academic_units", "rooms", "areas"):
            for e in campus.get(sec) or []:
                if isinstance(e, dict):
                    taken |= {norm(x) for x in [e.get("name"), *(e.get("aliases") or [])] if isinstance(x, str)}
        cand["rooms"] = make_room_candidates(rooms_cand, taken)
        for code, b in bmap.items():
            for n in b["notes"]:
                L.append(f"- **[불확실]** {code} {b['name']}: {n}")
        L.append("")
    else:
        L.append("## (i)/(ii) 캠퍼스맵: 받지 못해 비교 생략")
        L.append("")

    # ── (iii) 전화번호 ──
    if phones is not None:
        L.append("## (iii) 전화번호 차이")
        L.append("")
        by_dept: dict[str, list[dict]] = {}
        all_numbers: dict[str, list[dict]] = {}
        for r in phones:
            for key in filter(None, [r["dept"], r["team"]]):
                for k in {norm(key), norm_nobracket(key)}:
                    by_dept.setdefault(k, []).append(r)
            if r["phone"]:
                all_numbers.setdefault(r["phone"], []).append(r)
        differ, missing, unknown_num, notedir = [], [], [], []
        for sec, e in ents:
            full, _ = entity_forms(e, [])
            recs = []
            for k in full:
                recs += by_dept.get(k, [])
            recs = list({id(r): r for r in recs}.values())
            yphone = str(e.get("phone") or "").strip() or None
            label = f"`{sec}:{e['id']}` {e['name']}"
            if recs:
                nums = [r["phone"] for r in recs if r["phone"]]
                head = recs[0]
                main = head["phone"]
                top = "; ".join(f"'{r['duty'][:25]}' {r['phone']}" for r in recs if r["phone"])
                top = "; ".join(top.split("; ")[:3])
                if yphone and yphone not in nums:
                    where = all_numbers.get(yphone) or []
                    names = {norm_nobracket(x) for x in full}
                    if any(any(nm and nm in norm(w["duty"]) + norm(w["dept"] or "") for nm in names) for w in where):
                        pass   # 상위 부서 행에 'OO과장' 등으로 같은 이름이 적힌 번호 → 일치로 봄
                    elif where:
                        differ.append(f"- {label}: yaml {yphone} 은 디렉터리 {where[0]['group']} > {where[0]['dept']} "
                                      f"'{where[0]['duty'][:30]}' 번호 ↔ {head['dept']} 번호: {top} **[불확실]**")
                    else:
                        differ.append(f"- {label}: yaml {yphone} (디렉터리 어디에도 없음) ↔ {head['dept']} 번호: {top}")
                elif not yphone and sec in ("departments", "facilities", "academic_units"):
                    missing.append(f"- {label}: yaml 에 phone 없음 → 디렉터리 {head['group']} > {head['dept']}"
                                   f"{' > ' + head['team'] if head['team'] else ''}: {top}")
            elif yphone and yphone not in all_numbers:
                unknown_num.append((sec, e, yphone))
            # 메모에 적힌 번호도 확인
            for fld in ("note", "hoursNote"):
                for num in PHONE_RE.findall(str(e.get(fld) or "")):
                    if num not in all_numbers:
                        notedir.append(f"- {label}: {fld} 의 {num} — 디렉터리에 없음 **[불확실]**")
        # yaml 에 없는 부서
        yaml_names = set()
        for sec, e in ents:
            yaml_names |= entity_forms(e, [])[0]
        missing_depts = []
        seen = set()
        for r in phones:
            d = r["dept"]
            if not d or norm(d) in seen:
                continue
            seen.add(norm(d))
            if norm(d) not in yaml_names and norm_nobracket(d) not in yaml_names:
                missing_depts.append(f"{r['group']} > {d} ({r['phone'] or '번호 없음'})")
        L.append(f"### 번호가 다름 ({len(differ)})")
        L += differ or ["- 없음"]
        L.append("")
        L.append(f"### yaml 에 번호가 없음 — 디렉터리에는 있음 ({len(missing)})")
        L += missing or ["- 없음"]
        L.append("")
        L.append(f"### yaml 번호를 디렉터리에서 못 찾음 ({len(unknown_num)}) **[불확실]**")
        L.append("전화번호안내(행정부서·스쿨/대학원·부속시설)에는 전공·학과 사무실 번호가 없음. "
                 "학과 번호는 각 스쿨 홈페이지 등 다른 출처에서 확인해야 함.")
        units = [f"{e['name']} {ph}" for sec, e, ph in unknown_num if sec == "academic_units"]
        others = [f"- `{sec}:{e['id']}` {e['name']}: yaml {ph}" for sec, e, ph in unknown_num if sec != "academic_units"]
        L += others
        if units:
            L.append(f"- academic_units {len(units)}개: " + ", ".join(units))
        if not unknown_num:
            L.append("- 없음")
        L.append("")
        L.append(f"### note 에 적힌 번호를 디렉터리에서 못 찾음 ({len(notedir)})")
        L += notedir or ["- 없음"]
        L.append("")
        L.append(f"### 디렉터리에는 있지만 yaml 에 이름이 없는 부서 ({len(missing_depts)})")
        L.append("첫 행(보통 부서장/과장) 번호. 이름이 달라서 못 맞춘 것일 수 있음 **[불확실]**.")
        L += [f"- {x}" for x in missing_depts] or ["- 없음"]
        L.append("")
    else:
        L.append("## (iii) 전화번호: 받지 못해 비교 생략")
        L.append("")

    # ── (iv) 학사일정 ──
    if cal is not None:
        ycal = campus.get("calendar") or []
        lo = min((str(c["start"]) for c in ycal), default=today)
        window = [c for c in cal if c["end"] >= lo and "테스트" not in c["title"]]
        L.append("## (iv) 학사일정 차이")
        L.append("")
        L.append(f"피드 전체 {len(cal)}건 중 campus.yaml 의 가장 이른 일정({lo}) 이후에 끝나는 {len(window)}건을 비교. "
                 "제목은 공백·괄호를 빼고, 날짜는 정확히 같아야 같은 일정으로 봄.")
        L.append("")

        def tnorm(s):
            s = re.sub(r"제\s*(\d)\s*학기", r"\1학기", str(s))
            return norm(s)
        def ckey(w):
            return (w["seq"], w["start"], w["end"], w["title"])
        used = set()
        ymiss, ydate = [], []
        for c in ycal:
            s, e = str(c["start"]), str(c["end"])
            exact = [w for w in window if w["start"] == s and w["end"] == e and
                     (tnorm(w["title"]) == tnorm(c["name"]) or tnorm(c["name"]) in tnorm(w["title"])
                      or tnorm(w["title"]) in tnorm(c["name"]))]
            if exact:
                used.update(ckey(x) for x in exact)
                continue
            same_title = [w for w in window if tnorm(w["title"]) == tnorm(c["name"])]
            same_date = [w for w in window if w["start"] == s and w["end"] == e]
            if same_title:
                used.update(ckey(x) for x in same_title)
                ydate.append(f"- `{c['id']}` {c['name']}: yaml {s}~{e} ↔ 피드 "
                             + ", ".join(f"{w['start']}~{w['end']}" for w in same_title))
            elif same_date:
                used.update(ckey(x) for x in same_date)
                ydate.append(f"- `{c['id']}` {c['name']} ({s}~{e}): 같은 날짜의 피드 제목은 "
                             + ", ".join(f"'{w['title']}'" for w in same_date) + " **[불확실: 제목 표기 차이]**")
            else:
                ymiss.append(f"- `{c['id']}` {c['name']} ({s}~{e}) — 피드에서 못 찾음 **[불확실]**")
        new = [w for w in window if ckey(w) not in used]
        L.append(f"### 날짜 또는 제목이 다름 ({len(ydate)})")
        L += ydate or ["- 없음"]
        L.append("")
        L.append(f"### yaml 에만 있음 ({len(ymiss)})")
        L += ymiss or ["- 없음"]
        L.append("")
        L.append(f"### 피드에만 있음 — campus.yaml 에 없는 일정 ({len(new)})")
        L += [f"- {w['start']}~{w['end']} {w['title']} (seq {w['seq']})" for w in new] or ["- 없음"]
        L.append("")
        cand["calendar"] = [{
            "id": (f"cal_auto_{w['seq']}" if str(w["seq"]).isdigit()
               else f"cal_auto_{w['seq']}_{w['start'].replace('-', '')}"), "name": w["title"], "start": w["start"], "end": w["end"],
            "source": f"학사일정 {CAL_PAGE} (자동 수집 {w['fetched_at'][:10]})",
        } for w in new]
    else:
        L.append("## (iv) 학사일정: 받지 못해 비교 생략")
        L.append("")
    return "\n".join(L) + "\n", cand


def fmt_floor(fl) -> str:
    if fl is None:
        return "?층"
    return f"지하{-fl}층" if fl < 0 else f"{fl}층"


def make_room_candidates(rows, taken: set[str]) -> list[dict]:
    """rows: (mapCode, yaml 건물, 지도 항목, 지도 건물). taken: campus.yaml 에 이미 있는 이름(정규화).

    같은 건물에서 같은 이름이 여러 층에 있으면 한 항목으로 묶고, 짧은 이름이 다른 건물과 겹치면
    이름 앞에 건물 이름을 붙인다(질문 시 되묻지 않게).
    """
    groups: dict[tuple, dict] = {}
    for code, yb, it, b in rows:
        k = (code, norm(it["name"]), it.get("wing"), it["segment"])
        g = groups.setdefault(k, {"code": code, "yb": yb, "it": it, "b": b, "floors": []})
        if it["floor"] is not None and it["floor"] not in g["floors"]:
            g["floors"].append(it["floor"])
    count: dict[str, int] = {}
    for g in groups.values():
        count[norm(g["it"]["name"])] = count.get(norm(g["it"]["name"]), 0) + 1
    out = []
    for (code, n, wing, seg), g in groups.items():
        it, yb, b = g["it"], g["yb"], g["b"]
        bid = yb["id"] if yb else None
        rid = f"room_{code.lower()}_" + hashlib.sha1(f"{code}|{wing}|{seg}|{n}".encode()).hexdigest()[:6]
        name = it["name"]
        notes = []
        if count[n] > 1 or n in taken:
            bshort = re.sub(r"\(.*?\)", "", (yb or {}).get("name") or b["name"]).strip()
            name = f"{bshort} {name}"
            notes.append(f"이름 앞에 건물명 붙임(지도 원문: {it['name']})")
        e = {"id": rid, "name": name, "building": bid}
        if g["floors"]:
            e["floor"] = min(g["floors"])
            if len(g["floors"]) > 1:
                notes.append("다른 층에도 있음: " + ", ".join(fmt_floor(x) for x in sorted(g["floors"])))
        e["source"] = f"캠퍼스맵 {b['name']} 상세 {MAP_PAGE} (지도 등록 {b['regDate']}, 자동 수집 {b['fetched_at'][:10]})"
        if wing:
            notes.append(wing)
        if seg:
            notes.append("불확실: 같은 층이 다시 나온 두 번째 목록(어느 동인지 지도에 없음)")
        if it.get("group"):
            notes.append(f"지도 묶음: {it['group']}")
        if not g["floors"]:
            notes.append("지도에 층 표기 없음")
        if not bid:
            notes.append(f"불확실: campus.yaml 에 mapCode {code} 건물 없음")
        if notes:
            e["crawlNote"] = "; ".join(notes)
        out.append(e)
    return out


# ───────────────────────────── main ─────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="캐시를 무시하고 다시 받음")
    ap.add_argument("--only", default="map,phones,calendar", help="쉼표로: map,phones,calendar")
    ap.add_argument("--no-candidates", action="store_true", help="candidates.yaml 을 쓰지 않음")
    args = ap.parse_args()
    parts = {p.strip() for p in args.only.split(",") if p.strip()}
    OUT.mkdir(parents=True, exist_ok=True)
    f = Fetcher(args.refresh)
    problems = []

    def load_prev(name):
        p = OUT / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    bmap = phones = cal = None
    if "map" in parts:
        print("캠퍼스맵 …")
        try:
            bmap = crawl_map(f)
            (OUT / "buildings_floors.json").write_text(json.dumps(bmap, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"  건물 {len(bmap)}개, 항목 {sum(len(b['items']) for b in bmap.values())}개")
        except Exception as e:
            problems.append(f"캠퍼스맵: {e}")
            print(f"  ! 캠퍼스맵 건너뜀: {e}", file=sys.stderr)
    else:
        bmap = load_prev("buildings_floors.json")
    if "phones" in parts:
        print("전화번호안내 …")
        try:
            phones = crawl_phones(f)
            (OUT / "phones.json").write_text(json.dumps(phones, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"  기록 {len(phones)}개, 부서 {len({(r['group'], r['dept']) for r in phones})}개")
        except Exception as e:
            problems.append(f"전화번호안내: {e}")
            print(f"  ! 전화번호안내 건너뜀: {e}", file=sys.stderr)
    else:
        phones = load_prev("phones.json")
    if "calendar" in parts:
        print("학사일정 …")
        try:
            cal = crawl_calendar(f)
            (OUT / "calendar.json").write_text(json.dumps(cal, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"  일정 {len(cal)}건 ({cal[0]['start']} ~ {cal[-1]['end']})" if cal else "  일정 0건")
        except Exception as e:
            problems.append(f"학사일정: {e}")
            print(f"  ! 학사일정 건너뜀: {e}", file=sys.stderr)
    else:
        cal = load_prev("calendar.json")

    report, cand = compare(load_campus(), bmap, phones, cal)
    if problems:
        report += "\n## 받지 못한 부분\n\n" + "\n".join(f"- {p}" for p in problems) + "\n"
    (OUT / "REPORT.md").write_text(report, encoding="utf-8")
    print(f"REPORT.md 작성 (네트워크 요청 {f.network_calls}회)")
    if not args.no_candidates:
        header = ("# 자동 수집 후보 (tools/crawl_scnu.py). 제안일 뿐 — 검토 후 campus.yaml 에 직접 옮길 것.\n"
                  "# rooms: 캠퍼스맵 건물 상세에는 있지만 campus.yaml 에 없는 실. crawlNote 는 옮길 때 지울 것.\n"
                  "# calendar: 학사일정 피드에는 있지만 campus.yaml 에 없는 일정. id 는 임시.\n")
        (OUT / "candidates.yaml").write_text(
            header + yaml.safe_dump(cand, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")
        print(f"candidates.yaml 작성 (rooms {len(cand.get('rooms', []))}, calendar {len(cand.get('calendar', []))})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
