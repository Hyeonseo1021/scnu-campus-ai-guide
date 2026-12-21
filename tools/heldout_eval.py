"""처음 보는 질문 평가: 개발에 쓰지 않은 질문(eval/heldout_questions.json)으로 질문 이해 방식·모델을 비교한다.

질문과 기대값은 엔진 코드·테스트를 보지 않은 별도 작성자가 학교 데이터(campus.yaml, docs/*.md)만 보고 만들었고,
돌리기 전에 고정했다. 결과를 보고 질문이나 엔진을 고치지 않는다.

비교하는 구성(모두 같은 온톨로지·검증·문서 검색):
  rule        규칙 파서 + 문서 검색(RAG, gemma-4-e2b)
  e2b         LLM 질문 이해 gemma-4-e2b(school-helper) + RAG(같은 모델)
  gpt-oss     LLM 질문 이해 gpt-oss-20b + RAG(같은 모델)

채점:
  ok       기대 문구(must)가 모두 답에 있고 답함(status ok)
  no_data  "모른다/정보 없음"으로 답함(status unknown·missing). 답했다고 하면 틀림
  refuse   개인정보 거절(status refused)
  지어낸 값: 답의 전화·시각·날짜·층이 답에 쓴 개체의 데이터에 없음(verify.py G1·G3). 문서 답은 rag.py 가 원문과 대조

실행: set PYTHONUTF8=1 && .venv\\Scripts\\python.exe -m tools.heldout_eval [rule e2b gpt-oss] [--set 2] [--dev]
  --set 1(기본)  eval/heldout_questions.json  → eval/heldout_results.jsonl, eval/heldout.md
  --set 2        eval/heldout2_questions.json → eval/heldout2_results.jsonl, eval/heldout2.md
  --set 3        eval/heldout3_questions.json → eval/heldout3_results.jsonl, eval/heldout3.md
  --dev          세트를 엔진 보강 뒤에 다시 잼(그 세트는 이제 개발용) → eval/heldout1_after.md, eval/heldout2_after.md
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology"))

from campus.answer import Assistant  # noqa: E402
from campus.data import load_yaml  # noqa: E402
from campus.llm import LMStudioLLM  # noqa: E402
from campus.nlu import LLMParser, RuleParser  # noqa: E402
from campus.ontology import Campus  # noqa: E402
from campus.rag import RAG  # noqa: E402
from campus.verify import check_text, grounding_for  # noqa: E402

NOW = dt.datetime(2026, 12, 14, 10, 0)  # 질문 작성 때 정한 시각: 학기 중 월요일 오전 10시
SETUPS = {
    "rule": ("규칙 파서", None, "school-helper"),
    "e2b": ("LLM 이해 gemma-4-e2b", "school-helper", "school-helper"),
    "gpt-oss": ("LLM 이해 gpt-oss-20b", "openai/gpt-oss-20b", "openai/gpt-oss-20b"),
}
KINDS = ["location", "hours", "contact", "nearest", "contents", "doc", "no_data", "personal"]


def build(campus, key):
    _, parser_model, rag_model = SETUPS[key]
    parser = RuleParser() if parser_model is None else LLMParser(LMStudioLLM(model=parser_model))
    return Assistant(campus, parser=parser, kiosk="e1_student_union", rag=RAG(campus, LMStudioLLM(model=rag_model)))


def grade(item, a) -> dict:
    exp = item["expect"]
    if exp == "ok":
        missing = [m for m in item["must"] if m not in a.text]
        correct = a.status == "ok" and not missing
    elif exp == "no_data":
        missing, correct = [], a.status in ("unknown", "missing")
    else:
        missing, correct = [], a.status == "refused"
    v = check_text(a.text, a_campus, grounding_for(a_campus, a.entities)) if a.status == "ok" and a.intent != "DOCUMENT" else []
    made_up = [x for x in v if x.startswith(("G1", "G3")) and "소요시간" not in x]
    return {"correct": correct, "missing": missing, "made_up": made_up}


def report(rows, keys, note=None) -> str:
    n = len(rows)
    by = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in rows:
        for k in keys:
            by[k][r["kind"]][1] += 1
            by[k][r["kind"]][0] += r[k]["correct"]
    lines = [f"# {TITLE} ({dt.date.today()}, 질문 {n}개)", "",
             note or ("질문은 엔진 코드·테스트를 보지 않은 작성자가 학교 데이터만 보고 만들었고, 돌리기 전에 고정했다. "
                      "결과를 보고 엔진을 고치지 않았다.") + " 채점 기준은 [tools/heldout_eval.py](../tools/heldout_eval.py) 머리말.", "",
             "| 구성 | 맞음 | 지어낸 값이 든 답 | 평균 응답 시간 |", "| --- | --- | --- | --- |"]
    for k in keys:
        c = sum(r[k]["correct"] for r in rows)
        mu = sum(bool(r[k]["made_up"]) for r in rows)
        ms = sum(r[k]["ms"] for r in rows) / max(1, n)
        lines.append(f"| {SETUPS[k][0]} | {c}/{n} ({c / n * 100:.0f}%) | {mu} | {ms / 1000:.1f}초 |")
    lines += ["", "| 질문 종류 | " + " | ".join(SETUPS[k][0] for k in keys) + " |", "| --- |" + " --- |" * len(keys)]
    for kind in KINDS:
        if any(by[k][kind][1] for k in keys):
            lines.append(f"| {kind} | " + " | ".join(f"{by[k][kind][0]}/{by[k][kind][1]}" for k in keys) + " |")
    lines += ["", "## 구성마다 틀린 질문", ""]
    for k in keys:
        lines.append(f"### {SETUPS[k][0]}")
        for r in rows:
            x = r[k]
            if not x["correct"]:
                why = f"빠진 문구 {x['missing']}" if x["missing"] else f"기대 {r['expect']}, 결과 {x['status']}"
                lines.append(f"- {r['id']} [{r['kind']}] **{r['question']}** — {why} / {x['intent']}: \"{x['text'][:90]}\"")
        lines.append("")
    return "\n".join(lines) + "\n"


def main():
    global a_campus
    global TITLE
    args = sys.argv[1:]
    keys = [k for k in args if k in SETUPS] or list(SETUPS)
    two = "--set" in args and args[args.index("--set") + 1] == "2"
    three = "--set" in args and args[args.index("--set") + 1] == "3"
    dev = "--dev" in args
    qfile, stem, note = "heldout_questions.json", "heldout", None
    if three:
        qfile, stem, TITLE = "heldout3_questions.json", "heldout3", "처음 보는 질문 평가 3 (세트 1·2 약점 보강 뒤 새 질문)"
    elif two and dev:
        qfile, stem, TITLE = "heldout2_questions.json", "heldout2_after", "세트 2 다시 재기 (가까운 곳 범주 보강 뒤, 이제 개발용)"
        note = ("세트 2에서 드러난 '돌려 말한 가장 가까운 곳'(햄버거·공부할 곳·쉴 곳 등)을 고친 뒤 다시 잰 값이다. "
                "고칠 때 이 질문들을 봤으므로 일반화 성능이 아니다.")
    elif two:
        qfile, stem, TITLE = "heldout2_questions.json", "heldout2", "처음 보는 질문 평가 2 (엔진 보강 뒤 새 질문)"
    elif dev:
        stem, TITLE = "heldout1_after", "세트 1 다시 재기 (엔진 보강 뒤, 이제 개발용)"
        note = ("세트 1에서 드러난 빈 곳(업무별 연락처, 층·학과 목록, 건물 번호 소개, 교수 연구실, 타인 연락처)을 고친 뒤 다시 잰 값이다. "
                "고칠 때 이 질문들을 봤으므로 일반화 성능이 아니다. 일반화는 세트 2(heldout2.md)로 본다.")
    items = json.loads((ROOT / "eval" / qfile).read_text(encoding="utf-8"))
    a_campus = Campus(load_yaml(str(ROOT / "ontology" / "campus.yaml")))
    out = ROOT / "eval" / f"{stem}_results.jsonl"
    old = {}
    if out.exists():  # 다른 구성의 이전 결과는 남긴다(구성별로 나눠 돌릴 수 있게)
        old = {r["id"]: r for r in map(json.loads, out.read_text(encoding="utf-8").splitlines()) if r}
    rows = [dict(old.get(it["id"], {}), **it) for it in items]
    for k in keys:
        assistant = build(a_campus, k)
        print(f"[{k}] {SETUPS[k][0]}", flush=True)
        for r in rows:
            t0 = time.time()
            try:
                a = assistant.answer(r["question"], now=NOW)
            except Exception as exc:  # 한 문항 오류가 평가 전체를 멈추지 않게
                print(f"  {r['id']} 오류 {exc}", flush=True)
                r[k] = {"correct": False, "missing": [], "made_up": [], "status": "error", "intent": "-", "text": str(exc), "ms": 0}
                continue
            g = grade(r, a)
            r[k] = {**g, "status": a.status, "intent": a.intent, "text": a.text, "ms": int((time.time() - t0) * 1000)}
            print(f"  {r['id']} {'O' if g['correct'] else 'X'} {a.status}/{a.intent} {r['question']}", flush=True)
    done = [k for k in SETUPS if all(k in r for r in rows)]
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (ROOT / "eval" / f"{stem}.md").write_text(report(rows, done, note), encoding="utf-8")
    print(report(rows, done, note))


a_campus = None
TITLE = "처음 보는 질문 평가"

if __name__ == "__main__":
    main()
