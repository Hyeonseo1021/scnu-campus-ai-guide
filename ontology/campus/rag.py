"""RAG: 온톨로지에 없는 긴 설명(조건·자격·예외·서류)을 학교 홈페이지 문서에서 찾아 답한다.

경계(ONTOLOGY.md 1장): 관계·짧은 값·추론에 쓰는 정보는 온톨로지, 문단으로 된 설명과 조건은 RAG.
온톨로지가 하는 일
  - 검색 범위: 질문의 개체 X 에 대해 추론기가 만든 X relevantDocument D 만 찾는다
    (X 를 다룬 문서 + X 가 낸 문서 + 상위 조직의 문서). 개체가 없을 때만 전체 문서에서 찾는다.
  - 문의처: 답과 함께 문서를 낸 부서의 전화(온톨로지 값)를 알려 준다.
RAG 가 하는 일
  - 문서를 소제목 단위 조각으로 나눠 두 가지로 찾고 순위를 합친다(RRF).
      글자 2-gram BM25: 같은 낱말(조사·띄어쓰기에 강함)
      임베딩(bge-m3, LM Studio): 뜻이 같은 다른 말(재수강 ↔ 재이수). 서버가 없으면 BM25 만 쓴다.
  - LLM 이 찾은 조각만 보고 답한다. 답은 조각에 그대로 있는 문장(quote)을 근거로 내야 하고,
    답에 나온 숫자는 모두 조각에 있어야 한다. 아니면 답하지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .textutil import normalize

CHUNK_MAX = 700  # 조각 최대 글자 수(LLM 입력을 짧게)
K1, B = 1.2, 0.75
MIN_SCORE = 4.0  # BM25 가 이보다 낮고
MIN_COS = 0.5    # 임베딩 유사도도 이보다 낮으면 '관련 문서 없음'
TOP_K = 4
EMBED_MODEL = "text-embedding-bge-m3"

SCOPE_QUERY = "SELECT ?doc WHERE { ?e scnu:relevantDocument ?doc . ?doc a scnu:Document }"
RAG_SYSTEM = (
    "너는 순천대 캠퍼스 안내 키오스크야. 아래 [문서] 조각만 보고 질문에 답해.\n"
    "규칙:\n"
    "- 문서에 답이 있으면 1~2문장, 존댓말(~요)로 짧게 답한다. 문서에 없는 숫자·날짜·이름을 쓰지 않는다.\n"
    "- quote 에는 답의 근거가 된 문장이나 표의 한 줄을 문서에서 한 글자도 바꾸지 말고 그대로 옮긴다(150자 이내, 여러 줄이면 줄바꿈으로).\n"
    "- 문서에 질문에 대한 직접적인 답이 없으면 answer 를 null 로 한다. 관련만 있고 답이 아닌 내용(정의, 다른 주제)으로 대신 답하지 않는다. 추측하지 않는다.\n"
    '형식(JSON 하나만): {"answer": "<답 또는 null>", "chunk": <근거 조각 번호>, "quote": "<문서 그대로의 문장>"}'
)
NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def bigrams(text: str) -> list[str]:
    t = re.sub(r"[^0-9a-z가-힣]", "", normalize(text).lower())
    return [t[i:i + 2] for i in range(len(t) - 1)] or ([t] if t else [])


STOP_WORDS = {"어떻게", "어디", "어디서", "어디로", "언제", "얼마", "얼마나", "무엇", "뭐", "뭐야", "몇", "무슨", "어떤",
              "알려줘", "알려", "주세요", "하려면", "하는", "하나", "할", "수", "있어", "있나", "있어요", "가능해", "가능",
              "해", "해요", "돼", "되나", "방법", "법", "좀", "그", "이", "내는", "받을", "싶어", "이상", "이하", "까지", "부터",
              "궁금해", "필요한", "필요해", "뭘", "뭔가", "대해", "대한", "관련", "신청", "기간", "정보", "문의", "점"}
TAIL_RE = re.compile(r"(으로|에서|에게|하려면|하는데|하면|이랑|랑|하고|까지|부터|은|는|이|가|을|를|에|의|도|만|로|와|과|야|요)$")


VERB_RE = re.compile(r"(해|해요|해야|했어|돼|돼야|되나|되요|려면|으면|하면|할까|나요|니|래|줘|써|봐|싶어|있어|없어)$")


def key_words(question: str) -> list[list[str]]:
    """질문의 핵심 낱말(조사를 뗀 꼴도 함께): '성적 이의신청 할 수 있어?' → [['성적'], ['이의신청']]."""
    out = []
    for w in re.findall(r"[0-9A-Za-z가-힣]+", question):
        forms = [w]
        while len(forms[-1]) > 2 and TAIL_RE.search(forms[-1]):  # '이상이야' → '이상이' → '이상'
            forms.append(TAIL_RE.sub("", forms[-1]))
        if any(f in STOP_WORDS for f in forms) or VERB_RE.search(w) or len(forms[-1]) < 2:
            continue
        out.append(forms)
    return out


# 같은 것을 다르게 쓰는 말(표기 차이). 사실이 아니라 낱말 대응이다
SAME_WORDS = {"와이파이": ["wifi", "무선랜", "무선"], "노선": ["코스"], "기숙사": ["생활관"], "학식": ["식당"],
              "인터넷": ["무선랜", "네트워크"], "등록금": ["수업료"], "졸업": ["학위"],
              "최고": ["최대"], "최대": ["최고"], "재수강": ["재이수"]}


def word_in(word: str, text: str) -> bool:
    """낱말이 그대로 있거나, 글자 2-gram 의 2/3 이상이 있다('교직이수' ↔ '교직 과정 이수')."""
    t = squash(text).lower()
    if any(w.lower() in t for w in [word, *SAME_WORDS.get(word, [])]):
        return True
    bg = [word[i:i + 2] for i in range(len(word) - 1)]
    return len(bg) >= 3 and sum(b in t for b in bg) / len(bg) >= 2 / 3


ORG_RE = re.compile(r"[가-힣A-Za-z+·]{2,}(?:전공|학과|학부|센터|스쿨)")


def squash(s: str) -> str:
    return re.sub(r"[\s\"'“”‘’·•\-|]", "", s)


class Embedder:
    """LM Studio 임베딩. 조각 벡터는 docs/embeddings.npz 에 캐시(본문이 바뀐 조각만 다시 계산)."""

    def __init__(self, cache: Path, model: str = EMBED_MODEL, base_url: str | None = None):
        import os
        self.cache, self.model = cache, model
        self.base_url = (base_url or os.getenv("LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1")).rstrip("/")

    def embed(self, texts: list[str]):
        import httpx
        import numpy as np
        out = []
        for i in range(0, len(texts), 32):
            r = httpx.post(f"{self.base_url}/embeddings", json={"model": self.model, "input": texts[i:i + 32]}, timeout=180)
            r.raise_for_status()
            out += [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
        v = np.array(out, dtype="float32")
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    def matrix(self, texts: list[str]):
        import numpy as np
        keys = [hashlib.sha1(f"{self.model}\n{t}".encode()).hexdigest() for t in texts]
        known = {}
        if self.cache.exists():
            z = np.load(self.cache)
            known = dict(zip(z["keys"].tolist(), z["vecs"]))
        missing = [i for i, k in enumerate(keys) if k not in known]
        if missing:
            for i, v in zip(missing, self.embed([texts[i] for i in missing])):
                known[keys[i]] = v
            np.savez(self.cache, keys=np.array(keys), vecs=np.stack([known[k] for k in keys]))
        return np.stack([known[k] for k in keys])


@dataclass
class Chunk:
    doc: str
    title: str
    url: str
    heading: str
    text: str
    tf: Counter = field(default_factory=Counter)
    n: int = 0


@dataclass
class DocAnswer:
    text: str
    doc: str
    title: str
    url: str
    quote: str
    chunk: str
    scope: list[str]
    reasoning: list[str]


class DocSearch:
    def __init__(self, documents: list[dict], root: str | Path, embedder: Embedder | None = None):
        self.docs = {d["id"]: d for d in documents}
        self.embedder, self.vecs = embedder, None
        self.chunks: list[Chunk] = []
        for d in documents:
            path = Path(root) / d["file"]
            if not path.exists():  # 공개 저장소에는 학교 원문을 넣지 않는다: tools/crawl_docs 로 받은 문서만 검색
                continue
            body = path.read_text(encoding="utf-8")
            body = body.split("\n\n", 2)[-1]  # 머리(제목·출처·경로) 빼고 본문
            for heading, text in self._split(body):
                ch = Chunk(d["id"], d["title"], d["url"], heading, text)
                # 문서 제목·소제목은 본문보다 무겁게(두 번 셈)
                toks = bigrams(f"{d['title']} {d.get('path', '')} {heading}") * 2 + bigrams(text)
                ch.tf, ch.n = Counter(toks), len(toks)
                self.chunks.append(ch)
        self.df = Counter(t for ch in self.chunks for t in ch.tf)
        self.avg = sum(ch.n for ch in self.chunks) / max(1, len(self.chunks))
        if embedder is not None and self.chunks:
            try:
                self.vecs = embedder.matrix([f"{ch.title} > {ch.heading}\n{ch.text}" for ch in self.chunks])
            except Exception:
                self.vecs = None  # 임베딩 서버가 없으면 BM25 만

    def _bm25(self, query: str, idx: list[int]) -> dict[int, float]:
        q = Counter(bigrams(query))
        N = len(self.chunks)
        out = {}
        for i in idx:
            ch, s = self.chunks[i], 0.0
            for t, qf in q.items():
                f = ch.tf.get(t)
                if f:
                    idf = math.log(1 + (N - self.df[t] + 0.5) / (self.df[t] + 0.5))
                    s += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * ch.n / self.avg))
            if s > 0:
                out[i] = s
        return out

    @staticmethod
    def _split(body: str):
        """'## 소제목' 단위로 자르고, 긴 것은 줄 단위로 CHUNK_MAX 안에서 다시 나눈다. 바로 위 소제목을 붙여 둔다."""
        heading, raw, buf, group = "", "", [], ""
        sections = []
        for line in body.splitlines():
            if line.startswith("## "):
                h = line[3:].strip()
                if buf:
                    sections.append((heading, buf))
                elif raw:
                    # 내용 없는 소제목(예: '휴학' 바로 아래 '정의')은 묶음 제목: 다음 묶음 제목까지 뒤 소제목 앞에 붙인다
                    group = raw
                raw, heading, buf = h, (f"{group} > {h}" if group else h), []
            elif line.strip():
                buf.append(line)
        if buf:
            sections.append((heading, buf))
        for h, lines in sections:
            cur = []
            for ln in lines:
                if cur and len("\n".join(cur + [ln])) > CHUNK_MAX:
                    yield h, "\n".join(cur)
                    cur = []
                cur.append(ln[:CHUNK_MAX])
            if cur:
                yield h, "\n".join(cur)

    def search(self, query: str, docs: set[str] | None = None, k: int = TOP_K) -> list[tuple[float, Chunk]]:
        """BM25 와 임베딩 순위를 RRF 로 합친다. 반환 점수는 관련성 표시용(BM25, 임베딩 유사도 중 하나라도 기준을 넘어야 함)."""
        idx = [i for i, ch in enumerate(self.chunks) if docs is None or ch.doc in docs]
        bm = self._bm25(query, idx)
        cos = {}
        if self.vecs is not None and idx:
            try:
                qv = self.embedder.embed([query])[0]
                sims = self.vecs[idx] @ qv
                cos = {i: float(x) for i, x in zip(idx, sims)}
            except Exception:
                cos = {}
        rank = {}
        for scores in (bm, cos):
            for r, i in enumerate(sorted(scores, key=lambda i: -scores[i])):
                rank[i] = rank.get(i, 0) + 1 / (60 + r)
        ok = [i for i in rank if bm.get(i, 0) >= MIN_SCORE or cos.get(i, 0) >= MIN_COS]
        ok.sort(key=lambda i: -rank[i])
        self.debug = {i: (round(bm.get(i, 0), 1), round(cos.get(i, 0), 2)) for i in ok[:k]}
        return [(max(bm.get(i, 0) / 10, cos.get(i, 0)), self.chunks[i]) for i in ok[:k]]


def parse_reply(raw: str) -> dict:
    """LLM 답(JSON)을 읽는다. 출력 한도로 잘려 JSON 이 깨져도 answer·quote 는 살린다
    (잘린 quote 도 문서 글의 앞부분이라 그대로 검사할 수 있다)."""
    raw = raw or ""
    m = re.search(r"\{.*\}", raw, re.S)
    if m:
        try:
            out = json.loads(m.group(0))
            if isinstance(out, dict):
                return out
        except json.JSONDecodeError:
            pass
    out = {}
    for key in ("answer", "quote"):
        f = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)', raw, re.S)
        if f:
            try:
                out[key] = json.loads(f'"{f.group(1).rstrip(chr(92))}"')
            except json.JSONDecodeError:
                out[key] = f.group(1)
    c = re.search(r'"chunk"\s*:\s*"?(\d+)', raw)
    if c:
        out["chunk"] = c.group(1)
    return out


class RAG:
    def __init__(self, campus, llm):
        data = campus.data
        self.campus, self.llm = campus, llm
        if hasattr(llm, "max_tokens"):
            llm.max_tokens = max(llm.max_tokens, 700)  # 답 + 근거 문장
        root = Path(data.get("documents_root") or ".")
        self.search = DocSearch(data.get("documents") or [], root, Embedder(root / "docs" / "embeddings.npz"))
        self.last: dict = {}

    # ---- 온톨로지: 검색 범위 ----
    def scope(self, eids: list[str]) -> tuple[set[str] | None, list[str]]:
        """개체들에 대해 추론기가 만든 relevantDocument. 없으면 None(전체 검색)."""
        R = self.campus.reasoner
        docs: set[str] = set()
        trace: list[str] = []
        for e in eids:
            if e not in self.campus.entities:
                continue
            # 추론된 그래프에 SPARQL 로 묻는다. relevantDocument 는 자료에 한 줄도 없고 추론기만 만든 관계다
            found = sorted(r["doc"] for r in R.select(SCOPE_QUERY, e=e) if r["doc"] in self.search.docs)
            docs.update(found)
            if found:
                trace.append(f"[SPARQL] SELECT ?doc WHERE {{ scnu:{e} scnu:relevantDocument ?doc . ?doc a scnu:Document }}"
                             f" → {len(found)}건")
                trace += self._why(e, found[0])
        return (docs or None), trace

    def _why(self, eid: str, doc: str) -> list[str]:
        """eid relevantDocument doc 가 왜 나왔나: 어떤 자료와 어떤 공리를 거쳤나."""
        c, d = self.campus, self.search.docs[doc]
        name, title = c.name(eid), d["title"]
        if eid in (d.get("about") or []):
            return [f"[자료] 문서 '{title}' about {name}",
                    f"[역관계] subjectOf = about의 반대 ⇒ {name} subjectOf '{title}'",
                    f"[하위속성] subjectOf ⊑ relevantDocument ⇒ {name}의 검색 범위에 '{title}'"]
        if eid in (d.get("publishedBy") or []):
            return [f"[자료] 문서 '{title}' publishedBy {name}",
                    f"[역관계] publishes = publishedBy의 반대 ⇒ {name} publishes '{title}'",
                    f"[하위속성] publishes ⊑ relevantDocument ⇒ {name}의 검색 범위에 '{title}'"]
        for up in c.reasoner.objects(eid, "partOf"):
            if up in (d.get("about") or []) + (d.get("publishedBy") or []):
                return [f"[자료] {name} partOf {c.name(up)}",
                        f"[자료] 문서 '{title}' publishedBy/about {c.name(up)}",
                        f"[연쇄] partOf ∘ relevantDocument ⇒ {name}의 검색 범위에 상위 조직 문서 '{title}'"]
        return [f"[추론] {name} relevantDocument '{title}'"]

    def _school_names(self) -> list[str]:
        if not hasattr(self, "_names"):
            ents = self.campus.entities.values()
            self._names = sorted({n for e in ents if e["kind"] in ("department", "building", "facility", "area")
                                  for n in [e["name"], *e.get("aliases", [])] if len(n) >= 4}, key=len, reverse=True)
        return self._names

    def contact(self, doc: str) -> tuple[str, str] | None:
        """문서를 낸 곳의 이름과 전화(온톨로지 값)."""
        c = self.campus
        for x in self.search.docs[doc].get("publishedBy") or []:
            if c.entities.get(x, {}).get("phone"):
                return c.name(x), str(c.entities[x]["phone"])
        ph = self.search.docs[doc].get("phone")
        return (None, ph) if ph else None

    # ---- RAG: 찾고, 답하고, 확인 ----
    def answer(self, question: str, eids: list[str] | None = None) -> DocAnswer | None:
        scope, trace = self.scope(eids or [])
        hits = self.search.search(question, scope)
        if scope is not None and not hits:
            hits = self.search.search(question, None)  # 범위 안에 없으면 전체에서 한 번 더(범위 밖이라고 기록)
            trace.append("[검색] 범위 안 문서에서 찾지 못해 전체 문서에서 찾음")
            scope_used = None
        else:
            scope_used = scope
        self.last = {"question": question, "scope": sorted(scope) if scope else None,
                     "hits": [(round(s, 2), ch.title, ch.heading) for s, ch in hits]}
        if not hits:
            return None
        ctx = "\n\n".join(f"[조각 {i}] {ch.title} > {ch.heading}\n{ch.text}" for i, (_, ch) in enumerate(hits))
        try:
            raw = self.llm.complete(RAG_SYSTEM, f"[문서]\n{ctx}\n\n[질문] {question}")
        except Exception as exc:
            self.last["error"] = str(exc)
            return None
        out = parse_reply(raw)
        self.last["llm"] = out
        ans, quote = out.get("answer"), str(out.get("quote") or "")
        if not ans or not isinstance(ans, str) or ans.strip().lower() in ("null", "none"):
            return None
        if re.search(r"\?\s*$", ans.strip()):  # "등록금반환신청서가 있나요?": 되묻는 말은 답이 아님
            self.last["rejected"] = "답이 아니라 되묻는 말"
            return None
        if re.search(r"문서에\s*(는\s*)?(나와\s*있지|없|나오지|명시)", ans):  # "자세한 노선은 문서에 나와 있지 않습니다": 답이 아님
            self.last["rejected"] = "답이 아니라 '문서에 없다'는 말"
            return None
        i = int(out["chunk"]) if str(out.get("chunk", "")).strip().isdigit() and int(out["chunk"]) < len(hits) else None
        # 확인 1: quote 의 줄·문장이 모두 찾은 조각에 그대로 있다(어느 조각인지도 찾는다)
        cands = [hits[i][1]] if i is not None else []
        cands += [ch for _, ch in hits if ch not in cands]
        parts = [x for x in re.split(r"\n|\\n|(?<=[.다])\s+", quote) if len(squash(x)) >= 4]
        if sum(len(squash(x)) for x in parts) < 8 and not NUM_RE.search(quote):  # 숫자 없는 짧은 근거("학생")는 우연히 맞을 수 있다
            parts = []
        used = []
        for part in parts:
            x = next((c for c in cands if squash(part) in squash(c.text)), None)
            if x is None:
                used = []
                break
            if x not in used:
                used.append(x)
        if not used:
            self.last["rejected"] = "근거 문장이 문서에 없음"
            return None
        ch = used[0]
        # 확인 2: 답의 내용(글자 2-gram)이 근거 조각에 충분히 있다. 자리표시("answer")나 문서와 동떨어진 답을 거른다
        body = set(bigrams(" ".join(f"{c.title} {c.heading} {c.text}" for c in used)))
        mine = [t for t in bigrams(re.sub(r"(해요|이에요|예요|있어요|돼요|입니다|합니다|습니다|이며|하고|해야)", " ", ans)) ]
        cover = sum(t in body for t in mine) / max(1, len(mine))
        if not re.search(r"[가-힣]", ans) or cover < 0.35:
            self.last["rejected"] = f"답 내용이 문서와 맞지 않음(겹침 {cover:.2f})"
            return None
        # 확인 3: 답의 숫자는 모두 근거 조각에 있다
        allowed = {n for c in used for n in NUM_RE.findall(f"{c.heading} {c.text}")}
        bad = [n for n in NUM_RE.findall(ans) if n not in allowed]
        if bad:
            self.last["rejected"] = f"문서에 없는 숫자 {bad}"
            return None
        # 확인 4: 질문의 핵심 낱말이 근거 문서(본문·제목·대상 이름)에 있다. 관련만 있고 묻는 것이 아닌 답을 거른다
        #         ('성적 이의신청' 질문에 수강신청 문서의 'F 처리' 문장으로 답하는 일)
        names = " ".join(self.campus.name(x) + " " + " ".join(self.campus.entities[x]["aliases"])
                         for x in (self.search.docs[ch.doc].get("about") or []) if x in self.campus.entities)
        doc_text = " ".join(f"{c.heading} {c.text}" for c in self.search.chunks if c.doc == ch.doc)
        hay = f"{ch.title} {doc_text} {names}"  # 같은 문서 안이면 된다(조각마다 낱말을 되풀이하지 않으므로)
        keys = key_words(question)
        miss = [w[0] for w in keys if not any(word_in(f, hay) for f in w)]
        if miss and (len(keys) == 1 or len(miss) * 3 > len(keys)):  # 셋 중 하나까지는 표현 차이로 본다
            self.last["rejected"] = f"질문의 핵심 낱말이 근거에 없음 {miss}"
            return None
        # 확인 5: 답에 나온 학교 이름(전공·부서·건물·시설)은 근거로 보여 줄 문장이나 질문에 있어야 한다.
        #         같은 문서의 다른 줄에서 가져온 이름은 화면의 근거만 보고 확인할 수 없다
        seen = squash(quote + " " + question)
        extra = [n for n in self._school_names() if n in ans and squash(n) not in seen]
        extra += [n for n in ORG_RE.findall(ans) if squash(n) not in seen and n not in extra]  # 온톨로지에 없는 전공·학과 이름
        if extra:
            self.last["rejected"] = f"근거 문장에 없는 학교 이름 {extra[:3]}"
            return None
        trace.append(f"[검색] '{ch.title}{' > ' + ch.heading if ch.heading else ''}' 조각 (낱말 BM25 + 임베딩 순위 합산)")
        return DocAnswer(ans.strip(), ch.doc, ch.title, ch.url, quote, ch.heading,
                         sorted(scope_used) if scope_used else [], trace)
