"""질문 이해: 의도(intent)와 대상 개체를 뽑는다.

RuleParser  키워드 규칙. LLM 이 없거나 LLM 판단이 온톨로지와 맞지 않을 때 쓰는 예비 파서.
LLMParser   (기본) LLM 이 의도와 '질문 속 말'을 뽑고, 개체 연결과 호환성 검사를 온톨로지가 한다.
            검증에 실패하면 RuleParser 로 되돌아간다(LLM 이 없는 개체를 만들어도 통하지 않는다).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .textutil import normalize

INTENTS = ["LOCATION", "HOURS", "OPEN_NOW", "CONTACT", "ROUTE", "NEAREST", "PROCEDURE", "PROCEDURE_WHERE",
           "CALENDAR", "DESCRIBE", "CONTENTS", "PARTS", "WEEKEND_OPEN", "PERSONAL", "UNKNOWN"]
LOCATABLE = {"building", "area", "facility", "department", "room"}

PERSONAL_RE = re.compile(r"(?<![가-힣])내\s*(성적|학점|시간표|수강|정보|등록금|장학|출석|개인)|비밀번호|주민\s*등록"
                         # 다른 사람의 연락처: '홍길동 학생 전화번호', '친구 휴대폰 번호' ('학생식당 전화번호'는 아님)
                         r"|(?:학생|친구|동기|선배|후배|조교)(?:의)?\s*(?:개인\s*)?(?:전화\s*번호|연락처|휴대\s*폰|핸드폰|주소|이메일)"
                         r"|(?:휴대\s*폰|핸드폰)\s*번호")
ROUTE_RE = re.compile(r"어떻게\s*가|가는\s*(길|방법)|경로|찾아\s*가|가려면|길\s*안내|까지\s*가")
NOW_RE = re.compile(r"지금|현재|아직")
DO_RE = re.compile(r"해\??$|해요|하나|하니|하는지|하고\s*있")  # "천원의 아침밥 지금 해?"
PRICE_RE = re.compile(r"얼마|가격|비용|몇\s*원")
OPEN_RE = re.compile(r"열|운영|영업|문")
HOURS_RE = re.compile(r"몇\s*시|시간|까지|운영|영업|언제\s*(열|닫)|열어|닫아|오픈|마감")
CONTACT_RE = re.compile(r"전화|연락처|번호|문의처")
PROC_WHERE_RE = re.compile(r"어디서|어디에서|어디로|어느\s*(부서|과|팀|곳)|누구")
WHEN_RE = re.compile(r"언제|기간|마감")
NEAREST_RE = re.compile(r"가까운|가깝|근처|주변|제일\s*가까|어디\s*있|어디야|어디에")
# 편의시설 범주: (범주 이름, 질문에서 찾을 말, 호실 이름에서 찾을 말, 시설 클래스들)
# 시설은 이름이 아니라 클래스 소속으로 고른다. 소속은 추론기가 schema.org 하위클래스 공리로 만든다
# (예: '먹을 곳' = schema:FoodEstablishment → 식당·패스트푸드점·카페가 모두 들어감).
# 순서가 중요하다: 좁은 범주를 먼저 둔다('햄버거 먹고 싶어' → 먹을 곳이 아니라 패스트푸드점).
# 데이터에 쓰인 시설 클래스는 모두 어느 범주로든 찾을 수 있어야 한다(tests: 모든 시설 클래스에 범주가 있음).
CATEGORIES = [
    ("패스트푸드점", re.compile(r"패스트\s*푸드|햄버거|버거"), None, ["schema:FastFoodRestaurant"]),
    ("식료품점", re.compile(r"장\s*(을\s*)?(보|볼|봐)|식료품|채소|야채|과일|로컬\s*푸드|(?<!스)마트"), None, ["schema:GroceryStore"]),
    ("서점", re.compile(r"서점|책\s*(을\s*)?(사|살|파는)|교재"), re.compile(r"서점"), ["schema:BookStore"]),
    ("이발소", re.compile(r"이발|미용|머리\s*(를\s*)?(자르|깎|잘라|깍|하고)|헤어|커트"), None, ["schema:HairSalon"]),
    ("공부할 곳", re.compile(r"공부\s*(할|하|하기)|자습|열람실|스터디|독서실"), re.compile(r"열람실|스터디"), ["scnu:StudySpace"]),
    ("쉴 곳", re.compile(r"쉴\s*(수|곳|데|만한)|쉬(고|러)\s*(싶|갈|가)|휴게|휴식|낮잠|누울"), re.compile(r"휴게"), ["scnu:Lounge"]),
    ("컴퓨터실", re.compile(r"(?i)컴퓨터\s*(실|쓸|쓰|사용)|pc\s*(실|방)|피시방"), re.compile(r"컴퓨터|실습실"), ["scnu:ComputerLab"]),
    ("상담실", re.compile(r"상담실|상담\s*(받을|할)\s*(수\s*있는\s*)?(곳|데)"), re.compile(r"상담"), ["scnu:CounselingService"]),
    ("공연장", re.compile(r"공연|강당|행사장|콘서트"), re.compile(r"강당|공연"), ["schema:EventVenue"]),
    ("전시실", re.compile(r"전시"), re.compile(r"전시"), ["scnu:ExhibitionSpace"]),
    ("골프 연습장", re.compile(r"골프"), None, ["schema:GolfCourse"]),
    ("식당", re.compile(r"식당|밥|학식"), re.compile(r"식당"), ["schema:Restaurant", "schema:FastFoodRestaurant"]),
    ("먹을 곳", re.compile(r"먹을|먹고|음식|배고|요기"), None, ["schema:FoodEstablishment"]),
    ("편의점", re.compile(r"편의점|매점|점빵|간식"), re.compile(r"편의점|매점"), ["schema:ConvenienceStore"]),
    ("가게", re.compile(r"가게|상점|쇼핑|살\s*수|사려|파는"), None, ["schema:Store"]),
    ("카페", re.compile(r"카페|커피"), re.compile(r"카페"), ["schema:CafeOrCoffeeShop"]),
    ("은행", re.compile(r"은행|ATM|atm|현금"), re.compile(r"은행"), ["schema:BankOrCreditUnion"]),
    ("복사실", re.compile(r"프린터|프린트|출력|복사|인쇄"), re.compile(r"복사실"), ["scnu:PrintingService"]),
    ("보건진료실", re.compile(r"보건|아파|다쳤"), re.compile(r"보건"), ["schema:MedicalClinic"]),
    ("운동 시설", re.compile(r"운동할|운동하|스포츠"), None, ["schema:SportsActivityLocation"]),
    ("체력단련실", re.compile(r"헬스|체력|운동|휘트니스"), re.compile(r"체력단련실|휘트니스"), ["schema:ExerciseGym"]),
]
CATEGORY = {c[0]: c for c in CATEGORIES}
# "주말에 여는 곳 있어?": 정의된 클래스 WeekendOpenFacility(추론기가 운영시간으로 분류)
WEEKEND_RE = re.compile(r"주말|토요일|일요일")
OPEN_WORD_RE = re.compile(r"여는|열어|열려|열었|문\s*열|운영|영업|하는\s*(곳|데)|해\?|하나|해요|해$")


# "학생회관에 뭐 있어?" / "기숙사 안에 어떤 시설 있어?": 건물·구역에 무엇이 있나(추론: contains, areaContains)
CONTENTS_RE = re.compile(r"뭐\s*있|뭐가\s*있|무엇이\s*있|뭐뭐|어떤\s*(곳|시설|부서|게|것)|안에|들어\s*있|시설\s*(목록|알려)")
HAS_RE = re.compile(r"있어|있나|있니|있어요|있나요|있습니까|있음")
# "우주항공첨단소재스쿨에 어떤 전공 있어?": 학사조직이 둔 학과·전공(추론: hasPart = partOf 의 반대)
PARTS_RE = re.compile(r"(어떤|무슨|무엇|뭔)\s*(전공|학과)|(전공|학과)\S*\s*(뭐|목록|종류|몇|알려)|뭐\s*있|뭐가\s*있|소속")
# "국제처에 어떤 팀 있어?" / "사무국 소속 부서": 행정조직이 둔 부서(추론: hasPart, partOf 이행)
ADMIN_PARTS_RE = re.compile(r"(어떤|무슨|무엇|뭔)\s*(팀|부서|과|센터)|(팀|부서)\S*\s*(뭐|목록|종류|몇|알려)|소속|하위|뭐\s*있|뭐가\s*있")
# "인공지능공학전공이 뭐야?", "천원의 아침밥 소개해줘": 그 개체가 무엇인지 (분류·소속·위치·연락처)
DESCRIBE_RE = re.compile(r"뭐야|뭐예요|뭐에요|뭔데|뭐지|뭐니|뭐임|뭐하는|무엇|무슨\s*(곳|데|과|부서)|어떤\s*(곳|데|학과|전공|부서|과)이|어떤\s*(곳|데|학과|전공|부서)\s*(야|예요|이에요|인가|이야)|소개|설명")
DESCRIBE_FILLER = re.compile(r"[\s?!.~]|이|가|은|는|에|대해서?|대한|좀|요|줘|주세요|해|알려|간단히|곳|데|학과|전공|부서|과|야|예요|이에요|인가|이야|무슨|어떤|하는")


def is_describe(q: str) -> bool:
    """이름을 뺀 나머지가 '뭐야'류 말과 조사뿐이면 '무엇인가' 질문 ('메뉴 뭐야'는 아님)."""
    if not DESCRIBE_RE.search(q):
        return False
    return not DESCRIBE_FILLER.sub("", DESCRIBE_RE.sub("", q))


WHERE_RE = re.compile(r"어디|위치|몇\s*층|찾|가고\s*싶|있어|있나|있니|있어요|있나요")
# 장소 이름만 말하거나 "알려줘" 정도만 붙이면 위치 안내로 본다. 이 말들 말고 다른 어절이 남으면 다른 질문.
FILLER_RE = re.compile(r"사무실|학과사무실|건물|정보|안내|알려|알려줘|알려주세요|주세요|해줘|줘|좀|혹시|그럼|그러면|"
                       r"뭐야|뭐예요|뭔가요")


def leftover(question: str, mentions) -> bool:
    """질문에서 개체 이름 부분을 빼고, 끼워 넣는 말이 아닌 어절이 남는가."""
    from .textutil import other_words
    covered = set()
    for m in mentions:  # 위치는 normalize(질문) 기준. 어절을 공백 없이 이으면 그 문자열과 같다
        covered.update(range(m.start, m.end))
    rest, pos = [], 0
    for tok in re.findall(r"[^\W_]+", question.lower()):
        rest.append("".join(ch for i, ch in enumerate(tok, pos) if i not in covered))
        pos += len(tok)
    return bool(other_words([w for w in rest if re.search(r"[가-힣a-z]", w)], FILLER_RE))


def category_of(question: str):
    for name, q_re, *_ in CATEGORIES:
        if q_re.search(question):
            return name
    return None


def academic_first(ents, kinds):
    """"인공지능공학전공 휴학": 절차·학사일정을 앞에 둔다. 함께 말한 학과는 문의처로 뒤에 남는다."""
    academic = [j for j, k in enumerate(kinds) if k in ("procedure", "calendar")]
    if academic and kinds[0] not in ("procedure", "calendar"):
        i = academic[0]
        ents = [ents[i]] + [e for j, e in enumerate(ents) if j != i]
        kinds = [kinds[i]] + [k for j, k in enumerate(kinds) if j != i]
    return ents, kinds


def contact_unit(ents, kinds, amb, campus) -> list[str]:
    """절차와 함께 말한 학과·부서(문의처). '약학대학'처럼 건물과 이름이 같으면 학과 쪽을 고른다."""
    for e, k in zip(ents[1:], kinds[1:]):
        if k != "department":
            same = next((g for g in amb if e in g), [])
            e = next((x for x in same if campus.entities[x]["kind"] == "department"), None)
        if e:
            return [e]
    return []


@dataclass
class Parse:
    intent: str
    entities: list[str] = field(default_factory=list)
    ambiguous: list[list[str]] = field(default_factory=list)


def calendar_by_word(campus, words, today=None) -> str | None:
    """'개강 언제야', '등록금 내는 기간': 학사일정 이름·별칭에 그 말이 들어 있는 일정 중 아직 안 끝난 가장 이른 것."""
    import datetime as dt
    today = (today or dt.date.today()).isoformat()
    best = None
    for w in words:
        w = re.sub(r"\s", "", normalize(str(w)))
        if len(w) < 2:
            continue
        for eid, e in campus.entities.items():
            if e["kind"] != "calendar" or (e.get("end") or "") < today:
                continue
            names = [re.sub(r"\s", "", normalize(n)) for n in [e["name"], *e["aliases"]]]
            if any(w in n for n in names) and (best is None or e["start"] < campus.entities[best]["start"]):
                best = eid
    return best


class RuleParser:
    def parse(self, question: str, linker, campus) -> Parse:
        if PERSONAL_RE.search(question):
            return Parse("PERSONAL")
        mentions, amb = linker.find_mentions(question)
        ents = [m.eid for m in mentions]
        cat = category_of(question)
        if WEEKEND_RE.search(question) and OPEN_WORD_RE.search(question) and not ents:
            return Parse("WEEKEND_OPEN", [cat] if cat else [], amb)
        # "제일 가까운 카페" / "카페 어디야": 특정 시설 이름 대신 범주를 물으면 키오스크 기준 가장 가까운 곳
        if cat and getattr(campus, "kiosk", None) and (NEAREST_RE.search(question) or not ents):
            named = [e for e in ents if campus.entities[e]["kind"] in ("facility", "room")]  # '피아노실습실'은 범주가 아니라 그 방
            if not named or NEAREST_RE.search(question) and re.search(r"가까|근처|주변", question):
                return Parse("NEAREST", [cat], amb)
        if not ents:
            return Parse("UNKNOWN", [], amb)
        kinds = [campus.entities[e]["kind"] for e in ents]
        locatable = [e for e, k in zip(ents, kinds) if k in LOCATABLE]

        if len(locatable) >= 2 and (ROUTE_RE.search(question) or ("에서" in question and "까지" in question)):
            return Parse("ROUTE", locatable[:2], amb)
        kiosk = getattr(campus, "kiosk", None)
        if len(locatable) == 1 and kiosk and ROUTE_RE.search(question):
            return Parse("ROUTE", [kiosk, locatable[0]], amb)  # 출발지는 키오스크가 있는 건물

        # "인공지능공학전공 휴학"처럼 학과와 절차·학사일정을 함께 말하면 묻는 것은 절차·일정이다. 학과는 문의처로 뒤에 둔다
        ents, kinds = academic_first(ents, kinds)
        primary, kind = ents[0], kinds[0]
        if kind == "procedure":
            unit = contact_unit(ents, kinds, amb, campus)
            if WHEN_RE.search(question):
                period = campus.entities[primary].get("period")
                return Parse("CALENDAR", [period or primary], amb)
            return Parse("PROCEDURE_WHERE" if PROC_WHERE_RE.search(question) else "PROCEDURE", [primary] + unit, amb)
        if kind == "calendar":
            return Parse("CALENDAR", [primary], amb)
        # 의도는 이름을 뺀 나머지 말로 판단한다("학술정보운영팀 어디야"의 '운영'은 운영시간 질문이 아님)
        q = normalize(question)  # 개체 위치(start, end)는 정규화한 질문 기준
        for m in sorted(mentions, key=lambda m: -m.start):
            q = q[:m.start] + " " + q[m.end:]
        e0 = campus.entities[primary]
        if kind == "department" and e0.get("unitType") in ("school", "college", "department") and PARTS_RE.search(q):
            return Parse("PARTS", [primary], amb)
        if kind == "department" and not e0.get("unitType") and ADMIN_PARTS_RE.search(q):
            return Parse("PARTS", [primary], amb)
        if kind in ("building", "area"):
            if CONTENTS_RE.search(q):
                return Parse("CONTENTS", [primary], amb)
            if cat and HAS_RE.search(q):  # "학생회관에 카페 있어?"
                return Parse("CONTENTS", [primary, cat], amb)
        if is_describe(q):
            return Parse("DESCRIBE", [primary], amb)
        if kind == "facility" and WHEN_RE.search(q) and not WHERE_RE.search(q):
            return Parse("HOURS", [primary], amb)  # "천원의 아침밥 언제야"
        if PRICE_RE.search(q) and e0.get("price"):
            return Parse("DESCRIBE", [primary], amb)  # 가격은 소개 답에 들어 있다
        if NOW_RE.search(q) and (OPEN_RE.search(q) or kind == "facility" and DO_RE.search(q.strip())):
            return Parse("OPEN_NOW", [primary], amb)
        if HOURS_RE.search(q):
            return Parse("HOURS", [primary], amb)
        if CONTACT_RE.search(q):
            return Parse("CONTACT", [primary], amb)
        # 위치를 묻는 말이 없고 장소 이름 말고 다른 내용("메뉴", "가격" 등)이 남으면 위치 질문이 아니다
        if not WHERE_RE.search(q) and leftover(question, mentions):
            return Parse("UNKNOWN", [primary], amb)
        if e0.get("type") == "scnu:MealProgram" and not WHERE_RE.search(q):
            return Parse("DESCRIBE", [primary], amb)  # 프로그램 이름만 말하면 위치보다 소개가 먼저
        return Parse("LOCATION", [primary], amb)


# ---- LLM 파서 -------------------------------------------------------------------------------------
# LLM 은 '무엇을 묻는지(의도)'와 '무엇에 대해 묻는지(질문 속 이름)'만 말한다. 이름을 실제 개체로 바꾸는 일,
# 의도와 개체 종류가 맞는지 보는 일, 답에 들어갈 사실은 모두 온톨로지가 한다. 그래서 LLM 이 없는 장소를 말하거나
# 엉뚱한 의도를 골라도 사실이 지어내지지 않는다(맞지 않으면 규칙 파서로 되돌아간다).
INTENT_GUIDE = """\
NAME_ONLY: 묻는 말 없이 이름만 말함 ("학생식당", "천원의 아침밥", "학생생활관")
LOCATION: 어디 있는지, 몇 층인지, 어디서 하는지 ("도서관 어디야", "교무학사과 몇 층", "천원의 아침밥 어디서 해")
HOURS: 운영시간, 특정 요일·주말에 여는지 ("학생식당 몇 시까지 해", "체력단련실 운영시간", "일반열람실 주말에 열어?")
OPEN_NOW: '지금' 열려 있는지 ("향림마루 지금 열었어?")
CONTACT: 전화번호·연락처 ("학생과 전화번호", "기숙사 행정실 번호")
ROUTE: 가는 길 ("도서관 가는 길", "학생회관에서 대학본부까지 어떻게 가")
NEAREST: 특정 이름 없이 종류만 말하고 가까운 곳을 찾음 ("카페 어디 있어", "가까운 편의점", "배고파" → category 먹을 곳)
PROCEDURE: 학사·행정 절차를 어떻게 하는지 ("휴학 어떻게 해", "학생증 잃어버렸어", "인공지능공학전공 휴학")
PROCEDURE_WHERE: 그 절차를 어느 부서에서 하는지 ("휴학 신청 어디서 해")
CALENDAR: 날짜·기간·마감을 물음 ("수강신청 언제야", "졸업식 언제", "휴학 언제까지 해")
DESCRIBE: 그것이 무엇인지 소개 ("인공지능공학전공이 뭐야", "총무과는 뭐하는 곳이야")
CONTENTS: 건물·구역 안에 무엇이 있는지 ("학생회관에 뭐 있어", "학생회관에 은행 있어?" → category 은행, "학생회관에 먹을 데 있어?" → category 먹을 곳)
PARTS: 단과대학·스쿨·행정조직에 속한 학과·전공·부서 ("사범대학에 무슨 학과 있어", "OO스쿨에 어떤 전공 있어", "국제처에 어떤 팀 있어", "사무국 소속 부서 알려줘")
WEEKEND_OPEN: 주말에 여는 곳 ("주말에 여는 곳 있어?", "토요일에 여는 식당 있어?" → category 식당)
PERSONAL: 본인의 성적·학점·시간표 등 개인정보 ("내 성적 알려줘")
DETAIL: 위치·운영시간·전화·소개·절차 순서가 아닌 세부 내용(조건, 자격, 서류, 학점, 횟수, 기준, 예외, 메뉴, 가격 등). detail 에 그 말을 적는다
        ("학식 메뉴 뭐야" → detail 메뉴, "천원의 아침밥 얼마야" → detail 가격, "휴학 최대 몇 학기까지 돼" → detail 휴학 기간 한도,
         "질병휴학 서류 뭐야" → detail 서류, "복수전공 자격이 뭐야" → detail 자격, "OO학과 졸업요건 알려줘" → detail 졸업요건, "보건진료실 진료비 있어?" → detail 진료비)
UNKNOWN: 위 의도에 없는 질문(학교 제도·서비스에 대한 설명 질문 포함: "eduroam 어떻게 써", "장학금 종류 알려줘")"""

# 범주 이름과 그 범주를 가리키는 말(LLM 에게 주는 설명). 범주에 드는 시설은 추론기가 클래스 소속으로 고른다
CATEGORY_GUIDE = ("패스트푸드점(햄버거), 식료품점(장 보기·채소), 서점(책·교재 사기), 이발소(머리 자르기), "
                  "공부할 곳(열람실·자습), 쉴 곳(휴게실), 컴퓨터실(PC), 상담실(상담 받기), 공연장(강당·공연), 전시실(전시), 골프 연습장(골프), "
                  "식당(밥·학식), 먹을 곳(먹을 데·음식·배고파: 식당·카페·패스트푸드 모두), 편의점(매점·간식), "
                  "가게(살 수 있는 곳·상점), 카페(커피), 은행(ATM·현금), 복사실(프린트·출력·복사·인쇄), "
                  "보건진료실(아플 때·다쳤을 때), 운동 시설(운동할 곳·스포츠), 체력단련실(헬스·운동)")
assert all(c.split("(")[0] in CATEGORY for c in CATEGORY_GUIDE.split("), ")), "CATEGORY_GUIDE 와 CATEGORIES 이름이 달라요"

LLM_SYSTEM = (
    "너는 순천대 캠퍼스 안내 키오스크의 질문 분류기야. 질문을 읽고 JSON 하나만 답해.\n"
    '형식: {"intent": "<의도>", "mentions": ["<질문에 나온 장소·부서·학과·시설·절차·행사 이름>"], '
    '"category": "<종류 또는 null>", "detail": "<DETAIL 일 때 묻는 세부 내용, 아니면 null>"}\n'
    "mentions 에는 질문에 실제로 나온 이름만 그대로 적는다. 없는 이름을 만들지 않는다. 출발지·도착지가 있으면 출발지부터.\n"
    "category 는 질문에 그 종류를 가리키는 말이 직접 있을 때만 다음 중 하나로 적는다: " + CATEGORY_GUIDE + ". "
    "목록에 없는 종류(수영장 등)는 category 를 null 로 두고 mentions 에 그 말을 적는다.\n"
    "의도:\n" + INTENT_GUIDE
)


LLM_ONLY_INTENTS = ["NAME_ONLY", "DETAIL"]
PRICE_WORDS = ("가격", "요금", "비용", "얼마", "값")


def _compatible(intent: str, kinds: list[str]) -> bool:
    loc = [k for k in kinds if k in LOCATABLE]
    if intent in ("PROCEDURE", "PROCEDURE_WHERE"):
        return kinds[0] == "procedure"
    if intent == "CALENDAR":
        return kinds[0] in ("calendar", "procedure")
    if intent == "ROUTE":
        return len(loc) >= 2
    if intent in ("HOURS", "OPEN_NOW", "CONTACT"):
        return kinds[0] in ("facility", "department", "area", "building")
    if intent == "CONTENTS":
        return kinds[0] in ("building", "area")
    if intent == "PARTS":
        return kinds[0] == "department"
    if intent == "LOCATION":
        return kinds[0] in LOCATABLE
    if intent in ("DESCRIBE", "UNKNOWN"):
        return bool(kinds)
    return False


class LLMParser:
    """질문 이해를 LLM 에 맡기는 파서. LLM 이 없거나 답이 온톨로지와 맞지 않으면 RuleParser 로 되돌아간다."""

    def __init__(self, llm, fallback: RuleParser | None = None, cache_size: int = 256):
        self.llm, self.fallback = llm, fallback or RuleParser()
        self.llm_calls = 0
        self.fallbacks = 0
        self.last: dict = {}  # 마지막 판단 기록(화면 패널·평가용)
        self._cache: dict[str, dict | None] = {}
        self.cache_size = cache_size

    def _ask(self, question: str) -> dict | None:
        if question in self._cache:
            return self._cache[question]
        self.llm_calls += 1
        try:
            raw = self.llm.complete(LLM_SYSTEM, question)
        except Exception:
            return None  # LLM 서버가 꺼져 있으면 규칙 파서로(캐시하지 않음)
        m = re.search(r"\{.*\}", raw or "", re.S)
        try:
            data = json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            data = None
        if not isinstance(data, dict) or data.get("intent") not in INTENTS + LLM_ONLY_INTENTS:
            data = None
        if len(self._cache) >= self.cache_size:
            self._cache.pop(next(iter(self._cache)))
        self._cache[question] = data
        return data

    def parse(self, question: str, linker, campus) -> Parse:
        if PERSONAL_RE.search(question):  # 개인정보 거절은 LLM 판단에 맡기지 않는다
            self.last = {"by": "rule", "intent": "PERSONAL", "why": "개인정보 규칙"}
            return Parse("PERSONAL")
        data = self._ask(question)
        if data is None:
            return self._fallback(question, linker, campus, "LLM 응답 없음/형식 오류")
        intent = data["intent"]
        # 범주는 질문에 그 말이 있으면 온톨로지의 범주 어휘(CATEGORIES)가 정하고, 없을 때만 LLM 판단('배고파')
        cat = category_of(question) or (data.get("category") if data.get("category") in CATEGORY else None)
        self.last = {"by": "llm", "intent": intent, "mentions": data.get("mentions"), "category": cat}
        if intent == "PERSONAL":
            return Parse("PERSONAL")
        # 이름 → 개체: LLM 이 말한 이름을 먼저, 질문에서 온톨로지 이름 사전으로 찾은 개체를 뒤에 둔다
        ents: list[str] = []
        amb: list[list[str]] = []
        mentions = data.get("mentions") if isinstance(data.get("mentions"), list) else []
        for text in mentions[:3]:
            ms, a = linker.find_mentions(str(text))
            exact = [x for x in ms if x.score >= 100]
            ents += [x.eid for x in (exact or ms) if x.eid not in ents]  # 정확한 이름이 있으면 유사 일치는 버린다
            amb += [g for g in a if g not in amb]
        ms, a = linker.find_mentions(question)
        q_mentions = ms
        # 질문 전체에서 찾은 이름은 정확히 들어 있는 것만 보탠다. 오타 보정(유사 일치)은 LLM 이 이름을 못 찾았을 때만
        # ("입사 신청 어떻게"가 '수강신청 어떻게'로 잡히는 일을 막는다)
        llm_found = bool(ents)
        ents += [x.eid for x in ms if x.eid not in ents and (x.score >= 100 or not llm_found)]
        amb += [g for g in a if g not in amb]
        kiosk = getattr(campus, "kiosk", None)

        if intent == "WEEKEND_OPEN":
            named = [e for e in ents if campus.entities[e]["kind"] in ("facility", "building")]
            if named:  # "일반열람실 주말에 열어?", "주말에 도서관 열어?": 이름을 말한 곳이면 그곳의 운영시간
                return Parse("HOURS", named[:1], amb)
            return Parse("WEEKEND_OPEN", [cat] if cat else [], amb)
        if not ents and (intent == "CALENDAR" or WHEN_RE.search(question)):
            cal = calendar_by_word(campus, mentions)
            if cal:  # 이름이 정확히 맞지 않아도 학사일정 이름에 들어 있는 말이면 그 일정
                return Parse("CALENDAR", [cal], amb)
        # "체력단련실 몇 시까지 해?"처럼 범주만 말하면 가장 가까운 그 범주 시설(운영시간 질문이면 답에서 시간까지)
        if intent == "NEAREST" or (cat and not ents and intent in ("LOCATION", "NAME_ONLY", "UNKNOWN", "HOURS", "OPEN_NOW")):
            if cat and kiosk:
                return Parse("NEAREST", [cat], amb)
            return self._fallback(question, linker, campus, "범주 없음")
        if not ents:
            if intent in ("UNKNOWN", "DETAIL", "LOCATION", "NAME_ONLY", "DESCRIBE"):  # 온톨로지에 없는 대상: 지어내지 않는다
                return Parse("UNKNOWN", [], amb)
            return self._fallback(question, linker, campus, "온톨로지에 없는 이름")
        kinds = [campus.entities[e]["kind"] for e in ents]
        ents, kinds = academic_first(ents, kinds)
        if intent != "ROUTE":  # "70주년기념관 농협은행": 다른 개체를 품은 건물은 뒤로(물은 것은 안쪽 개체)
            inner = [e for e in ents if any(campus.building_of(e) == o for o in ents if o != e)]
            if inner and ents[0] not in inner and kinds[0] not in ("procedure", "calendar"):
                ents = inner[:1] + [e for e in ents if e != inner[0]]
                kinds = [campus.entities[e]["kind"] for e in ents]
        if intent in ("PROCEDURE", "PROCEDURE_WHERE") and kinds[0] != "procedure":
            # '수강신청'은 절차이면서 학사일정: 의도가 절차면 절차 개체를 고른다(같은 이름 묶음에서도 찾음)
            same = [x for g in amb if ents[0] in g for x in g] + ents
            proc = next((x for x in same if campus.entities[x]["kind"] == "procedure"), None)
            if proc:
                ents = [proc] + [e for e in ents if e != proc]
                kinds = [campus.entities[e]["kind"] for e in ents]
            elif intent == "PROCEDURE_WHERE" and kinds[0] == "department":
                intent = "CONTACT"  # "장학금 문의 어디로 해?" → 그 일을 맡은 부서의 연락처
            else:
                # 온톨로지에 없는 절차("학생생활관 입사 신청"): 규칙 파서로 억지로 맞추지 않고 그 대상의 문서에서 찾는다(RAG)
                intent = "UNKNOWN"
        if intent == "UNKNOWN" and q_mentions and not leftover(question, q_mentions):
            intent = "NAME_ONLY"  # "C1": 이름(건물 번호)만 말했는데 LLM 이 모른다고 봄 → 이름만 말한 것으로
        e0 = campus.entities[ents[0]]
        if intent == "NAME_ONLY" and leftover(question, q_mentions):
            # '이름만'이라는 LLM 판단을 확인: 이름 말고 다른 말("가격 알려줘", "어디야")이 남으면 판단이 틀린 것
            return self._fallback(question, linker, campus, "이름만이라고 했지만 다른 말이 남음")
        if intent == "NAME_ONLY":  # 이름만 말함: 무엇을 답할지는 개체의 클래스가 정한다
            intent = {"procedure": "PROCEDURE", "calendar": "CALENDAR"}.get(kinds[0], "LOCATION")
            if e0.get("servedAt"):  # 장소가 아닌 프로그램(천원의 아침밥)은 소개
                intent = "DESCRIBE"
        if intent == "DETAIL":  # 세부 내용: 온톨로지에 그 속성이 있을 때만 답하고, 없으면 '모름 + 문의처'
            detail = f"{data.get('detail') or ''} {question}"
            intent = "DESCRIBE" if e0.get("price") and any(w in detail for w in PRICE_WORDS) else "UNKNOWN"

        if intent == "ROUTE":
            loc = [e for e, k in zip(ents, kinds) if k in LOCATABLE]
            if len(loc) == 1 and kiosk:
                ents, kinds = [kiosk, loc[0]], ["building", kinds[ents.index(loc[0])]]
        if intent == "LOCATION" and kinds[0] in ("procedure", "calendar"):
            intent = "PROCEDURE_WHERE" if kinds[0] == "procedure" else "CALENDAR"
        # UNKNOWN(DETAIL 포함)은 그대로 둔다: 온톨로지 의도에 맞지 않는 질문이라 문서 검색(RAG)이 맡는다
        if not _compatible(intent, kinds):
            return self._fallback(question, linker, campus, f"{intent} 와 {kinds[0]} 가 맞지 않음")

        if intent in ("PROCEDURE", "PROCEDURE_WHERE"):
            return Parse(intent, [ents[0]] + contact_unit(ents, kinds, amb, campus), amb)
        if intent == "CALENDAR" and kinds[0] == "procedure":
            return Parse("CALENDAR", [campus.entities[ents[0]].get("period") or ents[0]], amb)
        if intent == "ROUTE":
            return Parse("ROUTE", [e for e, k in zip(ents, kinds) if k in LOCATABLE][:2], amb)
        if intent == "CONTENTS" and cat:
            return Parse("CONTENTS", [ents[0], cat], amb)
        return Parse(intent, ents[:1], amb)

    def _fallback(self, question, linker, campus, why: str = "") -> Parse:
        self.fallbacks += 1
        p = self.fallback.parse(question, linker, campus)
        self.last = {**self.last, "by": "rule", "why": why, "intent": p.intent}
        return p
