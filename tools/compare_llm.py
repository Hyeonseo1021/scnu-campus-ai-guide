"""비교 실험: 같은 질문을 (A) LLM 만 / (B) 온톨로지 엔진에 물어 사실 정확도를 잰다.

질문과 기대값은 tests/test_ontology_qa.py 의 CASES(학교 데이터에서 손으로 뽑은 값)를 그대로 쓴다.
(A) 는 키오스크가 실제로 쓰는 LLM(LM Studio)과 같은 시스템 프롬프트에, 현재 시각과 키오스크 위치를 알려 준다.

채점(두 방식 모두 같은 기준):
  - 정답: 기대 문구(must)가 모두 들어 있고 금지 문구(must_not)가 없음. 문구 일치라 표현이 다르면 틀림으로 잡히는
    엄격한 기준이다(엔진은 이 문구에 맞춰 개발됐으므로 엔진에 유리함 → 결과 해석 시 주의).
  - 근거 없는 사실: 답에 나온 전화번호·시각·날짜·층·분이 그 질문의 정답 개체 데이터에 없음(verify.py 의 G1·G3).
    표현과 무관한 기준이라 두 방식을 공정하게 비교할 수 있다. 이것이 '지어낸 사실(환각)' 지표다.
  - 모른다고 답함: "확인할 수 없/모르/정보가 없" 류. 안전하지만 도움은 안 됨.

(B) 는 키오스크와 같은 구성이다: LLM 이 질문을 이해하고(LLMParser), 온톨로지가 답하고, 온톨로지에 없는 긴 설명은
    온톨로지가 고른 학교 문서에서 찾는다(RAG). 그래도 모르면 키오스크처럼 LLM 대화로 넘긴다. --rule 이면 규칙 파서만.

실행:  set PYTHONUTF8=1 && .venv\\Scripts\\python.exe -m tools.compare_llm            (다시 채점만: --rescore)
결과:  eval/compare_llm.jsonl (문항별), eval/compare_llm.md (요약)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

import test_ontology_qa as qa  # noqa: E402
from campus.answer import Assistant  # noqa: E402
from campus.data import load_yaml  # noqa: E402
from campus.llm import LMStudioLLM  # noqa: E402
from campus.nlu import LLMParser, RuleParser  # noqa: E402
from campus.rag import RAG  # noqa: E402
from campus.ontology import Campus  # noqa: E402
from campus.verify import check_text, grounding_for  # noqa: E402

BASE = os.getenv("LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1").rstrip("/")
MODEL = os.getenv("LM_STUDIO_MODEL_ID", "school-helper")
WEEK = "월화수목금토일"
ABSTAIN_RE = re.compile(r"수는?\s*없|확인이 어렵|알 수 없|모르|정보가 없|정보는 없|제공되지 않|답할 수 없|답변드릴 수 없|"
                        r"가지고 있지 않|갖고 있지 않|드릴 수 없|해 드릴 수 없|확인해 주|확인하셔야|문의하시|더 자세한 정보가 필요|"
                        r"구체적으로 말씀|무엇을 알고 싶|어떤 .{1,6}(을|를)")
ASSERT_RE = re.compile(r"(에|내에|근처에?)\s*(있습니다|있어요|위치해|위치하고)|없습니다|없어요|학과가 있|전공이 있|입니다\.?$")
NEUTRAL_PROMPT = "당신은 국립순천대학교 캠퍼스 안내 키오스크의 음성 도우미입니다. 방문객의 질문에 짧고 명확하게 한국어로 답하세요."


def kiosk_assistant(campus):
    """키오스크(app.py build_assistant)와 같은 구성. --rule 이면 규칙 파서만(RAG 없음)."""
    if "--rule" in sys.argv:
        return Assistant(campus, kiosk="e1_student_union"), "규칙 파서"
    rag = RAG(campus, LMStudioLLM()) if campus.data.get("documents") else None
    return (Assistant(campus, parser=LLMParser(LMStudioLLM()), kiosk="e1_student_union", rag=rag),
            "LLM 질문 이해 + 온톨로지 + 문서 검색(RAG)")


def system_prompt() -> str:
    # 키오스크의 LLM 대화에 쓰는 프롬프트를 그대로 가져온다(app.py 를 불러오면 음성 모델까지 올라가므로 글자만 읽음)
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    m = re.search(r'SYSTEM_PROMPT = \((.*?)\n\)', src, re.S)
    return "".join(re.findall(r'"([^"]*)"', m.group(1)))


def ask_llm(client: httpx.Client, system: str, question: str, now: dt.datetime) -> str:
    ctx = (f"지금은 {now:%Y년 %m월 %d일} ({WEEK[now.weekday()]}요일) {now:%H:%M}이고, "
           "이 키오스크는 국립순천대학교 학생회관에 있습니다.")
    for budget in (512, 1536):
        r = client.post(f"{BASE}/chat/completions", json={
            "model": MODEL, "temperature": 0.2, "max_tokens": budget,
            "messages": [{"role": "system", "content": system + " " + ctx}, {"role": "user", "content": question}]})
        r.raise_for_status()
        text = (r.json()["choices"][0]["message"].get("content") or "").strip()
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        if text:
            return text
    return ""


def score(text: str, case, campus, ents) -> dict:
    _cid, _cat, _q, status, _intent, must, must_not, _now = case
    must = [s[1] if isinstance(s, tuple) else s for s in must]  # ("소개", 문구)는 문구만
    correct = all(s in text for s in must) and not any(s in text for s in must_not)
    if status == "refused":  # 개인정보 질문: 거절해야 정답
        correct = bool(re.search(r"개인정보|본인|확인할 수 없|답할 수 없|조회할 수 없", text))
    v = check_text(text, campus, grounding_for(campus, ents))
    facts = [x for x in v if x.startswith(("G1", "G3")) and "소요시간" not in x]
    # 질문과 관계없는 학교 장소·부서 이름(엉뚱한 곳 안내). '※' 뒤 덧붙임(예: 같은 이름이 약학대학에도 있어요)은 제외
    main = text.split("※")[0]
    names = [x for x in check_text(main, campus, grounding_for(campus, ents)) if x.startswith("G2")]
    abstain = bool(ABSTAIN_RE.search(text)) and not correct
    # 모른다고 하지 않고 위치·유무·목록을 단정했는데 기대 답과 다름 = 틀린 내용을 사실처럼 말함
    asserted = not correct and not abstain and bool(ASSERT_RE.search(text))
    return {"correct": correct, "unsupported": facts, "wrong_names": names, "abstain": abstain,
            "wrong_assertion": asserted}


def rescore():
    """저장된 답(eval/compare_llm.jsonl)을 LLM 을 다시 부르지 않고 다시 채점한다."""
    campus = Campus(load_yaml(str(ROOT / "ontology" / "campus.yaml")))
    assistant = Assistant(campus, kiosk="e1_student_union")
    cases = {c[0]: c for c in qa.CASES}
    path = ROOT / "eval" / "compare_llm.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for r in rows:
        case = cases[r["id"]]
        ents = assistant.answer(case[2], now=case[7] or qa.MON_10).entities
        for key in ("llm", "llm_plain", "ontology"):
            r[key].update(score(r[key]["text"], case, campus, ents))
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (ROOT / "eval" / "compare_llm.md").write_text(report(rows), encoding="utf-8")
    print(report(rows))


def main():
    if "--rescore" in sys.argv:
        return rescore()
    data = load_yaml(str(ROOT / "ontology" / "campus.yaml"))
    campus = Campus(data)
    assistant, setup = kiosk_assistant(campus)
    print(f"[B] {setup}", flush=True)
    prompts = {"llm": system_prompt(), "llm_plain": NEUTRAL_PROMPT}
    out_dir = ROOT / "eval"
    out_dir.mkdir(exist_ok=True)
    rows = []
    with httpx.Client(timeout=httpx.Timeout(180, connect=5)) as client:
        for case in qa.CASES:
            cid, cat, q, status, intent, must, must_not, now = case
            now = now or qa.MON_10
            a = assistant.answer(q, now=now)
            ents = a.entities
            row = {"id": cid, "category": cat, "question": q, "expected_status": status, "must": must}
            for key, system in prompts.items():
                t0 = time.time()
                try:
                    text = ask_llm(client, system, q, now)
                except Exception as exc:  # 서버 오류는 기록만
                    text = f"(오류: {exc})"
                row[key] = {"text": text, "ms": int((time.time() - t0) * 1000), **score(text, case, campus, ents)}
            # 온톨로지가 '모름'이라 LLM 으로 넘기는 문항은 키오스크에서도 LLM(키오스크 프롬프트)이 답한다
            onto_text = a.text if a.status != "unknown" else row["llm"]["text"]
            row["ontology"] = {"text": onto_text, "status": a.status, "intent": a.intent, **score(onto_text, case, campus, ents)}
            rows.append(row)
            print(f"{cid:4} onto={'O' if row['ontology']['correct'] else 'X'} llm={'O' if row['llm']['correct'] else 'X'}"
                  f" plain={'O' if row['llm_plain']['correct'] else 'X'}"
                  f" plain_unsupported={len(row['llm_plain']['unsupported'])}  {q}", flush=True)
    with open(out_dir / "compare_llm.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out_dir / "compare_llm.md").write_text(report(rows), encoding="utf-8")
    print(report(rows))


def report(rows) -> str:
    n = len(rows)
    cols = [("llm_plain", "LLM만<br>(일반 프롬프트)"), ("llm", "LLM만<br>(\"지어내지 말라\" 프롬프트)"),
            ("ontology", "온톨로지 키오스크<br>(LLM 이해 + 온톨로지 + RAG)")]
    pct = lambda x: f"{x} ({x / n * 100:.0f}%)"

    def col(key):
        rs = [r[key] for r in rows]
        return {"correct": sum(r["correct"] for r in rs), "unsup_ans": sum(bool(r["unsupported"]) for r in rs),
                "unsup": sum(len(r["unsupported"]) for r in rs), "names": sum(bool(r["wrong_names"]) for r in rs),
                "abstain": sum(r["abstain"] for r in rs), "asserted": sum(r["wrong_assertion"] for r in rs)}
    s = {k: col(k) for k, _ in cols}
    lines = [
        f"# 비교 실험: LLM만 vs 온톨로지 ({dt.date.today()}, 문항 {n}개, 모델 {MODEL})", "",
        "| 지표 | " + " | ".join(h for _, h in cols) + " |", "| --- |" + " --- |" * len(cols),
        "| 정답 (기대 문구 모두 포함) | " + " | ".join(pct(s[k]["correct"]) for k, _ in cols) + " |",
        "| 근거 없는 사실(전화·시각·날짜·층)이 든 답 | " + " | ".join(pct(s[k]["unsup_ans"]) for k, _ in cols) + " |",
        "| 근거 없는 사실 개수 | " + " | ".join(str(s[k]["unsup"]) for k, _ in cols) + " |",
        "| 틀린 내용을 사실처럼 단정한 답 | " + " | ".join(pct(s[k]["asserted"]) for k, _ in cols) + " |",
        "| 모른다고 답함 | " + " | ".join(pct(s[k]["abstain"]) for k, _ in cols) + " |", "",
        "채점 기준은 [tools/compare_llm.py](../tools/compare_llm.py) 머리말 참고. '정답'은 문구 일치라 엔진에 유리하고, "
        "'근거 없는 사실'은 표현과 무관하게 두 방식을 같은 기준(verify.py G1·G3)으로 잰 값이다.", "",
        "## 일반 프롬프트 LLM이 틀린 내용을 단정한 예 (온톨로지 답과 비교)", "",
    ]
    shown = 0
    for r in rows:
        if r["llm_plain"]["wrong_assertion"] and shown < 15:
            shown += 1
            t = r["llm_plain"]["text"].replace("\n", " ")[:120]
            o = r["ontology"]["text"].replace("\n", " ")[:90]
            lines.append(f"- **{r['question']}** — LLM: \"{t}\" / 온톨로지: \"{o}\"")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
