"""공개 저장소용 사본 만들기.

학교 홈페이지 글을 그대로 옮긴 것과 개인 연락처는 빼고, 코드·온톨로지(사실과 출처 주소)·평가만 담은 사본을 만든다.
원본 폴더는 바꾸지 않는다.

빼는 것
  ontology/docs/*.md        학사안내 본문(학교 글 그대로). 받는 사람이 tools/crawl_docs 로 직접 받는다
  ontology/crawl/           학교 홈페이지 원본 HTML 캐시
  campus.yaml 의 description·summary   학과 홈페이지 소개 문장(그대로 옮긴 것)과 그 요약
  휴대폰 번호               campus.yaml 에서 지우고, 평가 기록에 남은 것은 가린다
  .venv, models, .cache, __pycache__, *.bak*  설치물·모델·백업
  service_intro.html        RAG 이전의 옛 소개 파일
  개발 메모 md 5개           ARCHITECTURE·ENGINE_OPTIONS·INTEGRATION·LAPTOP_SETUP·VOICE (README.md·ONTOLOGY.md 만 남김)
  tools/package_laptop.py   예전 노트북 배포용 압축 도구
  presentation.html         발표 자료(코드 저장소에는 두지 않음)

사용법 (프로젝트 루트에서):
    set PYTHONUTF8=1
    .venv\\Scripts\\python.exe -m tools.make_public            # ../stt-llm-tts-public 에 만든다
    .venv\\Scripts\\python.exe -m tools.make_public D:\\out\\repo
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
MARK = ".made_by_make_public"
SKIP_DIRS = {".venv", ".cache", "models", "__pycache__", ".git", ".pytest_cache", ".backup-before-popup"}
SKIP_PATHS = {"ontology/docs", "ontology/crawl", "service_intro.html", "school-helper-laptop.zip", ".env",
              # 개발 중 메모(공개 저장소에는 README.md·ONTOLOGY.md 만 둔다)와 예전 노트북 배포 도구
              "ARCHITECTURE.md", "ENGINE_OPTIONS.md", "INTEGRATION.md", "LAPTOP_SETUP.md", "VOICE.md",
              "tools/package_laptop.py",
              "presentation.html"}  # 발표 자료는 저장소가 아니라 따로 제출·공유
SKIP_FILE = re.compile(r"\.bak\d*$|\.pyc$|\.zip$")
MOBILE = re.compile(r"01[016789]-\d{3,4}-\d{4}")
GITIGNORE = """.venv/
__pycache__/
*.pyc
.env
.cache/
models/
.pytest_cache/
.DS_Store
*.bak*
# 학교 홈페이지 원문은 저장소에 넣지 않는다(tools/crawl_docs 로 각자 받음)
ontology/docs/*.md
!ontology/docs/README.md
ontology/crawl/
"""
DOCS_README = """# ontology/docs

학교 홈페이지 '학사안내' 본문을 문서 검색(RAG)용으로 받아 두는 곳입니다.
학교 글을 그대로 옮긴 것이라 공개 저장소에는 넣지 않았습니다. 프로젝트 루트에서 직접 받으세요.

    python -m tools.crawl_docs

받지 않아도 앱은 켜지고, 온톨로지 답(위치·전화·운영시간·추론)은 그대로 동작합니다. 문서 답만 "정보 없음"이 됩니다.
"""


def clean_yaml(text: str) -> tuple[str, dict]:
    """줄 단위로 지운다(주석·순서를 그대로 두려고). 지운 뒤에도 YAML 로 읽혀야 한다."""
    out, n = [], {"description": 0, "summary": 0, "mobile": 0}
    for line in text.splitlines(keepends=True):
        m = re.match(r"\s+(description|summary):", line)
        if m:
            n[m.group(1)] += 1
            continue
        if MOBILE.search(line):
            n["mobile"] += 1
            if re.match(r"\s+note:", line):
                continue
            raise SystemExit(f"휴대폰 번호가 note 가 아닌 줄에 있음, 손으로 확인: {line.strip()[:80]}")
        out.append(line)
    new = "".join(out)
    yaml.safe_load(new)
    return new, n


def main():
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "stt-llm-tts-public"
    dest = dest.resolve()
    if dest == ROOT or ROOT in dest.parents:
        raise SystemExit("원본 폴더 안에는 만들 수 없음")
    if dest.exists():
        if not (dest / MARK).exists():
            raise SystemExit(f"{dest} 가 이미 있고 이 스크립트가 만든 폴더가 아님. 다른 경로를 주세요.")
        keep_git = dest / ".git"
        for p in dest.iterdir():  # 이전에 만든 사본: .git 은 남기고 나머지를 새로 만든다
            if p == keep_git:
                continue
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    dest.mkdir(parents=True, exist_ok=True)

    copied = 0
    for src in ROOT.rglob("*"):
        rel = src.relative_to(ROOT)
        parts = rel.parts
        if any(x in SKIP_DIRS for x in parts) or any(rel.as_posix() == s or rel.as_posix().startswith(s + "/") for s in SKIP_PATHS):
            continue
        if src.is_dir() or SKIP_FILE.search(src.name):
            continue
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)
        copied += 1

    y = dest / "ontology" / "campus.yaml"
    new, n = clean_yaml(y.read_text(encoding="utf-8"))
    y.write_text(new, encoding="utf-8")
    (dest / "ontology" / "docs").mkdir(parents=True, exist_ok=True)
    (dest / "ontology" / "docs" / "README.md").write_text(DOCS_README, encoding="utf-8")
    (dest / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
    (dest / ".nojekyll").write_text("", encoding="utf-8")  # GitHub Pages 가 파일을 그대로 내보내게(온톨로지 IRI 주소)
    (dest / MARK).write_text("tools/make_public.py 가 만든 폴더. 다시 만들면 .git 말고는 지워진다.\n", encoding="utf-8")
    # OWL 파일도 정리한 YAML 로 다시 만든다(소개 문장이 남지 않게)
    import os
    subprocess.run([sys.executable, "-B", "-m", "tools.export_owl"], cwd=dest, check=True,
                   env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})  # 사본에 로컬 경로가 든 .pyc 를 남기지 않는다
    for c in list(dest.rglob("__pycache__")):
        shutil.rmtree(c, ignore_errors=True)

    masked = 0
    for p in (dest / "eval").glob("*"):  # 평가 기록에 남은 답 속 휴대폰 번호는 가린다(기록의 나머지는 그대로)
        s = p.read_text(encoding="utf-8")
        if MOBILE.search(s):
            masked += len(MOBILE.findall(s))
            p.write_text(MOBILE.sub("010-****-****", s), encoding="utf-8")
    left = [p for p in dest.rglob("*") if p.is_file() and p.suffix in (".yaml", ".ttl", ".md", ".json", ".jsonl", ".html", ".py", ".js")
            and MOBILE.search(p.read_text(encoding="utf-8", errors="ignore"))]
    print(f"[public] {dest}")
    print(f"[public] 파일 {copied}개 복사, campus.yaml 에서 소개 {n['description']}·요약 {n['summary']}·휴대폰 {n['mobile']}줄 제거, 평가 기록의 휴대폰 번호 {masked}곳 가림")
    if left:
        print("[public] 확인 필요: 휴대폰 번호 꼴이 남은 파일 " + ", ".join(str(p.relative_to(dest)) for p in left))


if __name__ == "__main__":
    main()
