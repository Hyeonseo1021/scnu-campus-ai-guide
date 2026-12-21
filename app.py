"""한 대의 PC에서 실행하는 첫 음성 대화 시제품."""

import asyncio
import contextlib
import importlib.util
import io
import json
import logging
import os
import time
import wave
from collections import deque
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import sys

import httpx
import numpy as np
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect


ROOT = Path(__file__).parent
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))
os.environ.setdefault("SUPERTONIC_CACHE_DIR", str(ROOT / "models" / "supertonic-3"))
SAMPLE_RATE = 16_000
FRAME_SAMPLES = 512
MAX_UTTERANCE_SAMPLES = SAMPLE_RATE * 20
SYSTEM_PROMPT = (
    "당신은 순천대학교의 한국어 음성 도우미입니다. 짧고 명확한 완전한 문장으로 답하세요. "
    "제공되지 않은 학교 일정, 규정, 시설 정보를 지어내지 말고 확인할 수 없다고 말하세요. "
    "사용자가 앞에서 안내한 위치·층·전화번호가 틀렸다고 해도 '맞아요'라고 동의하거나 새 정보를 지어내지 마세요."
)
# "아닌데 5층이야" 처럼 방금 안내한 학교 정보를 반박하는 말: LLM 이 맞장구치지 않게 정해진 문장으로 답한다
import re
# "너무 멀다", "고마워" 같은 짧은 반응: 작은 LLM 이 지어내지 않게 정해진 문장으로 답한다
REACTIONS = [
    (re.compile(r"멀|힘들|too far|far away", re.I),
     "조금 걸어야 하는 거리예요. 화면의 QR을 찍으면 휴대폰 지도로 길을 이어서 볼 수 있어요.",
     "It's a bit of a walk. Scan the QR code on the screen to keep the directions on your phone."),
    (re.compile(r"고마|감사|땡큐|thank", re.I),
     "천만에요! 더 궁금한 게 있으면 언제든 물어보세요.", "You're welcome! Ask me anything else anytime."),
    (re.compile(r"알겠|알았|오케이|좋아|그렇구나|^네$|^응$|\bok\b|okay|got it|great", re.I),
     "네! 더 궁금한 게 있으면 말씀해 주세요.", "Sure! Let me know if you have any other questions."),
]
CORRECTION_RE = re.compile(r"아닌데|아니야|아니에요|아니잖|틀렸|틀린|틀려|잘못|그게 아니|거짓|\b(?:no|wrong|incorrect|not right|that's not)\b", re.I)
SYSTEM_PROMPT_EN = (
    "You are the English voice assistant of Sunchon National University's campus kiosk. Answer in English "
    "with short, clear, complete sentences. Do not invent school schedules, rules or facility details; "
    "say you cannot confirm them."
)
TRANSLATE_TO_KO = (
    "Translate the user's English question into natural Korean for a Korean campus kiosk. "
    "Use the usual Korean names of campus places (library -> 도서관, cafeteria -> 학생식당, "
    "College of Pharmacy -> 약학대학, student union -> 학생회관). Reply with ONE Korean sentence only, "
    "written in Hangul. Never use Chinese characters or Japanese.\n"
    "Examples:\n"
    "Where is the library? -> 도서관 어디야?\n"
    "Where is the nearest cafe? -> 제일 가까운 카페 어디야?\n"
    "Is the reading room open now? -> 일반열람실 지금 열려?\n"
    "What's the phone number of Academic Affairs? -> 교무학사과 전화번호 알려줘\n"
    "How do I get to the gym? -> 체육관 가는 길 알려줘"
)
# 작은 LLM 이 번역을 망쳤을 때 쓰는 단어 바꾸기 (자주 묻는 말만)
GLOSSARY_EN_KO = [
    ("how do i get to", "가는 길"), ("directions to", "가는 길"), ("way to", "가는 길"),
    ("phone number", "전화번호"), ("contact", "연락처"), ("open now", "지금 열려"), ("opening hours", "운영시간"),
    ("hours", "운영시간"), ("nearest", "제일 가까운"), ("closest", "제일 가까운"), ("where is", "어디"),
    ("college of pharmacy", "약학대학"), ("student union", "학생회관"), ("student cafeteria", "학생식당"),
    ("cafeteria", "식당"), ("library", "도서관"), ("reading room", "일반열람실"), ("cafe", "카페"), ("café", "카페"),
    ("convenience store", "편의점"), ("bank", "은행"), ("copy room", "복사실"), ("health center", "보건진료실"),
    ("gym", "체력단련실"), ("computer engineering", "컴퓨터공학과"), ("academic affairs", "교무학사과"),
    ("main building", "대학본부"), ("dormitory", "학생생활관"), ("dorm", "학생생활관"), ("museum", "박물관"),
]


def glossary_ko(text: str) -> str:
    t = text.lower()
    for en, ko in GLOSSARY_EN_KO:
        t = t.replace(en, f" {ko} ")
    return " ".join(t.split())


def bad_korean(text: str) -> bool:
    """한글이 없거나 한자·가나가 섞였으면 번역 실패로 본다."""
    return not has_hangul(text) or any("\u3040" <= ch <= "\u30ff" or "\u4e00" <= ch <= "\u9fff" for ch in text)
TRANSLATE_TO_EN = (
    "Translate this Korean campus kiosk answer into natural spoken English. Keep every number, distance, "
    "time, floor and phone number exactly. Write place names in English (도서관 -> the library, "
    "학생회관 -> the Student Union, 약학대학 -> the College of Pharmacy); never output Korean letters. "
    "Reply with the English text only.\n"
    "Examples:\n"
    "도서관은 캠퍼스맵 C1번 건물이에요. 여기서 걸어서 약 1분 거리예요. -> "
    "The library is building C1 on the campus map. It's about a 1-minute walk from here.\n"
    "학생식당은 학생회관 1층에 있어요. 지금 계신 건물이에요. -> "
    "The student cafeteria is on the 1st floor of the Student Union, the building you are in now."
)
LANGS = ("ko", "en")
logger = logging.getLogger("uvicorn.error")

# ---- 학교 정보: 온톨로지 엔진 (ontology/campus, 데이터 ontology/campus.yaml) ----
# 사실 질문은 온톨로지가 근거 검증(G1~G3)까지 마친 답을 그대로 읽는다. 온톨로지가 모르는 질문만 LLM 으로 넘긴다.
# ONTOLOGY_MODE=direct(기본) | off,  KIOSK_BUILDING=키오스크가 놓인 건물 id (기본 e1_student_union)
# NLU_MODE=llm(기본: 질문 이해를 LM Studio 모델이 함, 온톨로지와 안 맞으면 규칙 파서로) | rule(규칙 파서만)
# RAG_MODE=on(기본: 온톨로지에 없는 긴 설명은 학사안내 문서에서 찾아 답함, 범위는 온톨로지가 정함) | off
sys.path.insert(0, str(ROOT / "ontology"))


@lru_cache(maxsize=1)
def ontology():
    from campus.answer import Assistant
    from campus.data import load_yaml, validate
    from campus.llm import LMStudioLLM
    from campus.nlu import LLMParser, RuleParser
    from campus.ontology import Campus
    from campus.rag import RAG

    data = load_yaml(os.getenv("CAMPUS_DATA", str(ROOT / "ontology" / "campus.yaml")))
    report = validate(data)
    if not report.ok:
        raise RuntimeError("학교 데이터 검증 실패: " + "; ".join(report.errors[:5]))
    campus = Campus(data)
    r = campus.reasoner  # 시작할 때 OWL 2 RL 추론(약 1초). 서로소 공리를 어기는 데이터면 띄우지 않는다
    if r.inconsistencies:
        raise RuntimeError("온톨로지 일관성 위반: " + "; ".join(r.inconsistencies[:5]))
    print(f"[ontology] OWL 2 RL 추론: 자료 {r.n_asserted} 트리플 → 추론 후 {r.n_closure} 트리플", flush=True)
    parser = RuleParser() if os.getenv("NLU_MODE", "llm") == "rule" else LLMParser(LMStudioLLM())
    print(f"[ontology] 질문 이해: {'규칙 파서' if isinstance(parser, RuleParser) else 'LLM 파서(' + parser.llm.name + ')'}", flush=True)
    rag = None
    if os.getenv("RAG_MODE", "on") != "off" and campus.data.get("documents"):
        rag = RAG(campus, LMStudioLLM())
        emb = "BM25+임베딩" if rag.search.vecs is not None else "BM25만(임베딩 서버 없음)"
        print(f"[ontology] 문서 검색(RAG): 문서 {len(rag.search.docs)}개, 조각 {len(rag.search.chunks)}개, {emb}", flush=True)
    return Assistant(campus, parser=parser, kiosk=os.getenv("KIOSK_BUILDING", "e1_student_union"), rag=rag)


def ontology_answer(question: str) -> dict | None:
    if os.getenv("ONTOLOGY_MODE", "direct") == "off":
        return None
    assistant = ontology()
    answer = assistant.answer(question).to_dict()
    answer["nlu"] = dict(getattr(assistant.parser, "last", {}) or {"by": "rule"})  # 누가 질문을 이해했나(LLM/규칙)
    campus = assistant.campus
    answer["names"] = {eid: campus.entities[eid]["name"] for eid in answer["entities"] if eid in campus.entities}
    answer["kinds"] = {eid: campus.entities[eid]["kind"] for eid in answer["entities"] if eid in campus.entities}
    return answer


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.getenv("PRELOAD_MODELS", "1") != "0":
        started = time.perf_counter()
        await asyncio.gather(asyncio.to_thread(stt_model), asyncio.to_thread(tts_model), asyncio.to_thread(ontology))
        for code in GREETINGS:  # 첫 손님이 기다리지 않게 인사 음성을 미리 만들어 둠
            with contextlib.suppress(Exception):
                await asyncio.to_thread(greeting_wav, code)
        logger.info("models_ready_ms %d", round((time.perf_counter() - started) * 1000))
    yield


app = FastAPI(title="학교용 AI 도우미 시제품", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "kiosk.html")


@app.get("/basic")
def basic():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/campus/map")
def campus_map():
    """키오스크 화면 지도용 건물 좌표(공개 정보)."""
    c = ontology().campus
    buildings = [c.map_point(eid) for eid, e in c.entities.items() if e["kind"] == "building"]
    return {"school": c.meta.get("school"), "kiosk": c.map_point(c.kiosk) if c.kiosk else None,
            "buildings": [b for b in buildings if b]}


GREETINGS = {
    "ko": "안녕하세요! 국립순천대학교 AI 안내원이에요. 무엇이 궁금하세요? 말하거나 아래 버튼을 눌러 보세요.",
    "en": "Hello! I'm the AI guide of Sunchon National University. What would you like to know? Speak, or tap a button below.",
}


@lru_cache(maxsize=4)
def greeting_wav(lang: str) -> bytes:
    return synthesize(GREETINGS[lang], lang)


@app.get("/tts/greeting")
async def tts_greeting(lang: str = "ko"):
    """시작 화면에서 들어올 때 읽는 환영 인사 (한 번 만든 뒤 재사용)."""
    from fastapi.responses import Response
    lang = lang if lang in GREETINGS else "ko"
    return Response(await asyncio.to_thread(greeting_wav, lang), media_type="audio/wav")


# ---- Semantic Web 창구: 온톨로지 내려받기와 SPARQL 질의(읽기 전용) ----
@app.get("/ontology.ttl")
def ontology_ttl(inferred: bool = False):
    """온톨로지(TBox+ABox)를 Turtle 로. inferred=true 면 OWL 2 RL 추론 후 그래프."""
    from fastapi.responses import Response
    r = ontology().campus.reasoner
    g = r.closure if inferred else r.asserted
    return Response(g.serialize(format="turtle"), media_type="text/turtle; charset=utf-8")


async def _sparql(query: str | None, inferred: bool):
    from fastapi.responses import JSONResponse, Response
    if not query:
        return FileResponse(ROOT / "web" / "sparql.html")
    r = ontology().campus.reasoner
    try:
        res = await asyncio.to_thread(r.sparql, query, inferred)
    except Exception as exc:  # 문법 오류, 쓰기 질의 등
        return JSONResponse({"error": str(exc)[:300]}, status_code=400)
    if res.type in ("CONSTRUCT", "DESCRIBE"):
        return Response(res.serialize(format="turtle"), media_type="text/turtle; charset=utf-8")
    return Response(res.serialize(format="json"), media_type="application/sparql-results+json")


@app.get("/sparql")
async def sparql_get(query: str | None = None, inferred: bool = True):
    """SPARQL 1.1 Protocol(GET). 기본은 추론 후 그래프에 묻는다. query 가 없으면 질의 화면."""
    return await _sparql(query, inferred)


@app.post("/sparql")
async def sparql_post(request: Request, inferred: bool = True):
    """SPARQL 1.1 Protocol(POST): application/sparql-query 본문 또는 form 의 query."""
    from urllib.parse import parse_qs
    body = (await request.body()).decode("utf-8")
    if "application/sparql-query" in request.headers.get("content-type", ""):
        query = body
    else:  # application/x-www-form-urlencoded (python-multipart 없이 표준 라이브러리로)
        query = (parse_qs(body).get("query") or [""])[0]
    return await _sparql(query, inferred)


@app.get("/calibrate")
def calibrate():
    return FileResponse(ROOT / "web" / "calibrate.html")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "components": {
            name: importlib.util.find_spec(module) is not None
            for name, module in {
                "vad": "silero_vad",
                "stt": "faster_whisper",
                "tts": "supertonic",
            }.items()
        },
    }


class VadRecorder:
    """32 ms PCM 프레임으로 발화 시작과 종료를 감지한다."""

    def __init__(self):
        import torch
        from silero_vad import VADIterator, load_silero_vad

        self.torch = torch
        self.iterator = VADIterator(
            load_silero_vad(onnx=True),
            sampling_rate=SAMPLE_RATE,
            min_silence_duration_ms=750,
            speech_pad_ms=200,
        )
        self.preroll = deque(maxlen=10)
        self.frames = []
        self.speaking = False
        self.pending_start = False
        self.near_frames = 0
        self.barge_frames = 0

    def set_interruption_mode(self, enabled: bool):
        threshold = float(os.getenv("BARGE_IN_VAD_THRESHOLD", "0.7")) if enabled else 0.5
        self.iterator.threshold = threshold
        self.iterator.neg_threshold = threshold - 0.15
        self.barge_frames = 0

    def reset(self):
        self.iterator.reset_states()
        self.preroll.clear()
        self.frames.clear()
        self.speaking = False
        self.pending_start = False
        self.near_frames = 0
        self.barge_frames = 0

    def feed(self, pcm: bytes):
        if len(pcm) != FRAME_SAMPLES * 2:
            return None, None
        frame = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        event = self.iterator(self.torch.from_numpy(frame)) or {}

        if not self.speaking:
            self.preroll.append(frame.copy())
            if "start" in event:
                self.speaking = True
                self.pending_start = True
                self.frames = list(self.preroll)
                self.preroll.clear()
            else:
                return None, None
        else:
            self.frames.append(frame.copy())
        length = len(self.frames) * FRAME_SAMPLES
        if self.pending_start:
            rms = float(np.sqrt(np.mean(frame * frame)))
            minimum = float(os.getenv("NEAR_SPEECH_MIN_RMS", "0.012"))
            self.near_frames = self.near_frames + 1 if rms >= minimum else 0
            required = max(1, int(os.getenv("NEAR_SPEECH_CONFIRM_FRAMES", "4")))
            if "end" in event or length >= MAX_UTTERANCE_SAMPLES:
                self.reset()
                return None, None
            if self.near_frames >= required:
                self.pending_start = False
                return "start", None
            return None, None

        if "end" in event or length >= MAX_UTTERANCE_SAMPLES:
            audio = np.concatenate(self.frames)
            self.reset()
            if len(audio) >= SAMPLE_RATE // 4:
                return "end", audio
        return None, None

    def feed_interruption(self, pcm: bytes):
        """높은 확신도의 음성이 잠시 이어질 때만 끼어들기로 확정한다."""
        event, _ = self.feed(pcm)
        if event == "end" or not self.speaking or self.pending_start or len(pcm) != FRAME_SAMPLES * 2:
            self.barge_frames = 0
            return None, None

        frame = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(frame * frame)))
        if rms < float(os.getenv("BARGE_IN_MIN_RMS", "0.012")):
            self.barge_frames = 0
            return None, None
        if self.barge_frames == 0:
            self.frames = self.frames[-3:]
        self.barge_frames += 1
        required = max(1, int(os.getenv("BARGE_IN_CONFIRM_FRAMES", "6")))
        return ("start", None) if self.barge_frames >= required else (None, None)


@lru_cache(maxsize=1)
def stt_model():
    from faster_whisper import WhisperModel

    return WhisperModel(
        os.getenv("STT_MODEL_SIZE", "small"),
        device=os.getenv("STT_DEVICE", "cpu"),
        compute_type=os.getenv("STT_COMPUTE_TYPE", "int8"),
    )


def transcribe(audio: np.ndarray, lang: str = "ko") -> str:
    segments, _ = stt_model().transcribe(
        audio, language=lang, condition_on_previous_text=False, vad_filter=False
    )
    return " ".join(segment.text.strip() for segment in segments).strip()


@lru_cache(maxsize=1)
def tts_model():
    from supertonic import TTS

    return TTS()


def synthesize(text: str, lang: str = "ko") -> bytes:
    model = tts_model()
    voice = model.get_voice_style(os.getenv("TTS_VOICE", "M1"))
    samples, _ = model.synthesize(
        text,
        voice_style=voice,
        lang=lang,
        total_steps=int(os.getenv("TTS_STEPS", "8")),
    )
    pcm = (np.clip(samples.squeeze(), -1.0, 1.0) * 32767).astype("<i2")
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(model.sample_rate)
        wav.writeframes(pcm.tobytes())
    return output.getvalue()


class SentenceBuffer:
    """스트리밍 텍스트에서 TTS에 보낼 완성된 문장을 꺼낸다."""

    def __init__(self):
        self.pending = ""

    def push(self, delta: str) -> list[str]:
        self.pending += delta
        ready = []
        start = 0
        for index, char in enumerate(self.pending):
            if char not in ".!?。！？":
                continue
            if char == "." and index > 0 and self.pending[index - 1].isdigit():
                if index + 1 == len(self.pending):
                    break
                if self.pending[index + 1].isdigit():
                    continue
            sentence = self.pending[start:index + 1].strip()
            if any(char.isalnum() for char in sentence):
                ready.append(sentence)
            start = index + 1
        self.pending = self.pending[start:]
        return ready

    def finish(self) -> str:
        remainder = self.pending.strip()
        self.pending = ""
        return remainder if any(char.isalnum() for char in remainder) else ""


async def get_model_id(client: httpx.AsyncClient, base_url: str) -> str:
    configured = os.getenv("LM_STUDIO_MODEL_ID")
    if configured:
        return configured
    response = await client.get(f"{base_url}/models")
    response.raise_for_status()
    models = response.json().get("data", [])
    if not models:
        raise RuntimeError("LM Studio에 로드된 모델이 없습니다.")
    return models[0]["id"]


def has_hangul(text: str) -> bool:
    return any("\uac00" <= ch <= "\ud7a3" for ch in text)


async def translate(text: str, instruction: str) -> str:
    """LM Studio 로 한 문장 번역 (영어 모드에서 온톨로지 앞뒤에 씀)."""
    base_url = os.getenv("LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1").rstrip("/")
    # 추론(reasoning) 모델은 번역 전에 속으로 생각하느라 출력 한도를 다 써서 빈 답을 낸다.
    # 1차: 추론을 끄고(reasoning_effort=none) 빠르게, 2차: 서버가 그 옵션을 거절했거나 또 비었으면 넉넉한 한도로.
    attempts = (({"reasoning_effort": "none"}, 600), ({}, 2000))
    async with httpx.AsyncClient(timeout=httpx.Timeout(connect=5, read=90, write=30, pool=5)) as client:
        model_id = await get_model_id(client, base_url)
        for i, (extra, budget) in enumerate(attempts):
            response = await client.post(f"{base_url}/chat/completions", json={
                "model": model_id, "temperature": 0, "max_tokens": budget, "stream": False, **extra,
                "messages": [{"role": "system", "content": instruction}, {"role": "user", "content": text}],
            })
            if response.is_error and i < len(attempts) - 1:
                continue
            response.raise_for_status()
            choice = response.json()["choices"][0]
            out = (choice["message"].get("content") or "").strip().strip('"“”').strip()
            if out:
                return out
            logger.warning("translate_empty finish_reason=%s max_tokens=%d", choice.get("finish_reason"), budget)
    return ""


# 이어 묻기 판단: "거기 전화번호는?"처럼 앞을 가리키거나, "가는 길은?"처럼 묻는 말만 있을 때만 앞 장소를 이어 붙인다.
# "수영장 어디야?"처럼 다른 대상(온톨로지에 없는 이름)을 말하면 이어 묻기가 아니다.
REFER_RE = re.compile(r"거기|그곳|그\s*곳|거긴|그\s*(건물|사무실|부서|학과|시설|데)|\b(there|that place|that office|it)\b", re.I)
ASK_ONLY_RE = re.compile(
    r"전화|전화번호|번호|연락처|문의처|몇|시|시까지|시부터|시에|몇시|몇시까지|시간|운영|운영시간|영업|영업시간|"
    r"열어|열었어|열려|열려있어|열어요|닫아|닫아요|닫혀|오픈|마감|가는|길|길은|방법|어떻게|가|가요|가려면|가야|돼|돼요|"
    r"길안내|경로|찾아|찾아가|위치|층|몇층|어디|어디야|어디에|어디예요|어디로|있어|있어요|있나요|"
    r"그럼|그러면|그리고|또|지금|오늘|혹시|좀|알려|알려줘|알려주세요|주세요|줘|해|해요|하나요|뭐야|뭐예요|뭐|"
    r"되나요|돼요|인가요|이야|예요|이에요|에요")


def is_follow_up(transcript: str, ko_question: str) -> bool:
    from campus.textutil import other_words
    if REFER_RE.search(transcript) or REFER_RE.search(ko_question):
        return True
    return not other_words(re.findall(r"[가-힣]+", ko_question), ASK_ONLY_RE)


def en_glossary(entity_ids) -> str:
    """번역할 답에 나온 장소의 공식 영어 이름(campus.yaml 의 nameEn)을 번역 지시에 덧붙인다."""
    c = ontology().campus
    pairs = []
    for eid in entity_ids or []:
        for x in (eid, c.building_of(eid) if eid in c.entities else None):
            e = c.entities.get(x) if x else None
            if e and e.get("nameEn") and f"{e['name']} -> {e['nameEn']}" not in pairs:
                pairs.append(f"{e['name']} -> {e['nameEn']}")
    return ("\nUse exactly these English names: " + "; ".join(pairs) + ".") if pairs else ""


async def stream_answer(history: list[dict], send, on_delta=None, system: str = SYSTEM_PROMPT) -> str:
    base_url = os.getenv("LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1").rstrip("/")
    timeout = httpx.Timeout(connect=5, read=120, write=30, pool=5)
    max_tokens = max(64, int(os.getenv("LLM_MAX_TOKENS", "512")))
    async with httpx.AsyncClient(timeout=timeout) as client:
        model_id = await get_model_id(client, base_url)
        for budget in (max_tokens, max_tokens * 2):
            chunks = []
            finish_reason = None
            reasoning_chunks = 0
            async with client.stream(
                "POST",
                f"{base_url}/chat/completions",
                json={
                    "model": model_id,
                    "messages": [{"role": "system", "content": system}, *history],
                    "stream": True,
                    "temperature": 0.2,
                    "max_tokens": budget,
                },
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    payload = line[6:]
                    if payload == "[DONE]":
                        break
                    choices = json.loads(payload).get("choices", [])
                    if not choices:
                        continue
                    choice = choices[0]
                    finish_reason = choice.get("finish_reason") or finish_reason
                    delta = choice.get("delta") or {}
                    reasoning_chunks += bool(delta.get("reasoning_content") or delta.get("reasoning"))
                    text = delta.get("content") or ""
                    if text:
                        chunks.append(text)
                        await send({"type": "answer.delta", "text": text})
                        if on_delta is not None:
                            await on_delta(text)
            answer = "".join(chunks).strip()
            if answer:
                return answer
            logger.warning(
                "llm_empty_response model=%s finish_reason=%s reasoning_chunks=%d max_tokens=%d",
                model_id, finish_reason, reasoning_chunks, budget,
            )
            if finish_reason != "length":
                break
    return ""


@app.websocket("/ws")
async def conversation(ws: WebSocket):
    await ws.accept()
    lang = ws.query_params.get("lang", "ko")
    lang = lang if lang in LANGS else "ko"
    lock = asyncio.Lock()
    history = []
    recorder = None
    state = "loading"
    task = None
    turn_id = 0
    current_metrics = None
    turn_started = 0.0
    audio_complete = False
    pending_user = None
    pending_history = None
    last_known = None  # 바로 전 턴에 온톨로지가 답한 내용 (반박 질문 처리용)

    async def send(message: dict):
        async with lock:
            await ws.send_json(message)

    async def send_turn(active_turn: int, message: dict):
        async with lock:
            if active_turn != turn_id:
                return False
            await ws.send_json({"turn_id": active_turn, **message})
            return True

    async def send_audio(turn: int, sequence: int, wav: bytes):
        async with lock:
            if turn != turn_id:
                return False
            await ws.send_json(
                {"type": "audio.chunk", "turn_id": turn, "sequence": sequence, "mime": "audio/wav"}
            )
            await ws.send_bytes(wav)
            return True

    async def change_state(value: str, active_turn: int | None = None):
        nonlocal state
        async with lock:
            if active_turn is not None and active_turn != turn_id:
                return False
            state = value
            await ws.send_json({"type": "state.changed", "state": value, "turn_id": turn_id})
            return True

    def elapsed_ms():
        return round((time.perf_counter() - turn_started) * 1000)

    def log_metrics(outcome: str):
        if current_metrics is not None:
            current_metrics["outcome"] = outcome
            logger.info("turn_metrics %s", json.dumps(current_metrics, ensure_ascii=False))

    async def process_turn(audio: np.ndarray | None, active_turn: int, metrics: dict, typed: str | None = None):
        nonlocal audio_complete, pending_user, pending_history, last_known
        sentences = SentenceBuffer()
        audio_queue = asyncio.Queue()

        async def audio_worker():
            sequence = 0
            while True:
                sentence = await audio_queue.get()
                if sentence is None:
                    return sequence
                synthesis_started = time.perf_counter()
                wav = await asyncio.to_thread(synthesize, sentence, *(("en",) if lang == "en" else ()))
                metrics.setdefault("tts_chunk_ms", []).append(
                    round((time.perf_counter() - synthesis_started) * 1000)
                )
                if sequence == 0:
                    metrics["first_audio_ready_ms"] = elapsed_ms()
                    recorder.set_interruption_mode(True)
                    await change_state("assistant_speaking", active_turn)
                await send_audio(active_turn, sequence, wav)
                sequence += 1

        worker = asyncio.create_task(audio_worker())
        try:
            transcript = typed if typed is not None else await asyncio.to_thread(transcribe, audio, *(("en",) if lang == "en" else ()))
            metrics["stt_done_ms"] = elapsed_ms()
            if not transcript:
                raise ValueError("I couldn't hear that. Please say it again." if lang == "en"
                                 else "말을 인식하지 못했습니다. 다시 말씀해 주세요.")
            await send_turn(active_turn, {"type": "transcript.final", "text": transcript})
            pending_user = {"role": "user", "content": transcript}
            next_history = [*history, pending_user]

            async def send_answer(message: dict):
                await send_turn(active_turn, message)

            async def on_delta(text: str):
                metrics.setdefault("llm_first_token_ms", elapsed_ms())
                for sentence in sentences.push(text):
                    metrics.setdefault("llm_first_sentence_ms", elapsed_ms())
                    await audio_queue.put(sentence)

            # 영어 모드: 질문을 한국어로 옮겨 온톨로지에 묻고, 답을 영어로 옮겨 말한다
            ko_question = transcript
            known = None
            if lang == "en" and not has_hangul(transcript):
                # 1) 단어 바꾸기로 먼저 온톨로지에 물어보고, 알아들으면 그대로 씀 (작은 LLM 번역보다 안전)
                guess = glossary_ko(transcript)
                if has_hangul(guess):
                    first = await asyncio.to_thread(ontology_answer, guess)
                    if first is not None and first["status"] not in ("unknown", "clarify"):
                        ko_question, known = guess, first
            if lang == "en" and not has_hangul(transcript) and known is None:
                try:
                    ko_question = await translate(transcript, TRANSLATE_TO_KO) or transcript
                except (httpx.HTTPError, RuntimeError, KeyError) as exc:
                    logger.warning("translate_failed %s", type(exc).__name__)
                if bad_korean(ko_question):
                    ko_question = glossary_ko(transcript)
                metrics["translate_in_ms"] = elapsed_ms()
            if known is None:
                known = await asyncio.to_thread(ontology_answer, ko_question)
            # 이어 묻기: "거기 전화번호는?", "가는 길은?" 처럼 장소 없이 물으면 바로 전에 안내한 곳으로 다시 물어본다
            if (known is not None and known["status"] == "unknown" and last_known is not None
                    and last_known.get("entities") and not CORRECTION_RE.search(transcript)
                    and is_follow_up(transcript, ko_question)):
                prev = ontology().campus.entities.get(last_known["entities"][-1] if last_known.get("intent") == "ROUTE"
                                                      else last_known["entities"][0], {}).get("name")
                if prev:
                    again = await asyncio.to_thread(ontology_answer, f"{prev} {ko_question}")
                    # 장소만 붙이면 아무 말이나 '위치' 질문이 되므로, 위치 질문은 위치를 묻는 말이 있을 때만 인정
                    asks_where = re.search(r"어디|몇\s*층|위치|where|floor", f"{transcript} {ko_question}", re.I)
                    if (again is not None and again["status"] not in ("unknown", "clarify")
                            and (again["intent"] != "LOCATION" or asks_where)):
                        known, ko_question = again, f"{prev} {ko_question}"
                        metrics["follow_up"] = True
            metrics["ontology_done_ms"] = elapsed_ms()
            if known is not None:
                await send_turn(active_turn, {"type": "ontology.result", **known, "asked_ko": ko_question})
            answer = ""
            reaction = next((r for r in REACTIONS if r[0].search(transcript)), None)
            if (known is not None and known["status"] == "unknown" and reaction
                    and len(transcript.strip()) <= 25 and not CORRECTION_RE.search(transcript)):
                answer = reaction[2] if lang == "en" else reaction[1]
                if reaction is REACTIONS[0] and not (last_known or {}).get("extra", {}).get("route"):
                    answer = ("If you need somewhere closer, ask like 'the nearest cafe'." if lang == "en"
                              else "더 가까운 곳이 필요하면 '제일 가까운 카페'처럼 물어보세요.")
                metrics["answer_source"] = "reaction"
                await send_answer({"type": "answer.delta", "text": answer})
                await on_delta(answer)
            elif (known is not None and known["status"] == "unknown" and last_known is not None
                    and CORRECTION_RE.search(transcript)):
                c = ontology().campus
                eid = next((e for e in last_known["entities"] if c.entities.get(e, {}).get("phone")), None)
                name = c.entities[eid]["name"] if eid else ""
                phone = c.entities[eid]["phone"] if eid else ""
                if lang == "en":
                    answer = ("My campus data says what I told you, but it may be out of date. "
                              + (f"Please check by phone at {phone}." if phone else "Please check with the office."))
                else:
                    answer = ("제가 가진 학교 자료에는 그렇게 나와 있어요. 자료가 바뀌었을 수도 있으니 "
                              + (f"{name} 전화 {phone}번으로 확인해 주세요." if phone else "해당 부서에 확인해 주세요."))
                metrics["answer_source"] = "correction_guard"
                await send_answer({"type": "answer.delta", "text": answer})
                await on_delta(answer)
            if answer:
                pass
            elif known is not None and known["status"] == "unknown" and lang == "en":
                known = {**known, "text": "Sorry, I don't have that information. Please ask the office."}
            if known is not None and known["status"] != "unknown" and lang == "en":
                try:
                    answer = await translate(known["text"], TRANSLATE_TO_EN + en_glossary(known.get("entities")))
                except (httpx.HTTPError, RuntimeError, KeyError) as exc:
                    logger.warning("translate_failed %s", type(exc).__name__)
                if answer and has_hangul(answer):
                    answer = ""  # 영어 음성이 한글을 못 읽으므로 번역이 덜 됐으면 버림
                metrics["translate_out_ms"] = elapsed_ms()
                if answer:
                    metrics["answer_source"] = "ontology_en"
                    await send_answer({"type": "answer.delta", "text": answer})
                    await on_delta(answer)
                else:
                    known = {**known, "status": "unknown", "text": "Sorry, I can't answer that right now."}
            if answer:
                pass
            elif known is not None and known["status"] != "unknown":
                answer = known["text"]  # 근거 검증을 통과한 온톨로지 답변을 그대로 말한다
                metrics["answer_source"] = "ontology"
                await send_answer({"type": "answer.delta", "text": answer})
                await on_delta(answer)
            else:
                metrics["answer_source"] = "llm"
                try:
                    answer = await stream_answer(next_history, send_answer, on_delta,
                                                 *((SYSTEM_PROMPT_EN,) if lang == "en" else ()))
                except (httpx.HTTPError, RuntimeError) as exc:
                    if known is None:
                        raise
                    logger.warning("llm_unavailable %s", type(exc).__name__)
                    answer = ""
                if not answer and known is not None:
                    answer = known["text"]  # LLM 이 없거나 실패하면 온톨로지의 '모름' 안내를 말한다
                    metrics["answer_source"] = "ontology_fallback"
                    await send_answer({"type": "answer.delta", "text": answer})
                    await on_delta(answer)
            if known is not None and known["status"] in ("ok", "missing"):
                last_known = known
            metrics["llm_done_ms"] = elapsed_ms()
            if not answer:
                raise RuntimeError("LLM에서 답변을 받지 못했습니다.")
            await send_turn(active_turn, {"type": "answer.final", "text": answer})
            pending_history = [*next_history, {"role": "assistant", "content": answer}][-12:]
            remainder = sentences.finish()
            if remainder:
                await audio_queue.put(remainder)
            await audio_queue.put(None)
            metrics["audio_chunks"] = await worker
            if not metrics["audio_chunks"]:
                raise RuntimeError("합성할 답변이 없습니다.")
            metrics["all_audio_sent_ms"] = elapsed_ms()
            if active_turn != turn_id:
                return
            audio_complete = True
            await send_turn(active_turn, {"type": "audio.complete"})
        except asyncio.CancelledError:
            worker.cancel()
            raise
        except Exception as exc:
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await worker
            if active_turn != turn_id:
                return
            await send_turn(active_turn, {"type": "audio.cancel"})
            await send_turn(active_turn, {"type": "error", "message": f"처리할 수 없습니다: {exc}"})
            recorder.set_interruption_mode(False)
            recorder.reset()
            await change_state("listening", active_turn)
            log_metrics(type(exc).__name__)

    try:
        recorder = await asyncio.to_thread(VadRecorder)
        await change_state("listening")
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None and state in (
                "listening", "user_speaking", "assistant_speaking"
            ):
                if state == "assistant_speaking":
                    event, audio = recorder.feed_interruption(message["bytes"])
                else:
                    event, audio = recorder.feed(message["bytes"])
                if event == "start":
                    if state == "assistant_speaking":
                        interrupted_turn = turn_id
                        if task and not task.done():
                            task.cancel()
                        current_metrics["interrupted_ms"] = elapsed_ms()
                        log_metrics("interrupted")
                        if pending_user is not None:
                            history = [*history, pending_user][-12:]
                    turn_id += 1
                    audio_complete = False
                    pending_user = None
                    pending_history = None
                    recorder.set_interruption_mode(False)
                    if state == "assistant_speaking":
                        await send({"type": "turn.interrupted", "turn_id": interrupted_turn})
                    await change_state("user_speaking")
                elif event == "end" and audio is not None and state == "user_speaking":
                    turn_started = time.perf_counter()
                    current_metrics = {"turn_id": turn_id}
                    audio_complete = False
                    await change_state("thinking")
                    task = asyncio.create_task(process_turn(audio, turn_id, current_metrics))
            elif message.get("text"):
                control = json.loads(message["text"])
                if control.get("type") == "session.end":
                    break
                if control.get("type") == "text.question":
                    # 화면 버튼·글자 입력으로 온 질문: 말한 질문과 같은 턴 흐름을 탄다(STT 만 건너뜀)
                    typed = str(control.get("text") or "").strip()[:200]
                    if not typed or state == "loading":
                        continue
                    if task and not task.done():
                        interrupted_turn = turn_id
                        task.cancel()
                        if current_metrics is not None:
                            current_metrics["interrupted_ms"] = elapsed_ms()
                            log_metrics("interrupted")
                        if pending_user is not None:
                            history = [*history, pending_user][-12:]
                        await send({"type": "turn.interrupted", "turn_id": interrupted_turn})
                    elif state == "assistant_speaking":
                        await send({"type": "turn.interrupted", "turn_id": turn_id})
                    turn_id += 1
                    audio_complete = False
                    pending_user = None
                    pending_history = None
                    recorder.set_interruption_mode(False)
                    recorder.reset()
                    turn_started = time.perf_counter()
                    current_metrics = {"turn_id": turn_id, "typed": True}
                    await change_state("thinking")
                    task = asyncio.create_task(process_turn(None, turn_id, current_metrics, typed))
                    continue
                if control.get("turn_id") != turn_id:
                    continue
                if control.get("type") == "playback.started" and state == "assistant_speaking":
                    current_metrics.setdefault("playback_started_ms", elapsed_ms())
                elif control.get("type") == "playback.done" and state == "assistant_speaking" and audio_complete:
                    current_metrics["playback_done_ms"] = elapsed_ms()
                    log_metrics("completed")
                    if pending_history is not None:
                        history = pending_history
                    pending_user = None
                    pending_history = None
                    audio_complete = False
                    recorder.set_interruption_mode(False)
                    recorder.reset()
                    await change_state("listening")
                elif control.get("type") == "playback.failed" and state == "assistant_speaking":
                    if task and not task.done():
                        task.cancel()
                    log_metrics("playback_failed")
                    if pending_user is not None:
                        history = [*history, pending_user][-12:]
                    pending_user = None
                    pending_history = None
                    audio_complete = False
                    recorder.set_interruption_mode(False)
                    recorder.reset()
                    await change_state("listening")
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        await send({"type": "error", "message": f"연결 오류: {exc}"})
    finally:
        if task and not task.done():
            task.cancel()
