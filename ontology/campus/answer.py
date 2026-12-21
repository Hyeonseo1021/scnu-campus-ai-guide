"""답변 생성: 질문 -> 의도·개체 -> 온톨로지 조회·추론 -> 템플릿 답변 -> 근거 검증.

사실(위치, 시간, 번호, 절차)은 전부 온톨로지에서 오고, LLM 은 (있다면) 말투만 다듬는다.
다듬은 문장이 근거 없는 사실을 담으면 버리고 템플릿 답변을 쓴다.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass, field

from .data import DAY_KO, DAYS
from .linking import Linker
import re

from .nlu import CATEGORY, HOURS_RE, NOW_RE, OPEN_RE, RuleParser
from .owl import FACILITY_TYPES
from .policy import Policy
from .textutil import josa, normalize
from .verify import PHONE_RE, check_text, grounding_for

INTENT_ACTION = {
    "LOCATION": "answer_location", "HOURS": "answer_hours", "OPEN_NOW": "answer_open_now",
    "CONTACT": "answer_contact", "ROUTE": "answer_route", "PROCEDURE": "answer_procedure",
    "PROCEDURE_WHERE": "answer_procedure", "CALENDAR": "answer_calendar",
    "PERSONAL": "lookup_personal_data", "NEAREST": "find_nearest",
    "DESCRIBE": "answer_describe", "DOCUMENT": "answer_from_document", "CONTENTS": "answer_contents", "PARTS": "answer_parts", "WEEKEND_OPEN": "answer_weekend_open",
}
LIST_MAX = 8  # 말로 읽기 좋게 목록은 이만큼만 이름을 말하고 나머지는 개수로
SERVICE_ASK_RE = re.compile(r"전화|연락|번호|문의|물어|담당|어디로|어디에\s*(?:말|얘기|신청)")
HERE_RE = re.compile(r"여기(?!서)|이\s*건물|지금\s*(?:있는|계신)\s*(?:곳|건물)")
FLOOR_ASK_RE = re.compile(r"(지하\s*)?(\d{1,2})\s*층\s*(?:에|엔|에는)?\s*(?:는|은)?\s*(?:뭐|무엇|무슨|어떤|뭣)")
CONTENT_ASK_RE = re.compile(r"뭐\s*(?:가\s*)?있|무엇이\s*있|뭐뭐|어떤\s*게\s*있")
UNIT_ASK_RE = re.compile(r"(?:무슨|어떤|뭔|어느)\s*(?:학과|전공|학부)|(?:학과|전공|학부)\s*(?:들)?\s*(?:은|는|이|가)?\s*(?:뭐|무엇|어디|몇|있)")
BUILDING_DESC_RE = re.compile(r"뭐\s*하는|무슨\s*건물|어떤\s*건물|건물\s*이름|이름\s*(?:이|은)?\s*(?:뭐|무엇)|(?:뭐|무엇)\s*(?:야|예요|이에요|인가요|에요)|뭔가요|뭐지")
PROF_RE = re.compile(r"교수(?:님)?(?:의)?\s*(?:연구실|방|사무실|전화|연락처|번호|이메일|메일|면담)|연구실\s*(?:몇\s*호|어디|위치|번호)")
REFUSE_PERSONAL = "개인정보가 필요한 질문은 이 화면에서 답할 수 없어요. 본인 확인이 되는 곳에서 직접 확인해 주세요."
GREETING_RE = re.compile(r"^\s*(안녕|안녕하세요|안녕하십니까|하이|반가워|고마워|고맙습니다|감사합니다|감사해요|땡큐|ㄱㅅ)[\s!.~?]*$")
UNKNOWN = "죄송해요, 그 내용은 제가 가진 정보에 없어요. 해당 부서에 직접 문의해 주세요."
# 이스터에그: 사실이 필요 없는 말에만 반응한다(학교 정보는 지어내지 않음). (질문, 정해 둔 답, 화면 효과[, "fixed"])
# 보통은 LLM이 재치 있게 답하고 정해 둔 답은 예비용. "fixed" 는 내용이 정확해야 해서 정해 둔 답만 쓴다
END = r"[\s!.~?ㅋㅎㅠㅜ]*$"
EGGS = [
    (re.compile(r"^\s*(너|넌|당신)\s*(는|은)?\s*(누구|뭐)(야|니|예요|에요|세요|임)?" + END + r"|^\s*(네|너의?)\s*이름(이|은)?\s*(뭐|무엇)|자기\s*소개"),
     "저는 순천대 캠퍼스 AI 안내원이에요. 학교 홈페이지에서 확인한 정보만 기억하고, 모르는 건 모른다고 말해요.", None),
    (re.compile(r"누가\s*(너|널|당신)?\s*(를|을)?\s*만들|만든\s*사람|개발자"),
     "온톨로지와 시맨틱 웹 수업 과제로 태어났어요. 머릿속은 건물, 부서, 시설이 서로 이어진 지식 지도로 되어 있어요.", "spark", "fixed"),
    (re.compile(r"^\s*(사랑해|좋아해|사랑합니다|좋아합니다|결혼\s*하자)(요)?" + END),
     "저도요! 그래도 제 마음은 늘 캠퍼스 지도 위에 있어요. 길을 잃으면 언제든 불러 주세요.", "hearts"),
    (re.compile(r"(너|넌)?\s*몇\s*살|나이(가|는)?\s*(어떻게|몇|뭐)"),
     "나이는 비밀이에요. 대신 학사일정은 정확하게 기억하고 있어요.", None),
    (re.compile(r"^\s*(너|넌)?\s*(사람|인간|로봇|AI|ai|인공지능)(이야|이니|이에요|이세요|야|니|임)" + END),
     "사람은 아니에요. 그래도 캠퍼스 길은 누구보다 잘 알려 드릴 수 있어요.", None),
    (re.compile(r"노래\s*(불러|해\s*줘|좀)|춤\s*(춰|춰줘)"),
     "노래와 춤은 아직 연습 중이에요. 대신 길 안내는 자신 있어요.", "notes"),
    (re.compile(r"^\s*(심심해|심심하다|놀아\s*줘)" + END),
     "그럼 '학생회관에 뭐 있어?'라고 물어보세요. 생각보다 많은 곳이 숨어 있어요.", None),
    (re.compile(r"순천대\s*(최고|짱|화이팅|파이팅|사랑해)|(화이팅|파이팅)" + END),
     "순천대 파이팅! 오늘도 좋은 하루 보내세요.", "confetti"),
    (re.compile(r"^\s*온톨로지(가|는|란)?\s*(뭐|무엇|뭔데)"),
     "개념과 관계를 컴퓨터가 이해하도록 정리한 지식 지도예요. 저는 '편의점은 생활관 부속동에 있다'와 "
     "'부속동은 생활관 건물이다'를 이어서 '생활관 안에 편의점이 있다'를 스스로 알아내요.", "spark", "fixed"),
]
# 이스터에그는 LLM이 재치 있게 답한다. 사실(숫자·장소·이름)은 못 넣게 하고, 어기면 위의 정해 둔 답을 쓴다
EGG_SYSTEM = (
    "너는 국립순천대학교 캠퍼스 안내 키오스크의 AI 안내원이야. 성격은 밝고 장난기 많고 말재주가 좋아. "
    "방문객이 장난스러운 말을 걸었으니 센스 있는 농담이나 말장난으로 받아쳐. 한국어 존댓말 1~2문장, 70자 안. "
    "규칙: 숫자, 날짜, 시간, 전화번호, 건물·장소·부서 이름, 사람 이름, 학교에 대한 사실은 절대 말하지 마. "
    "아는 범위를 부풀리지 마. 이모지는 쓰지 마. '궁금하신가요?' 같은 뻔한 질문으로 끝내지 말고, 안내원다운 재치로 마무리해. "
    "말투 예시) 사랑해 → '고백은 감사하지만 저는 캠퍼스 지도랑 이미 깊은 사이예요.' "
    "몇 살이야 → '나이는 비밀이에요. 대신 길 찾는 실력은 베테랑급이에요.' 답 문장만 출력해."
)
MOOD_SYSTEM = (
    "너는 국립순천대학교 캠퍼스 안내 키오스크의 AI 안내원이야. 방문객이 기분을 말했어. "
    "공감하면서 살짝 웃긴 한마디를 한국어 존댓말 한 문장, 30자 안으로 해. 바로 뒤에 가까운 곳 안내가 이어지니 "
    "장소 이름, 숫자, 사실은 말하지 말고, 묻는 문장으로 끝내지 마. 이모지는 쓰지 마. "
    "예시) 배고파 → '배꼽시계가 울렸군요, 바로 모실게요.' 그 한 문장만 출력해."
)
OVERCLAIM_RE = re.compile(r"모든\s*(곳|길|장소|정보|것)|다\s*알|전부\s*알|꿰고")  # "모든 길을 안다": 지어낸 자랑
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF]")


# 기분 말에는 장난스러운 한마디를 붙이고, 실제 안내는 온톨로지로 한다: (말, 바꿔 물을 질문, 앞말)
MOOD = [
    (re.compile(r"^\s*(아\s*)?(배고파|배고프다|배고픔|출출해)" + END), "가장 가까운 먹을 곳", "배고프시군요! "),
    (re.compile(r"^\s*(아\s*)?(졸려|졸리다|피곤해|피곤하다)" + END), "가장 가까운 카페", "커피 한 잔 어때요? "),
]
POLISH_SYSTEM = ("Rewrite the Korean campus guide message in a friendly, concise spoken style for text-to-speech. "
                 "Keep every fact exactly. Do not add times, numbers, phone numbers, places or office names "
                 "that are not in the message. Reply with the rewritten message only.")


@dataclass
class Answer:
    text: str
    status: str  # ok | clarify | refused | unknown | missing
    intent: str
    entities: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    sample: bool = False
    violations: list[str] = field(default_factory=list)
    polished: bool = False
    extra: dict = field(default_factory=dict)  # 화면용: 지도 출발·도착 좌표, 길찾기 링크 등

    def to_dict(self) -> dict:
        return asdict(self)


def fmt_days(days: list[str]) -> str:
    s = set(days)
    if s == set(DAYS):
        return "매일"
    if s == set(DAYS[:5]):
        return "평일"
    if s == set(DAYS[5:]):
        return "주말"
    idx = sorted(DAYS.index(d) for d in s)
    runs, run = [], [idx[0]]
    for i in idx[1:]:
        if i == run[-1] + 1:
            run.append(i)
        else:
            runs.append(run)
            run = [i]
    runs.append(run)
    names = [f"{DAY_KO[DAYS[r[0]]]}~{DAY_KO[DAYS[r[-1]]]}" if len(r) >= 3
             else "·".join(DAY_KO[DAYS[i]] for i in r) for r in runs]
    return "·".join(names)


def fmt_rules(rules: list[dict]) -> str:
    groups: dict[tuple, list[str]] = {}
    for h in rules:
        key = tuple(sorted(DAYS.index(d) for d in h["days"]))
        groups.setdefault(key, []).append(f"{h['open']}~{h['close']}")
    return ", ".join(f"{fmt_days([DAYS[i] for i in key])} {', '.join(times)}" for key, times in groups.items())


def fmt_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{int(y)}년 {int(m)}월 {int(d)}일"


class Assistant:
    def __init__(self, campus, parser=None, policy: Policy | None = None, llm=None, kiosk: str | None = None, rag=None):
        self.campus = campus
        if kiosk is not None:
            if kiosk not in campus.entities or campus.entities[kiosk]["kind"] != "building":
                raise ValueError(f"키오스크 건물 id '{kiosk}' 이(가) buildings 에 없음")
            campus.kiosk = kiosk
        self.linker = Linker(campus)
        self.parser = parser or RuleParser()
        self.policy = policy or Policy()
        self.llm = llm
        self.rag = rag  # 온톨로지에 없는 긴 설명은 문서 검색(RAG)으로. None 이면 쓰지 않음
        self._floor, self._units = None, False  # answer() 가 질문마다 정한다(층·학과만 묻는 질문)

    def _witty(self, system: str, user: str, fallback: str, limit: int) -> tuple[str, str, list[str]]:
        """이스터에그 답을 LLM에게 맡긴다. 숫자·이모지·학교 장소 이름이 들어가면 버리고 정해 둔 답을 쓴다."""
        llm = self.llm or getattr(self.parser, "llm", None)
        if llm is None:
            return fallback, "fixed", []
        try:
            try:
                out = llm.complete(system, user, temperature=0.9)
            except TypeError:  # temperature 를 받지 않는 LLM
                out = llm.complete(system, user)
        except Exception as exc:  # LLM 서버가 꺼져 있으면 정해 둔 답
            return fallback, "fixed", [f"EGG: {exc}"]
        out = re.sub(r"\s+", " ", (out or "").strip().strip('"\'“”'))
        names = self._place_names()
        if not out or len(out) > limit:
            why = "길이"
        elif re.search(r"\d", out) or EMOJI_RE.search(out) or "<" in out:
            why = "숫자·이모지"
        elif any(n in out and n not in fallback for n in names):
            why = "장소 이름"
        elif OVERCLAIM_RE.search(out):
            why = "과장"
        else:
            return out, "llm", []
        return fallback, "fixed", [f"EGG: LLM 답 버림({why}): {out[:60]}"]

    def _place_names(self) -> list[str]:
        if not hasattr(self, "_names"):
            c = self.campus
            self._names = sorted({n for e in c.entities.values() for n in [e["name"], *e.get("aliases", [])]
                                  if len(n) >= 2}, key=len, reverse=True)
        return self._names

    # ---- 진입점 ----
    def answer(self, question: str, now: dt.datetime | None = None, polish: bool = False) -> Answer:
        now = now or dt.datetime.now()
        c = self.campus
        if GREETING_RE.match(question):  # 인사는 사실이 필요 없는 말: 온톨로지·문서를 찾지 않는다
            thanks = re.search(r"고마|고맙|감사|땡큐|ㄱㅅ", question)
            if hasattr(self.parser, "last"):
                self.parser.last = {"by": "rule", "intent": "GREETING"}  # 이전 질문의 판단이 남지 않게
            return Answer("도움이 되어 기뻐요. 더 궁금한 게 있으면 물어보세요." if thanks else
                          "안녕하세요. 건물 위치, 운영시간, 연락처, 학사 절차를 물어보세요.",
                          "ok", "GREETING", [], [], c.is_sample)
        egg = next((e for e in EGGS if e[0].search(question)), None)
        if egg:
            if hasattr(self.parser, "last"):
                self.parser.last = {"by": "rule", "intent": "EASTER_EGG"}
            text, by, bad = ((egg[1], "fixed", []) if egg[3:] == ("fixed",) else
                             self._witty(EGG_SYSTEM, f"방문객: {question}", egg[1], 90))
            extra = {"egg": egg[2]} if egg[2] else {}
            extra["egg_by"] = by
            return Answer(text, "ok", "EASTER_EGG", [], [], c.is_sample, violations=bad, polished=by == "llm", extra=extra)
        mood = next((m for m in MOOD if m[0].search(question)), None)
        if mood:
            a = self.answer(mood[1], now=now, polish=polish)
            if a.status == "ok":
                lead, by, bad = self._witty(MOOD_SYSTEM, f"방문객: {question}", mood[2].strip(), 40)
                a.text = lead + " " + a.text
                a.extra["egg_by"] = by
                a.violations = a.violations + bad
            return a
        p = self.parser.parse(question, self.linker, c)
        # "편의점 몇 시에 닫아?", "지금 문 연 식당 있어?": 가장 가까운 곳을 찾을 때 무엇을 함께 답할지
        self._nearest_ask = ("open" if NOW_RE.search(question) and OPEN_RE.search(question)
                             else "hours" if HOURS_RE.search(question) else None)

        def make(text, status, entities=(), **kw) -> Answer:
            srcs = sorted({c.entities[e]["source"] for e in entities if c.entities[e].get("source")})
            return Answer(text, status, p.intent, list(entities), srcs, c.is_sample, **kw)

        if p.intent == "PERSONAL":
            self.policy.authorize("lookup_personal_data")
            return make(REFUSE_PERSONAL, "refused")
        if PROF_RE.search(question):  # 교수 연구실·연락처는 데이터에 없다: 학과 사무실로 안내(지어내지 않음)
            p.intent = "UNKNOWN"
            u = next((x for x in p.entities if x in c.entities and c.entities[x]["kind"] == "department"), None)
            text = "교수님 연구실이나 개인 연락처는 제가 가진 정보에 없어요."
            if u and (c.place_text(u) or c.entities[u].get("phone")):
                place, phone = c.place_text(u), c.entities[u].get("phone")
                text += f" {c.name(u)} 사무실" + (f"({place})" if place else "") + "에 문의해 주세요." + (
                    f" 전화번호는 {josa(str(phone), '이에요/예요')}." if phone else "")
                return make(text, "missing", [u])
            return make(text + " 학과 사무실에 문의해 주세요.", "missing")
        self._floor, self._units = None, False
        places = [x for x in p.entities if x in c.entities and c.entities[x]["kind"] in ("building", "area", "facility", "department", "room")]
        fm = FLOOR_ASK_RE.search(question)
        if (HERE_RE.search(question) and c.kiosk in c.entities and not places and p.intent != "NEAREST"
                and "가까" not in question and (fm or CONTENT_ASK_RE.search(question))):
            p.entities, p.intent = [c.kiosk, *[x for x in p.entities if x in CATEGORY]], "CONTENTS"  # '여기 3층엔 뭐 있어?'
            places = [c.kiosk]
        b0 = places[0] if places and c.entities[places[0]]["kind"] in ("building", "area") else None
        if b0 and p.intent in ("CONTENTS", "LOCATION", "UNKNOWN", "DESCRIBE", "NAME_ONLY"):
            if fm:  # '공학관 3층엔 뭐 있어?': 그 층만
                self._floor = -int(fm.group(2)) if fm.group(1) else int(fm.group(2))
                p.intent, p.entities = "CONTENTS", [b0]
            elif UNIT_ASK_RE.search(question):  # '사회과학관엔 무슨 학과들 있어?': 학과·전공만
                self._units = True
                p.intent, p.entities = "CONTENTS", [b0]
            elif c.entities[b0]["kind"] == "building" and p.intent in ("UNKNOWN", "DESCRIBE", "NAME_ONLY") \
                    and BUILDING_DESC_RE.search(question):  # 'C3은 뭐하는 건물이야?'
                p.intent, p.entities = "DESCRIBE", [b0]
        svc = self._service(question, p)
        if svc is not None:  # '등록금 문의 어디로 해?': 일(업무)로 물으면 업무 provider 부서의 업무별 번호
            p.intent = "CONTACT"
            text, ents, extra = svc
            bad = check_text(text, c, grounding_for(c, ents))
            if bad:
                return make(UNKNOWN, "unknown", ents, violations=bad)
            return make(text, "ok", ents, extra=extra)
        self._settle_same_place(p)
        also = self._pick_ambiguous(p)  # 이름이 같은 곳이 여럿이면 되묻지 않고 가장 알맞은 곳을 골라 답한다
        if p.intent == "UNKNOWN":
            # 온톨로지에 값이 없는 질문(조건·자격·서류·예외 등): 문서 검색(RAG). 범위는 온톨로지가 정한다
            doc = self._document(question, [e for e in p.entities if e in c.entities])
            if doc is not None:
                p.intent = "DOCUMENT"
                return Answer(*doc[:2], "DOCUMENT", doc[2], doc[3], c.is_sample, extra=doc[4])
        if p.intent == "UNKNOWN" and p.entities and p.entities[0] in c.entities:
            # 아는 장소에 대해 모르는 내용(메뉴·가격 등)을 물음: 위치로 바꿔 답하지 않고, 지어내지 않도록 LLM 에도 넘기지 않는다
            eid = p.entities[0]
            name, phone = c.name(eid), c.entities[eid].get("phone")
            office = c.entities[eid].get("office")  # 구역(학생생활관)은 담당 사무실(hasOffice)의 전화
            if not phone and office in c.entities and c.entities[office].get("phone"):
                return make(f"{name}에 대해 그 내용은 제가 가진 정보에 없어요. "
                            f"{c.name(office)}에 문의해 주세요. 전화번호는 {josa(str(c.entities[office]['phone']), '이에요/예요')}.",
                            "missing", [eid, office])
            if phone:  # 모르는 내용이어도 물어볼 곳(데이터에 있는 전화)은 알려 준다
                return make(f"{name}에 대해 그 내용은 제가 가진 정보에 없어요. "
                            f"{name}에 직접 문의해 주세요. 전화번호는 {josa(str(phone), '이에요/예요')}.",
                            "missing", [eid])
            return make(f"{name}에 대해 그 내용은 제가 가진 정보에 없어요. "
                        "위치나 운영시간, 전화번호를 물어보시면 아는 만큼 안내해 드릴게요.", "missing", [eid])
        if p.intent == "UNKNOWN" or (not p.entities and p.intent != "WEEKEND_OPEN"):
            return make(UNKNOWN, "unknown")
        if not self.policy.authorize(INTENT_ACTION[p.intent]).allowed:
            return make(UNKNOWN, "unknown")

        out = getattr(self, "_" + p.intent.lower())(p.entities, now)
        text, status, ents, minutes = out[:4]
        extra = out[4] if len(out) > 4 else self._map_extra(ents)
        g = grounding_for(c, ents, minutes)
        if p.intent == "NEAREST" or (p.intent in ("CONTENTS", "WEEKEND_OPEN") and p.entities and p.entities[-1] in CATEGORY):
            g.words_ok.add(normalize(p.entities[-1]))  # '제일 가까운 복사실은' 의 범주 이름
        violations = check_text(text, c, g)
        if violations:  # 템플릿이 근거 밖의 말을 했다면 코드/데이터 문제 -> 답하지 않고 기록
            return make(UNKNOWN, "unknown", ents, violations=violations)

        polished = False
        if polish and self.llm is not None and status == "ok":
            try:
                new = self.llm.complete(POLISH_SYSTEM, f"질문: {question}\n안내문: {text}").strip()
            except Exception as exc:  # 네트워크 오류 등: 템플릿 답변 유지
                violations = [f"POLISH: {exc}"]
            else:
                bad = check_text(new, c, g)
                if new and not bad:
                    text, polished = new, True
                else:
                    violations = bad or ["POLISH: 빈 응답"]
        if also and status == "ok":
            # 데이터에 있는 이름만 덧붙인다(검증 뒤에 붙여도 지어낸 사실이 없음)
            text += f" ※ 같은 이름이 {', '.join(also)}에도 있어요."
        return make(text, status, ents, violations=violations, polished=polished, extra=extra)

    def _service(self, question: str, p):
        """업무(Service) 문의처. 연락·문의를 묻는 말 + 업무 낱말이 있을 때만. 다른 부서를 직접 말했으면 쓰지 않는다."""
        c = self.campus
        if not SERVICE_ASK_RE.search(question):
            return None
        # 질문에 '전화·번호·연락처·문의'가 직접 있으면 의도 판단(LLM)보다 그 말을 따른다
        if p.intent not in ("CONTACT", "UNKNOWN", "PROCEDURE", "PROCEDURE_WHERE", "DESCRIBE", "NAME_ONLY", "NEAREST") \
                and not re.search(r"전화|번호|연락처|문의", question):
            return None
        nq = normalize(question)
        hits = sorted(((len(normalize(w)), s) for s in c.data.get("services") or [] for w in s["words"]
                       if normalize(w) in nq), key=lambda x: -x[0])
        if not hits:
            return None
        s = hits[0][1]
        prov = s["provider"]
        if prov not in c.entities:
            return None
        ok = {prov, c.building_of(prov), *c.reasoner.objects(prov, "partOf")}
        for e in p.entities:  # '인공지능공학전공 휴학 문의'처럼 다른 조직을 말했으면 그쪽 답(절차·학과 연락처)을 둔다
            o = c.entities.get(e)
            if o and e not in ok and o["kind"] in ("department", "facility", "building", "area") and \
                    not (o["kind"] in ("facility", "building") and c.building_of(e) == c.building_of(prov)):
                return None
            if o and o["kind"] == "procedure" and o.get("department") != prov:
                return None
        what = s["name"] if s["name"].endswith("문의") else s["name"] + " 문의"
        text = f"{josa(what, '은/는')} {c.name(prov)} 담당이에요. 전화번호는 {josa(str(s['phone']), '이에요/예요')}."
        place = c.place_text(prov)
        if place:
            text += f" 사무실은 {place}에 있어요."
        extra = self._map_extra([prov])
        extra["reasoning"] = (c.reasoner.explain(prov, "offers", s["id"])  # [자료] provider + [역관계] offers
                              + [f"[결과] 업무 '{s['name']}' → {c.name(prov)}, 업무별 번호 {s['phone']} (부서 전화번호안내)"])
        return text, [prov], extra

    def _document(self, question: str, eids: list[str]):
        """RAG 답 + 온톨로지 문의처. RAG 쪽 숫자·문장은 rag.py 가 문서와 대조해 확인했고, 덧붙이는 문의처는 온톨로지 값이다."""
        if self.rag is None or not self.policy.authorize("answer_from_document").allowed:
            return None
        d = self.rag.answer(question, eids)
        if d is None:
            return None
        c = self.campus
        ents = list(eids)
        text = d.text.rstrip()
        # 문의처: 질문의 개체(전화가 있으면) → 문서를 낸 부서 순
        who = next((e for e in eids if c.entities[e].get("phone")), None) or next(
            (c.entities[e]["office"] for e in eids if c.entities[c.entities[e].get("office", e)].get("phone")
             and c.entities[e].get("office")), None)
        if who is None:
            who = next((x for x in self.rag.search.docs[d.doc].get("publishedBy") or []
                        if c.entities.get(x, {}).get("phone")), None)
        if who:
            ents.append(who) if who not in ents else None
            text += f" 자세한 건 {c.name(who)}에 문의해 주세요. 전화번호는 {josa(str(c.entities[who]['phone']), '이에요/예요')}."
        extra = {"doc": {"title": d.title, "url": d.url, "section": d.chunk, "quote": d.quote,
                         "scope": [self.rag.search.docs[x]["title"] for x in d.scope]},
                 "reasoning": d.reasoning}
        return text, "ok", ents, [f"{d.title} {d.url}"], extra

    KIND_RANK = {"building": 0, "area": 1, "department": 2, "facility": 3, "room": 4}

    def _pick_ambiguous(self, p) -> list[str]:
        """이름이 같은 후보 중 하나를 고른다: 질문에 필요한 정보(전화·운영시간)가 있는 곳 → 건물·구역·부서·시설·호실 순
        → 키오스크에서 가까운 순. 반환: 고르지 않은 곳의 건물 이름(안내 한 줄용)."""
        c = self.campus
        also = []
        for grp in p.ambiguous:
            need = {"CONTACT": "phone", "HOURS": "hours", "OPEN_NOW": "hours"}.get(p.intent)

            def key(e):
                d = c.distance_m(c.kiosk, e) if c.kiosk else None
                return (bool(need) and not c.entities[e].get(need), self.KIND_RANK.get(c.entities[e]["kind"], 9),
                        d if d is not None else 1e9)
            pick = min(grp, key=key)
            p.entities = [pick if e in grp else e for e in p.entities]
            for e in grp:
                b = c.building_of(e)
                if e != pick and b and b != c.building_of(pick) and c.name(b) not in also:
                    also.append(c.name(b).split("(")[0])
        p.ambiguous = []
        return also

    # ---- 같은 이름의 건물과 그 안의 조직(예: 약학대학 건물 / 약학대학)은 되묻지 않음 ----
    def _settle_same_place(self, p) -> None:
        c = self.campus
        keep = []
        for grp in p.ambiguous:
            bs = [e for e in grp if c.entities[e]["kind"] == "building"]
            others = [e for e in grp if e not in bs]
            same = (len(bs) == 1 and others and all(
                c.building_of(e) in (None, bs[0]) and c.name(e) == c.name(bs[0]) for e in others))
            if not same:
                keep.append(grp)
                continue
            # 전화·운영시간은 조직이, 위치·길찾기는 건물이 답한다
            # 절차·일정 질문에 함께 나온 학과는 문의처로 쓰므로 조직 쪽
            pick = others[0] if p.intent in ("CONTACT", "HOURS", "OPEN_NOW", "PROCEDURE", "PROCEDURE_WHERE") else bs[0]
            p.entities = [pick if e in grp else e for e in p.entities]
        p.ambiguous = keep

    # ---- 키오스크 기준 도보 추정과 화면용 지도 정보 ----
    def _from_here(self, eid):
        c = self.campus
        k = c.kiosk
        if not k or c.building_of(eid) == k:
            return None
        return c.walk(k, eid)

    def _map_extra(self, ents) -> dict:
        c = self.campus
        target = next((e for e in ents if c.entities.get(e) and c.building_of(e) and c.building_of(e) != c.kiosk), None)
        if not c.kiosk or not target:
            return {}
        a, b = c.map_point(c.kiosk), c.map_point(target)
        if not a or not b:
            return {}
        w = c.walk(c.kiosk, target)
        return {"route": {"from": a, "to": b, "meters": w["meters"], "minutes": w["minutes"], "estimate": True}}

    # ---- 의도별 처리: (text, status, 근거 개체들, 근거 소요시간들[, 화면용 extra]) ----
    def _missing(self, name, what, eid):
        return f"{name}의 {what} 정보가 등록돼 있지 않아요. 직접 문의해 주세요.", "missing", [eid], []

    def _note(self, e, phones: bool = True) -> str:
        """메모. 전화번호가 든 메모(담당별 번호 등)는 위치 답에서는 빼고(phones=False) 전화번호 답에 붙인다."""
        if not e.get("note") or (not phones and PHONE_RE.search(e["note"])):
            return ""
        return f" ※ {e['note']}"

    def _location(self, ents, now):
        c, eid = self.campus, ents[0]
        e = c.entities[eid]
        if e["kind"] == "building":
            near = c.neighbors(eid)
            if not near:
                code = e.get("mapCode")
                text = (f"{josa(e['name'], '은/는')} 캠퍼스맵 {code}번 건물이에요." if code
                        else f"{josa(e['name'], '은/는')} 캠퍼스 안의 건물이에요.")
                if c.kiosk == eid:
                    return f"지금 계신 곳이 {e['name']}이에요.", "ok", [eid], []
                w = self._from_here(eid)
                if w:
                    text += f" 여기서 걸어서 약 {w['minutes']}분 거리예요."
                    return text, "ok", [eid], [w["minutes"]]
                return text, "ok", [eid], []
            names = ", ".join(c.name(n) for n in near)
            last = josa(c.name(near[-1]), "과/와")[len(c.name(near[-1])):]
            return f"{josa(e['name'], '은/는')} {names}{last} 가까이 있어요.", "ok", [eid, *near], []
        if e["kind"] == "area":
            def short(m):  # '학생생활관 진리관' -> '진리관' (구역 이름을 되풀이하지 않음)
                n = c.name(m).removeprefix(e["name"]).strip() or c.name(m)
                return f"{n}({c.entities[m]['mapCode']})" if c.entities[m].get("mapCode") else n
            members = ", ".join(short(m) for m in e["members"])
            text = f"{josa(e['name'], '은/는')} 건물 {len(e['members'])}개로 되어 있어요. {members}예요."
            office = e.get("office")
            if office:
                text += f" 행정 업무는 {c.place_text(office)}에 있는 {josa(c.name(office), '이/가')} 맡아요."
            w = self._from_here(eid)
            if w:
                text += f" 여기서 걸어서 약 {w['minutes']}분이에요."
            ents = [eid, *e["members"], *([office] if office else [])]
            return text + self._note(e, phones=False), "ok", ents, [w["minutes"]] if w else []
        served = e.get("servedAt")
        if served in c.entities:  # 프로그램: 그것을 제공하는 시설로 안내
            here = " 지금 계신 건물이에요." if c.kiosk and c.building_of(served) == c.kiosk else ""
            return (f"{josa(e['name'], '은/는')} {c.place_text(served)} {c.name(served)}에서 제공해요.{here}",
                    "ok", [eid, served], [])
        place = c.place_text(eid)
        if not place:
            if e.get("homepage"):
                return (f"{e['name']}의 사무실 위치는 아직 등록돼 있지 않아요. 학과 홈페이지에서 확인해 주세요.",
                        "missing", [eid], [], {"homepage": e["homepage"]})
            if e.get("phone"):
                return (f"{e['name']}의 위치는 캠퍼스맵에 등록돼 있지 않아요. "
                        f"전화로 문의해 주세요. 번호는 {josa(str(e['phone']), '이에요/예요')}.{self._note(e, phones=False)}", "missing", [eid], [])
            return self._missing(e["name"], "위치", eid)
        w = self._from_here(eid)
        tail = f" 여기서 걸어서 약 {w['minutes']}분이에요." if w else ""
        if c.kiosk and c.building_of(eid) == c.kiosk:
            tail = " 지금 계신 건물이에요."
        return (f"{josa(e['name'], '은/는')} {place}에 있어요.{tail}{self._note(e, phones=False)}", "ok", [eid],
                [w["minutes"]] if w else [])

    def _inside_with_hours(self, eid) -> list[str]:
        """건물 자체에 운영시간이 없을 때, 그 건물 안에서 운영시간이 등록된 시설·부서."""
        c = self.campus
        if c.entities[eid]["kind"] != "building" or c.hours(eid):
            return []
        return [x for x, e in c.entities.items()
                if x != eid and e["kind"] in ("facility", "department") and e.get("building") == eid and c.hours(x)]

    def _hours(self, ents, now):
        c, eid = self.campus, ents[0]
        e = c.entities[eid]
        inside = self._inside_with_hours(eid)
        if inside:
            parts = ", ".join(f"{c.name(x)} {fmt_rules(c.hours(x))}" for x in inside)
            return (f"{josa(e['name'], '은/는')} 시설마다 운영시간이 달라요. {josa(parts, '이에요/예요')}."
                    " 방학·공휴일 운영은 다를 수 있어요.", "ok", [eid, *inside], [])
        if not c.hours(eid):
            if e.get("hoursNote"):  # 공지에 시간은 있으나 요일 등이 없어 hours 로 못 넣은 경우: 공지 내용 그대로
                return (f"{e['name']}의 운영시간은 공지 기준으로 {e['hoursNote']}{self._closure_text(eid, now)}"
                        f"{self._note(e, phones=False)}", "ok", [eid], [])
            return self._missing(e["name"], "운영시간", eid)
        rules = fmt_rules(c.hours(eid))
        return (f"{e['name']}의 운영시간은 {josa(rules, '이에요/예요')}.{self._closure_text(eid, now)}{self._note(e)}",
                "ok", [eid], [])

    def _closure_span(self, eid, now) -> str:
        """지금 또는 앞으로 걸린 휴업: '2026년 12월 21일부터 2027년 2월 26일까지 운영하지 않아요(이유)'."""
        today = now.date().isoformat()
        for cl in self.campus.entities[eid].get("closures") or []:
            if not cl.get("end") or cl["end"] >= today:
                span = f"{fmt_date(cl['start'])}부터" + (f" {fmt_date(cl['end'])}까지" if cl.get("end") else "")
                return f"{span} 운영하지 않아요{('(' + cl['note'] + ')') if cl.get('note') else ''}"
        return ""

    def _closure_text(self, eid, now) -> str:
        span = self._closure_span(eid, now)
        return f" 단, {span}." if span else ""

    def _open_now(self, ents, now):
        c, eid = self.campus, ents[0]
        e = c.entities[eid]
        inside = self._inside_with_hours(eid)
        if inside:
            opened = [(x, c.is_open(x, now)[1]) for x in inside if c.is_open(x, now)[0]]
            if opened:
                parts = ", ".join(f"{c.name(x)}(오늘 {close}까지)" for x, close in opened)
                text = f"{e['name']} 안에서 지금 운영 중인 곳은 {josa(parts, '이에요/예요')}."
            else:
                text = f"{e['name']} 안에서 지금 운영 중인 시설은 없어요."
            return text + " 공휴일과 방학 중 운영은 반영되지 않았어요.", "ok", [eid, *inside], []
        cl = c.closure(eid, now.date())
        if cl:
            return f"{josa(e['name'], '은/는')} {self._closure_span(eid, now)}.", "ok", [eid], []
        if not c.hours(eid):
            if e.get("hoursNote"):
                return (f"{josa(e['name'], '은/는')} 요일별 운영시간이 등록돼 있지 않아 지금 여는지 확인할 수 없어요. "
                        f"공지 기준 운영시간은 {e['hoursNote']}", "ok", [eid], [])
            return self._missing(e["name"], "운영시간", eid)
        is_open, close = c.is_open(eid, now)
        caveat = " 공휴일과 방학 중 운영은 반영되지 않았어요."
        if is_open:
            text = f"{josa(e['name'], '은/는')} 지금 운영 중이에요. 오늘 {close}에 끝나요."
        else:
            nxt = c.next_open(eid, now)
            if nxt is None:
                text = f"{josa(e['name'], '은/는')} 지금 운영하지 않아요. 앞으로 일주일 안에는 운영 시간이 없어요."
            else:
                offset, day, start = nxt
                when = "오늘" if offset == 0 else "내일" if offset == 1 else f"{DAY_KO[day]}요일"
                text = f"{josa(e['name'], '은/는')} 지금 운영 시간이 아니에요. 다음 운영은 {when} {start}부터예요."
        return text + caveat + self._note(e), "ok", [eid], []

    def _contact(self, ents, now):
        c, eid = self.campus, ents[0]
        if c.entities[eid]["kind"] == "area" and c.entities[eid].get("office"):
            eid = c.entities[eid]["office"]  # 학생생활관 전화 = 학생생활관 행정실 전화
        e = c.entities[eid]
        if not e.get("phone") and e["kind"] == "building":
            # 건물 전화 = 그 건물에 있는 전화 있는 부서가 하나뿐이면 그 부서(예: 박물관 → 박물관 사무실)
            inside = [x for x, o in c.entities.items()
                      if o["kind"] == "department" and o.get("building") == eid and o.get("phone")]
            if len(inside) == 1:
                eid, e = inside[0], c.entities[inside[0]]
        if not e.get("phone"):
            return self._missing(e["name"], "연락처", eid)
        note = self._note(e) if PHONE_RE.search(e.get("note") or "") else ""
        return f"{e['name']}의 전화번호는 {josa(str(e['phone']), '이에요/예요')}.{note}", "ok", [eid], []

    def _route(self, ents, now):
        c = self.campus
        a, b = ents[0], ents[1]
        ba, bb = c.building_of(a), c.building_of(b)
        an, bn = c.name(a), c.name(b)
        if ba == bb:
            return (f"{josa(an, '과/와')} {josa(bn, '은/는')} 같은 건물인 {c.name(ba)}에 있어요.",
                    "ok", [a, b], [])
        r = c.route(ba, bb)
        if r is None:
            w = c.walk(ba, bb)  # 건물 연결 정보가 없으면 좌표로 추정
            if w is None:
                return f"{an}에서 {bn}까지 가는 길 정보가 등록돼 있지 않아요. 직접 문의해 주세요.", "missing", [a, b], []
            start = "여기서" if ba == c.kiosk else f"{an}에서"
            code = c.entities[bb].get("mapCode")
            where = f"캠퍼스맵 {code}번 건물로, " if code and b == bb else ""  # 학생들은 건물을 번호로 부른다("B2")
            text = (f"{josa(bn, '은/는')} {where}{start} 직선으로 약 {w['meters']}m, 걸어서 약 {w['minutes']}분이에요."
                    if start == "여기서" else
                    f"{an}에서 {bn}까지는 직선으로 약 {w['meters']}m, 걸어서 약 {w['minutes']}분이에요.")
            if c.place_text(b) and b != bb and c.entities[b]["kind"] != "area":
                text += f" {josa(bn, '은/는')} {c.place_text(b)}에 있어요."
            text += " 화면의 QR을 찍으면 휴대폰 지도로 이어서 안내해요."
            pa, pb = c.map_point(ba), c.map_point(bb)
            extra = {"route": {"from": pa, "to": pb, **w, "estimate": True}} if pa and pb else {}
            return text, "ok", [a, b], [w["minutes"]], extra
        path = " → ".join(c.name(x) for x in r["path"])
        text = f"{an}에서 {bn}까지는 {path} 순서로 가요."
        mins = []
        if r["minutes"] is not None:
            text += f" 걸어서 약 {int(r['minutes'])}분 걸려요."
            mins = [r["minutes"]] + [c.graph[u][v]["minutes"] for u, v in zip(r["path"], r["path"][1:])]
        return text, "ok", [a, b, *r["path"]], mins

    def _in_category(self, eid, cat) -> bool:
        """시설이 범주에 드는가: 클래스 소속(추론 결과)으로 판단. 하위클래스까지 포함된다."""
        R = self.campus.reasoner
        return any(R.has_type(eid, cl) for cl in CATEGORY[cat][3])

    def _category_reason(self, eid, cat) -> list[str]:
        R = self.campus.reasoner
        cl = next(cl for cl in CATEGORY[cat][3] if R.has_type(eid, cl))
        return R.explain_type(eid, cl)

    def _nearest(self, ents, now):
        c, cat = self.campus, ents[0]
        cands = []
        for eid, e in c.entities.items():
            if e["kind"] == "facility" and self._in_category(eid, cat):
                d = 0.0 if c.building_of(eid) == c.kiosk else c.distance_m(c.kiosk, eid)
                if d is not None:
                    staff = "교직원" in e["name"]  # 방문객·학생 안내가 우선
                    fl = e.get("floor")
                    cands.append((round(d, -1), staff, fl is None, abs(fl) if fl is not None else 0, eid))
        if not cands:
            return f"{cat} 정보가 등록돼 있지 않아요.", "missing", [], []
        cands.sort()
        ask = getattr(self, "_nearest_ask", None)
        if ask == "open":  # 지금 여는 곳 중에서 가장 가까운 곳
            opened = [x for x in cands if c.is_open(x[-1], now)[0]]
            if not opened:
                return (f"지금 운영 중인 {josa(cat, '은/는')} 없어요. 공휴일과 방학 중 운영은 반영되지 않았어요.",
                        "ok", [x[-1] for x in cands[:3]], [])
            cands = opened
        eid = cands[0][-1]
        e = c.entities[eid]
        extra = self._map_extra([eid])
        extra["reasoning"] = self._category_reason(eid, cat)
        tail, tail_ents = "", []
        if ask == "open":
            tail = f" 오늘 {c.is_open(eid, now)[1]}까지 운영해요."
            extra["reasoning"].append(f"[결과] 지금({now:%H:%M}) 운영 중인 {cat} {len(cands)}곳 중 가장 가까움")
        elif ask == "hours":
            h = self._hours([eid], now)
            tail, tail_ents = " " + h[0], h[2]
        out = self._nearest_text(eid, cat, e, extra)
        text = out[0].replace("여기서 제일 가까운", "지금 운영 중인 곳 중 여기서 제일 가까운", 1) if ask == "open" else out[0]
        return (text + tail, out[1], list(dict.fromkeys(out[2] + tail_ents)), out[3], out[4])

    def _nearest_text(self, eid, cat, e, extra):
        c = self.campus
        if normalize(e["name"]) == normalize(cat):  # '가장 가까운 이발소는 이발소예요' 처럼 되풀이하지 않는다
            if c.building_of(eid) == c.kiosk:
                fl = e.get("floor")
                where = f"이 건물 {('지하 ' + str(-fl)) if fl is not None and fl < 0 else fl}층" if fl is not None else "이 건물"
                return f"{josa(e['name'], '은/는')} {where}에 있어요.", "ok", [eid], [], extra
            w = c.walk(c.kiosk, eid)
            return (f"{josa(e['name'], '은/는')} {c.place_text(eid)}에 있고, 걸어서 약 {w['minutes']}분이에요.",
                    "ok", [eid], [w["minutes"]], extra)
        if c.building_of(eid) == c.kiosk:
            fl = e.get("floor")
            where = f"이 건물 {('지하 ' + str(-fl)) if fl is not None and fl < 0 else fl}층" if fl is not None else "이 건물"
            return (f"여기서 제일 가까운 {josa(cat, '은/는')} {josa(e['name'], '이에요/예요')}. {where}에 있어요.",
                    "ok", [eid], [], extra)
        w = c.walk(c.kiosk, eid)
        return (f"여기서 제일 가까운 {josa(cat, '은/는')} {josa(e['name'], '이에요/예요')}. "
                f"{c.place_text(eid)}에 있고, 걸어서 약 {w['minutes']}분이에요.", "ok", [eid], [w["minutes"]], extra)

    def _weekend_open(self, ents, now):
        """주말에 여는 곳. WeekendOpenFacility 는 데이터에 없는 '정의된 클래스'라 추론기가 운영시간으로 분류한다.
        휴업 기간(시간에 따라 바뀜)은 OWL 로 표현하지 않고 여기서 덧붙인다."""
        c, R = self.campus, self.campus.reasoner
        cat = ents[0] if ents else None
        found = [x for x in R.instances("scnu:WeekendOpenFacility") if x in c.entities]
        if cat:
            found = [x for x in found if self._in_category(x, cat)]
        found.sort(key=lambda x: (c.distance_m(c.kiosk, x) or 0) if c.kiosk else 0)
        what = cat or "곳"
        # 주말 운영시간은 있지만 지금 휴업·운영 종료인 곳은 따로 말한다(휴업은 시간에 따라 바뀌어 OWL 밖에서 판단)
        closed = [x for x in found if c.closure(x, now.date())]
        found = [x for x in found if x not in closed]
        tail = "".join(f" {josa(c.name(x), '은/는')} 주말 운영시간이 있지만 {self._closure_span(x, now)}." for x in closed)
        if not found and closed:
            return (f"지금 주말에 여는 {josa(what, '이/가')} 없어요.{tail}", "ok", closed, [],
                    {"reasoning": R.explain_type(closed[0], "scnu:WeekendOpenFacility")
                     + [f"[결과] WeekendOpenFacility → {len(closed)}개, 그중 지금 휴업 {len(closed)}개"]})
        if not found:
            return (f"주말에 여는 {josa(what, '이/가')} 등록돼 있지 않아요.", "ok", [], [],
                    {"reasoning": ["[결과] WeekendOpenFacility" + (f" ⊓ {cat}" if cat else "") + " → 0개"]})
        parts = []
        for x in found:
            rules = [h for h in c.hours(x) if set(h["days"]) & {"sat", "sun"}]
            when = fmt_rules([{**h, "days": [d for d in h["days"] if d in ("sat", "sun")]} for h in rules])
            span = self._closure_span(x, now)
            parts.append(f"{c.name(x)}({c.place_text(x)}, {when})" + (f" — {span}" if span else ""))
        text = f"주말에도 여는 {josa(what, '은/는')} {len(found)}곳이에요. " + "; ".join(parts) + "." + tail
        reasoning = R.explain_type(found[0], "scnu:WeekendOpenFacility")
        if cat:
            reasoning += self._category_reason(found[0], cat)
        reasoning.append(f"[결과] WeekendOpenFacility" + (f" ⊓ {cat}" if cat else "") + f" → {len(found)}개 (모두 추론, 자료에 직접 적힌 것 0개)")
        if closed:
            reasoning.append(f"[결과] 그중 지금 휴업이라 뺀 곳 {len(closed)}개 (휴업 기간은 시각에 따라 코드가 판단)")
        return text, "ok", found + closed, [len(found)], {"reasoning": reasoning}

    def _procedure(self, ents, now):
        c, eid = self.campus, ents[0]
        e = c.entities[eid]
        dep = c.entities[e["department"]]
        steps = " ".join(f"{i}) {s.rstrip('.')}." for i, s in enumerate(e["steps"], 1))
        parts = [f"{josa(e['name'], '은/는')} 다음 순서로 진행해요. {steps}"]
        if e.get("documents"):
            parts.append(f"필요한 서류는 {josa(', '.join(e['documents']), '이에요/예요')}.")
        place = c.place_text(dep["id"])
        if place:
            parts.append(f"담당은 {dep['name']}이고, {place}에 있어요.")
        else:
            parts.append(f"담당은 {josa(dep['name'], '이에요/예요')}.")
        if dep.get("phone"):
            parts.append(f"전화번호는 {josa(str(dep['phone']), '이에요/예요')}.")
        if e.get("period"):
            cal = c.entities[e["period"]]
            parts.append(f"신청 기간은 {josa(self._range(cal), '이에요/예요')}.")
        unit_text, unit = self._unit_contact(ents, dep["id"])
        return " ".join(parts) + self._note(e) + unit_text, "ok", [eid] + unit, []

    def _unit_contact(self, ents, handler):
        """'인공지능공학전공 휴학'처럼 학과를 함께 말했으면 그 학과 사무실을 문의처로 덧붙인다(데이터에 있는 값만)."""
        c = self.campus
        if len(ents) < 2 or ents[1] == handler or ents[1] not in c.entities:
            return "", []
        u = c.entities[ents[1]]
        place, phone = c.place_text(u["id"]), u.get("phone")
        if not place and not phone:
            return "", []
        if place and phone:
            s = f"{u['name']} 사무실은 {place}에 있고, 전화번호는 {josa(str(phone), '이에요/예요')}."
        elif place:
            s = f"{u['name']} 사무실은 {place}에 있어요."
        else:
            s = f"{u['name']} 전화번호는 {josa(str(phone), '이에요/예요')}."
        return " " + s, [u["id"]]

    def _procedure_where(self, ents, now):
        c, eid = self.campus, ents[0]
        e = c.entities[eid]
        dep = c.entities[e["department"]]
        place = c.place_text(dep["id"])
        text = f"{e['name']} 담당은 {dep['name']}이에요."
        if place:
            text = f"{e['name']} 담당은 {dep['name']}이고, {place}에 있어요."
        if dep.get("phone"):
            text += f" 전화번호는 {josa(str(dep['phone']), '이에요/예요')}."
        unit_text, unit = self._unit_contact(ents, dep["id"])
        text += unit_text
        R = c.reasoner  # 처리 건물 = 담당 부서(handledBy)가 있는 건물(locatedIn): 연쇄 속성 processedIn
        bs = R.objects(eid, "processedIn")
        extra = self._map_extra([dep["id"]])
        if bs:
            extra["reasoning"] = R.explain(eid, "processedIn", bs[0])
        return text, "ok", [eid] + unit, [], extra

    UNIT_LABEL = {"school": "스쿨", "college": "단과대학", "department": "학과", "major": "전공"}

    def _describe(self, ents, now):
        """'X가 뭐야?': 온톨로지에 적힌 분류(클래스)·소속(partOf)·위치·운영·연락처로 X를 소개한다."""
        c, eid = self.campus, ents[0]
        e = c.entities[eid]
        kind, name = e["kind"], e["name"]
        if kind == "building":
            return self._building_brief(eid, now)
        if kind == "area":
            return self._location(ents, now)
        if kind == "procedure":
            return self._procedure(ents, now)
        if kind == "calendar":
            return self._calendar(ents, now)
        used, parts, reasoning = [eid], [], []
        parent = None
        if kind == "department":
            label = self.UNIT_LABEL.get(e.get("unitType"), "부서")
            parent = e.get("partOf")
            if parent in c.entities:
                parts.append(f"{josa(name, '은/는')} {c.name(parent)} 소속 {josa(label, '이에요/예요')}.")
                used.append(parent)
            else:
                parts.append(f"{josa(name, '은/는')} 국립순천대 {josa(label, '이에요/예요')}.")
            if e.get("summary") or e.get("description"):  # 학과 홈페이지 소개(말로 듣기 좋게 줄인 것이 있으면 그것)
                parts.append(e.get("summary") or e["description"])
            subs = [x for x in c.reasoner.objects(eid, "hasPart") if x in c.entities]
            if subs and e.get("unitType") in ("school", "college"):
                parts.append(f"소속 학과·전공은 {len(subs)}개예요.")
            place = c.place_text(eid)
            if place:
                parts.append(f"사무실은 {place}에 있어요.")
            # 데이터에는 '전공 partOf 스쿨', '학과 locatedIn 건물' 한 방향만 있다.
            # 같은 소속·같은 건물의 다른 조직은 추론기가 만든 역관계(hasPart, contains)로 찾는다.
            R = c.reasoner
            if parent in c.entities:
                sibs = sorted((x for x in R.objects(parent, "hasPart")
                               if x in c.entities and x != eid and c.entities[x].get("partOf") == parent), key=c.name)
                if sibs:
                    more = f" 등 {len(sibs)}곳" if len(sibs) > 3 else ""
                    parts.append(f"같은 {c.name(parent)}에는 {', '.join(c.name(x) for x in sibs[:3])}{more}도 있어요.")
                    used += sibs[:3]
                    reasoning += R.explain(parent, "hasPart", sibs[0])
            b = c.building_of(eid)
            if b and c.entities[b]["kind"] == "building":
                co = sorted((x for x in R.objects(b, "contains") if x in c.entities and x not in (eid, parent)
                             and c.entities[x]["kind"] == "department" and c.entities[x].get("partOf") != parent),
                            key=lambda x: (c.entities[x].get("floor") or 0, c.name(x)))
                if co:
                    def fl(x):
                        f = c.entities[x].get("floor")
                        return f"({f}층)" if f is not None and f > 0 else ""
                    more = f" 등 {len(co)}곳" if len(co) > 2 else ""
                    parts.append(f"같은 건물에는 다른 소속의 {', '.join(c.name(x) + fl(x) for x in co[:2])}{more}도 있어요.")
                    used += [b, *co[:2]]
                    reasoning += R.explain(b, "contains", co[0])
        else:
            label = FACILITY_TYPES.get(e.get("type"), ("시설" if kind == "facility" else "호실", None))[0]
            parts.append(f"{josa(name, '은/는')} {josa(label, '이에요/예요')}.")
            served = e.get("servedAt")
            if served in c.entities:
                where = c.place_text(served)
                parts.append(f"{where + ' ' if where else ''}{c.name(served)}에서 제공해요.")
                used.append(served)
            elif c.place_text(eid):
                parts.append(f"{c.place_text(eid)}에 있어요.")
            if c.hours(eid):
                parts.append(f"운영시간은 {josa(fmt_rules(c.hours(eid)), '이에요/예요')}.")
            elif e.get("hoursNote"):
                parts.append(f"운영시간은 공지 기준으로 {e['hoursNote']}")
            if e.get("price"):
                parts.append(f"가격은 {josa(e['price'], '이에요/예요')}.")
            span = self._closure_span(eid, now)
            if span:
                parts.append(f"단, {span}.")
        if e.get("phone"):
            parts.append(f"전화번호는 {josa(str(e['phone']), '이에요/예요')}.")
        extra = {"homepage": e["homepage"]} if e.get("homepage") else {}
        if reasoning:
            extra["reasoning"] = reasoning
        return " ".join(parts), "ok", used, [], extra

    def _building_brief(self, eid, now):
        """'C3은 뭐하는 건물이야?': 이름·캠퍼스맵 번호 + 안에 있는 곳(contains, 추론) + 거리."""
        c, R = self.campus, self.campus.reasoner
        e = c.entities[eid]
        code = e.get("mapCode")
        text = (f"캠퍼스맵 {code}번 건물은 {josa(e['name'], '이에요/예요')}." if code
                else f"{josa(e['name'], '은/는')} 캠퍼스 안의 건물이에요.")
        if e.get("summary") or e.get("description"):
            text += " " + (e.get("summary") or e["description"])
        inside = [x for x in R.objects(eid, "contains") if x in c.entities and not c.entities[x].get("servedAt")
                  and c.entities[x]["kind"] in ("facility", "department")]
        inside.sort(key=lambda x: (c.entities[x]["kind"] != "department", c.entities[x].get("floor") or 0, c.name(x)))
        used, extra = [eid], self._map_extra([eid])
        if inside:
            more = f" 등 {len(inside)}곳" if len(inside) > 4 else ""
            text += f" 안에는 {josa(', '.join(c.name(x) for x in inside[:4]) + more, '이/가')} 있어요."
            used += inside[:4]
            extra["reasoning"] = R.explain(eid, "contains", inside[0]) + [f"[결과] {e['name']} contains ? → {len(inside)}곳"]
        minutes = []
        if c.kiosk == eid:
            text += " 지금 계신 건물이에요."
        else:
            w = self._from_here(eid)
            if w:
                text += f" 여기서 걸어서 약 {w['minutes']}분 거리예요."
                minutes = [w["minutes"]]
        return text, "ok", used, minutes, extra

    # ---- 추론 결과로 답하는 질문 ----
    def _list(self, ids, with_place=None) -> str:
        c = self.campus
        names = []
        for x in ids[:LIST_MAX]:
            f = c.entities[x].get("floor")
            b = c.name(c.building_of(x)).split("(")[0] if with_place and c.building_of(x) else ""
            where = b + " " if b and b.split()[-1] not in c.name(x) else ""  # '진리관 편의점(진리관)' 처럼 겹치면 생략
            names.append(f"{c.name(x)}({where}{'지하 ' + str(-f) if f is not None and f < 0 else f}층)"
                         if f is not None else (f"{c.name(x)}({where.strip()})" if where else c.name(x)))
        more = f" 등 {len(ids)}곳" if len(ids) > LIST_MAX else ""
        return ", ".join(names) + more

    def _contents(self, ents, now):
        """건물·구역에 무엇이 있나. 데이터에는 '시설 locatedIn 건물'만 있고, 
        건물 contains 시설(역관계)·구역 areaContains 시설(연쇄)은 추론기가 만든 사실이다."""
        c, R = self.campus, self.campus.reasoner
        eid, cat = ents[0], (ents[1] if len(ents) > 1 else None)
        e = c.entities[eid]
        prop = "areaContains" if e["kind"] == "area" else "contains"
        # 프로그램(천원의 아침밥 등)은 장소가 아니라 그 안에서 제공되는 것이라 시설 목록에서 뺀다
        inside = [x for x in R.objects(eid, prop) if x in c.entities and not c.entities[x].get("servedAt")]
        area = e["kind"] == "area"

        def order(x):
            f = c.entities[x].get("floor")
            return (c.building_of(x) or "", f if f is not None else 99, c.name(x))
        facs = sorted((x for x in inside if c.entities[x]["kind"] == "facility"), key=order)
        offices = sorted((x for x in inside if c.entities[x]["kind"] == "department"), key=order)
        rooms = sorted((x for x in inside if c.entities[x]["kind"] == "room"), key=order)
        if self._units:  # 학과·전공만
            offices = [x for x in offices if c.entities[x].get("unitType") in ("major", "department", "school", "college")]
            if not offices:
                return self._missing(e["name"], "학과·전공 사무실", eid)
            extra = self._map_extra([eid])
            extra["reasoning"] = R.explain(eid, prop, offices[0]) + [f"[결과] {e['name']} {prop} ? 중 학과·전공 {len(offices)}곳"]
            return (f"{e['name']}에는 {self._list(offices)} 사무실이 있어요.", "ok", [eid, *offices[:LIST_MAX]],
                    [len(offices)], extra)
        if self._floor is not None:  # 그 층만
            fl = self._floor
            here = [x for x in facs + offices + rooms if c.entities[x].get("floor") == fl]
            label = f"지하 {-fl}층" if fl < 0 else f"{fl}층"
            extra = self._map_extra([eid])
            if not here:
                extra["reasoning"] = [f"[결과] {e['name']} {prop} ? 중 {label}: 0곳"]
                return (f"{e['name']} {label}에 등록된 곳은 제 정보에 없어요.", "missing", [eid], [], extra)
            names = ", ".join(c.name(x) for x in here[:LIST_MAX * 2]) + (" 등" if len(here) > LIST_MAX * 2 else "")
            extra["reasoning"] = R.explain(eid, prop, here[0]) + [f"[결과] {e['name']} {prop} ? 중 {label}: {len(here)}곳"]
            where = "지금 계신 건물" if c.kiosk == eid else e["name"]
            return (f"{where} {label}에는 {josa(names, '이/가')} 있어요.", "ok", [eid, *here[:LIST_MAX * 2]], [len(here)], extra)
        n_inferred = sum(R.is_inferred(eid, prop, x) for x in inside)
        summary = f"[결과] {e['name']} {prop} ? → {len(inside)}개 (자료에 직접 적힌 것 {len(inside) - n_inferred}개, 추론 {n_inferred}개)"
        extra = self._map_extra([eid])
        if cat:
            pat = CATEGORY[cat][2]
            hit = [x for x in facs if self._in_category(x, cat)] + [x for x in rooms if pat and pat.search(c.name(x))]
            if not hit:
                extra["reasoning"] = [summary, f"[결과] 그중 '{cat}' 이름이 든 곳 없음"]
                return (f"{e['name']}에는 {josa(cat, '이/가')} 등록돼 있지 않아요. "
                        f"'가장 가까운 {cat}'처럼 물어보시면 가까운 곳을 찾아 드릴게요.", "ok", [eid], [], extra)
            extra["reasoning"] = R.explain(eid, prop, hit[0]) + (
                self._category_reason(hit[0], cat) if c.entities[hit[0]]["kind"] == "facility" else []) + [summary]
            return (f"네, {e['name']}에는 {josa(self._list(hit, area), '이/가')} 있어요.", "ok", [eid, *hit[:LIST_MAX]],
                    [len(hit)], extra)
        if not inside:
            return self._missing(e["name"], "안에 있는 곳", eid)
        parts, shown = [], []
        if facs:
            parts.append(f"시설은 {self._list(facs, area)}")
            shown += facs[:LIST_MAX]
        if offices:
            parts.append(f"부서·사무실은 {self._list(offices, area)}")
            shown += offices[:LIST_MAX]
        if rooms:
            parts.append(f"그 밖에 호실이 {len(rooms)}곳")
        text = f"{e['name']}에 있는 곳을 알려 드릴게요. " + ", ".join(parts) + " 있어요."
        if not facs and not offices:
            text = f"{e['name']}에는 호실이 {len(rooms)}곳 있어요. 예를 들면 {josa(self._list(rooms[:3]), '이에요/예요')}."
            shown = rooms[:3]
        first = (facs or offices or rooms)[0]
        extra["reasoning"] = R.explain(eid, prop, first) + [summary]
        return text, "ok", [eid, *shown], [len(facs), len(offices), len(rooms), len(inside)], extra

    def _parts(self, ents, now):
        """학사조직이 둔 학과·전공. 데이터에는 '전공 partOf 스쿨'만 있고, hasPart(역관계)와
        usesBuilding(= hasPart ∘ locatedIn, 연쇄)은 추론기가 만든다."""
        c, R = self.campus, self.campus.reasoner
        eid = ents[0]
        e = c.entities[eid]
        parts = [x for x in R.objects(eid, "hasPart") if x in c.entities]
        if not parts:
            return self._missing(e["name"], "소속 학과·전공", eid)
        label = {"major": "전공", "department": "학과", None: "부서"}
        kinds = sorted({label.get(c.entities[x].get("unitType"), "학과·전공") for x in parts})
        what = "·".join(kinds)
        parts.sort(key=lambda x: c.name(x))
        # 바로 아래가 아닌 부서(이행 추론으로 찾은 것)는 어디 소속인지 붙인다: '주차관리실(총무과 소속)'
        deep = [x for x in parts if c.entities[x].get("partOf") != eid]
        names = ", ".join(c.name(x) + (f"({c.name(c.entities[x]['partOf'])} 소속)" if x in deep else "")
                          for x in parts[:LIST_MAX * 2])
        more = " 등" if len(parts) > LIST_MAX * 2 else ""
        text = f"{e['name']}에는 {josa(what, '이/가')} {len(parts)}개 있어요. {josa(names + more, '이에요/예요')}."
        bs = R.objects(eid, "usesBuilding")
        if bs:
            text += f" {what} 사무실은 {', '.join(c.name(b).split('(')[0] for b in bs)}에 있어요."
        reasoning = R.explain(eid, "hasPart", (deep or parts)[0])
        if bs:
            reasoning += R.explain(eid, "usesBuilding", bs[0])
        reasoning.append(f"[결과] {e['name']} hasPart ? → {len(parts)}개 (이행 추론 {len(deep)}개), "
                         f"usesBuilding ? → {len(bs)}개 (모두 추론)")
        return text, "ok", [eid, *parts, *bs], [len(parts)], {"reasoning": reasoning}

    def _calendar(self, ents, now):
        c, eid = self.campus, ents[0]
        e = c.entities[eid]
        if e["kind"] != "calendar":
            return self._missing(e["name"], "신청 기간", eid)
        if e["start"] == e["end"]:
            text = f"{josa(e['name'], '은/는')} {josa(self._range(e), '이에요/예요')}."
        else:
            text = f"{e['name']} 기간은 {josa(self._range(e), '이에요/예요')}."
        return text + self._note(e), "ok", [eid], []

    @staticmethod
    def _range(cal) -> str:
        """기간을 명사구로: '2027년 2월 10일부터 2027년 2월 12일까지' (하루면 날짜 하나)."""
        if cal["start"] == cal["end"]:
            return fmt_date(cal["start"])
        return f"{fmt_date(cal['start'])}부터 {fmt_date(cal['end'])}까지"
