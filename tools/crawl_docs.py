"""RAG 문서 모으기: 학교 홈페이지 '학사안내' 본문을 받아 문서(scnu:Document)로 만든다.

사용법 (프로젝트 루트에서):
    set PYTHONUTF8=1
    .venv\\Scripts\\python.exe -m tools.crawl_docs            # 캐시가 있으면 다시 받지 않음
    .venv\\Scripts\\python.exe -m tools.crawl_docs --refresh  # 전부 새로 받음

출력:
    ontology/docs/<id>.md      본문(제목·소제목·목록·표·그림 설명을 글로 바꿈)
    ontology/documents.yaml    문서 목록. 온톨로지가 읽는다:
                                 publishedBy  페이지 아래 '전화 : ...[부서]' 칸의 부서 → departments 의 개체
                                 about        이 페이지를 출처로 쓰는 개체(절차 등) + 제목과 이름이 같은 개체
    ontology/crawl/raw_docs/   원본 HTML 캐시

원칙: 받아온 글만 쓴다. 본문을 고치거나 보태지 않는다. 연결하지 못한 부서·개체는 비워 두고 보고한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import re
import sys
import time
from html.parser import HTMLParser
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology"))

BASE = "https://www.scnu.ac.kr"
MENU_PAGE = f"{BASE}/haksa/cm/cntnts/cntntsView.do?mi=1449&cntntsId=1311"
OUT_DOCS = ROOT / "ontology" / "docs"
OUT_INDEX = ROOT / "ontology" / "documents.yaml"
RAW = ROOT / "ontology" / "crawl" / "raw_docs"
UA = "campus-kiosk-crawler/0.1"
DELAY = 1.2
# 학사안내 메뉴 중 문서가 아닌 것(다른 사이트·지도·개인정보처리방침·하위 메뉴만 있는 묶음 페이지는 본문이 비어 걸러진다)
SKIP_TITLES = {"강의실안내", "향림광장", "개인정보처리방침", "취업정보"}


def fetch(url: str, refresh: bool) -> str:
    RAW.mkdir(parents=True, exist_ok=True)
    key = re.sub(r"\W+", "_", url.split("?", 1)[-1])[:80]
    path = RAW / f"{key}.html"
    if path.exists() and not refresh:
        return path.read_text(encoding="utf-8")
    time.sleep(DELAY)
    r = httpx.get(url, headers={"User-Agent": UA}, timeout=20, follow_redirects=True)
    r.raise_for_status()
    path.write_text(r.text, encoding="utf-8")
    return r.text


def menu(page: str) -> list[tuple[str, str]]:
    out, seen = [], set()
    for href, text in re.findall(r'<a[^>]+href="([^"]*cntntsView\.do\?mi=\d+[^"]*)"[^>]*>(.*?)</a>', page, re.S):
        title = re.sub(r"<[^>]+>|\s+", " ", text).strip()
        url = html.unescape(href)
        if not url.startswith("/haksa/") or title in SKIP_TITLES or url in seen:
            continue
        seen.add(url)
        out.append((title, BASE + url))
    return out


class TextOf(HTMLParser):
    """본문 HTML → 읽을 수 있는 글. 소제목은 '## ', 목록은 '- ', 표는 한 줄에 '칸 | 칸', 그림은 alt 글."""

    BLOCK = {"p", "div", "br", "tr", "ul", "ol", "table", "h3", "h4", "h5", "li"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.cur: list[str] = []
        self.skip = 0
        self.cells: list[str] | None = None

    def flush(self):
        t = re.sub(r"\s+", " ", "".join(self.cur)).strip()
        if t:
            self.lines.append(t)
        self.cur = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "caption"):
            self.skip += 1
        elif tag in ("h3", "h4", "h5"):
            self.flush()
            self.cur.append("## ")
        elif tag == "li":
            self.flush()
            self.cur.append("- ")
        elif tag == "tr":
            self.flush()
            self.cells = []
        elif tag in ("td", "th") and self.cells is not None:
            self.flush_cell_start = len(self.cur)
        elif tag == "img" and a.get("alt", "").strip() and not re.search(r"\.(png|jpe?g|gif)$", a["alt"].strip(), re.I):
            self.cur.append(f" [그림: {a['alt'].strip()}] ")
        elif tag == "br":
            self.cur.append(" ")
        elif tag in self.BLOCK and self.cells is None:
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style", "caption"):
            self.skip -= 1
        elif tag in ("td", "th") and self.cells is not None:
            self.cells.append(re.sub(r"\s+", " ", "".join(self.cur)).strip())
            self.cur = []
        elif tag == "tr" and self.cells is not None:
            row = " | ".join(c for c in self.cells if c)
            if row:
                self.lines.append(row)
            self.cells, self.cur = None, []
        elif tag in ("h3", "h4", "h5", "li", "p") and self.cells is None:
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.cur.append(data)

    def text(self) -> str:
        self.flush()
        out = [ln for ln in self.lines if ln not in ("-", "##")]
        return "\n".join(out)


def parse(page: str) -> dict | None:
    # 본문 영역: 편집기 페이지는 <!-- 내용 -->~<!-- //내용 -->, 탭 페이지는 위쪽 탭 목록 뒤~담당자 칸 앞
    i, j = page.find("<!-- 내용 -->"), page.find("<!-- //내용 -->")
    if i < 0 or j < 0:
        i = page.rfind("UPPER TAB END-->")
        i = i + len("UPPER TAB END-->") if i >= 0 else page.find('id="cntntsView"')
        ends = [k for k in (page.find("<!-- //페이지뷰 -->", i), page.find('<div class="respon_box">', i),
                            page.find("<!-- 자료관리자", i)) if k > i]
        if i < 0 or not ends:
            return None
        j = min(ends)
    p = TextOf()
    p.feed(page[i:j])
    body = p.text()
    crumbs = re.search(r'class="location"(.*?)</(?:ul|div)>', page, re.S)
    path = [re.sub(r"\s+", " ", html.unescape(x)).strip() for x in re.findall(r">([^<>]+)<", crumbs.group(1))] if crumbs else []
    path = [x for x in path if x and x not in ("HOME", "홈")]
    box = re.search(r'<div class="respon_box">\s*<ul>(.*?)</ul>', page, re.S)
    box_text = re.sub(r"<[^>]+>", " ", box.group(1)) if box else ""
    phone = re.search(r"전화\s*:\s*(0\d{1,2}-\d{3,4}-\d{4})\s*\[([^\]]+)\]", box_text)
    updated = re.search(r"업데이트\s*:\s*(\d{4})/(\d{2})/(\d{2})", box_text)
    return {
        "body": body,
        "path": path,
        "phone": phone.group(1) if phone else None,
        "office": phone.group(2).strip() if phone else None,
        "updated": "-".join(updated.groups()) if updated else None,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args(argv)

    from campus.data import load_yaml
    from campus.ontology import Campus
    from campus.linking import Linker

    campus = Campus(load_yaml(str(ROOT / "ontology" / "campus.yaml")))
    linker = Linker(campus)
    # 담당 칸의 이름 → 개체. 부서가 먼저, 없으면 전화가 있는 시설·구역(도서관, 보건진료실, 학생생활관)
    by_name = {}
    for kind in ("department", "facility", "area", "building"):
        for eid, e in campus.entities.items():
            if e["kind"] == kind:
                for n in [e["name"], *e.get("aliases", [])]:
                    by_name.setdefault(n, eid)

    today = dt.date.today().isoformat()
    items = menu(fetch(MENU_PAGE, args.refresh))
    OUT_DOCS.mkdir(parents=True, exist_ok=True)
    docs, report = [], []
    for title, url in items:
        cid = re.search(r"cntntsId=(\d+)", url).group(1)
        try:
            d = parse(fetch(url, args.refresh))
        except httpx.HTTPError as exc:
            report.append(f"받기 실패 {title} {url}: {exc}")
            continue
        if not d or len(d["body"]) < 80:
            report.append(f"본문 없음(묶음 페이지로 봄) {title} {url}")
            continue
        doc_id = f"doc_haksa_{cid}"
        offices = [x.strip() for x in re.split(r"[,·]", d["office"] or "") if x.strip()]
        publisher = [by_name[x] for x in offices if x in by_name]
        for x in offices:
            if x not in by_name:
                report.append(f"부서 연결 못 함 '{x}' ({title})")
        # about: 이 페이지를 출처로 쓰는 개체(데이터가 직접 가리킴) + 제목이 개체 이름과 같으면 그 개체
        about = [eid for eid, e in campus.entities.items() if f"cntntsId={cid}" in str(e.get("source", "")) and e["kind"] != "department"]
        ms, _ = linker.find_mentions(title)
        about += [m.eid for m in ms if m.eid not in about and campus.entities[m.eid]["kind"] in ("procedure", "facility", "area", "building", "department")
                  and campus.name(m.eid) == title]
        (OUT_DOCS / f"{doc_id}.md").write_text(
            f"# {title}\n\n출처: {url}\n경로: {' > '.join(d['path'])}\n\n{d['body']}\n", encoding="utf-8")
        entry = {"id": doc_id, "title": title, "url": url, "path": " > ".join(d["path"]), "file": f"docs/{doc_id}.md"}
        if publisher:
            entry["publishedBy"] = publisher
        if about:
            entry["about"] = about
        if d["phone"]:
            entry["phone"] = d["phone"]
        entry["updated"] = d["updated"]
        entry["retrieved"] = today
        docs.append(entry)
        print(f"{doc_id} {title} ({len(d['body'])}자) 부서={d['office']}→{publisher} about={about}", flush=True)

    OUT_INDEX.write_text(
        "# tools/crawl_docs.py 가 만든 RAG 문서 목록. 직접 고치지 말고 다시 실행한다.\n"
        "# publishedBy·about 은 온톨로지 개체 id. 온톨로지는 이 관계로 RAG 검색 범위를 정한다.\n"
        + yaml.safe_dump({"documents": docs}, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")
    print(f"\n문서 {len(docs)}개 → {OUT_INDEX.relative_to(ROOT)}")
    for r in report:
        print("  -", r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
