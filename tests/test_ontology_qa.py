"""온톨로지 검증 문항: 키오스크에 실제로 들어올 질문과 학교 데이터(ontology/campus.yaml)에서 직접 뽑은 기대값.

기대값은 엔진 출력을 복사한 것이 아니라 YAML(층·전화·운영시간)과 건물 좌표에서 손으로 계산했다.
키오스크 위치는 기본값인 학생회관(e1_student_union)이다.

실행:  .venv\\Scripts\\python.exe -m unittest tests.test_ontology_qa -v
"""
import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology"))

from campus.answer import Assistant  # noqa: E402
from campus.data import load_yaml, validate  # noqa: E402
from campus.ontology import Campus  # noqa: E402

MON_10 = dt.datetime(2026, 12, 14, 10, 0)   # 학기 중 월요일 오전
MON_12 = dt.datetime(2026, 12, 14, 12, 0)   # 학기 중 월요일 점심
MON_15 = dt.datetime(2026, 12, 14, 15, 0)   # 학기 중 월요일 오후(식당 쉬는 시간)
SAT_10 = dt.datetime(2026, 12, 26, 10, 0)   # 토요일 오전
WINTER = dt.datetime(2027, 1, 6, 12, 0)     # 방학 중 수요일 점심

# (번호, 분류, 질문, 기대 status, 기대 intent, 답에 꼭 있어야 할 말, 답에 있으면 안 되는 말, 기준 시각)
CASES = [
    # --- A. 건물 위치 ---
    ("A1", "건물 위치", "도서관 어디야?", "ok", "LOCATION", ["C1", "걸어서 약 1분"], [], None),
    ("A2", "건물 위치(별칭)", "중앙도서관 위치 알려줘", "ok", "LOCATION", ["C1"], [], None),
    ("A3", "건물 위치(줄임말)", "약대 어디에 있어?", "ok", "LOCATION", ["약학대학", "A2"], [], None),
    ("A4", "키오스크 건물", "학생회관 어디야?", "ok", "LOCATION", ["지금 계신 곳"], [], None),
    ("A5", "건물 위치", "대학본부 어디야?", "ok", "LOCATION", ["A1"], [], None),
    # --- B. 시설·부서 위치(층) ---
    ("B1", "시설 위치(같은 건물)", "학생식당 어디야?", "ok", "LOCATION", ["학생회관 1층", "지금 계신 건물"], [], None),
    ("B2", "시설 위치", "그룹스터디실 몇 층이야?", "ok", "LOCATION", ["도서관 3층"], [], None),
    ("B3", "부서 위치", "교무학사과 어디 있어?", "ok", "LOCATION", ["대학본부 2층"], ["061-", "이 번호는"], None),
    ("B4", "부서 위치", "학생상담센터 어디야?", "ok", "LOCATION", ["기초교육관 4층"], [], None),
    ("B5", "부서 위치(긴 이름 우선)", "대학원 행정실 어디야?", "ok", "LOCATION", ["사회과학관", "1층"], ["대학본부"], None),
    ("B6", "지하층", "70주년기념관 농협은행 어디야?", "ok", "LOCATION", ["70주년기념관 지하 1층"], [], None),
    # --- L. 여러 건물을 묶은 구역 (2026-12-20 '학생생활관 → 학생지원과' 오답 수정) ---
    ("L1", "구역 위치", "학생생활관 어디야?", "ok", "LOCATION", ["건물 6개", "진리관(A5)", "학생생활관 행정실"], ["학생지원과"], None),
    ("L2", "구역 별칭", "기숙사 어디야?", "ok", "LOCATION", ["학생생활관은"], ["학생지원과"], None),
    ("L3", "구역 이름만", "학생생활관", "ok", "LOCATION", ["학생생활관은"], ["학생지원과"], None),
    ("L4", "구역 전화 → 담당 사무실", "학생생활관 전화번호", "ok", "CONTACT", ["061-750-5062"], ["061-750-3050"], None),
    ("L5", "구역 길찾기", "생활관 가는 길", "ok", "ROUTE", ["학생생활관은 여기서", "QR"], [], None),
    ("L6", "구역 안 시설은 시설로", "학생생활관 식당 어디야?", "ok", "LOCATION", ["학생생활관 식당은", "부속동"], [], None),
    ("L7", "짧은 별칭은 정확할 때만", "학생과 전화번호", "ok", "CONTACT", ["061-750-3050"], [], None),
    # --- M. 학사일정·절차 (2026-12-20 추가 데이터) ---
    ("M1", "일정", "수강신청 언제야?", "ok", "CALENDAR", ["2027년 2월 1일부터 2027년 2월 5일까지"], [], None),
    ("M2", "일정", "졸업식 언제야?", "ok", "CALENDAR", ["2027년 2월 25일"], [], None),
    ("M3", "일정", "등록금 납부 기간 알려줘", "ok", "CALENDAR", ["2027년 2월 17일부터"], [], None),
    ("M4", "절차(일정과 같은 말)", "수강신청 어떻게 해?", "ok", "PROCEDURE", ["다음 순서로", "교무학사과", "2027년 2월 1일"], [], None),
    ("M5", "절차", "휴학 어떻게 해?", "ok", "PROCEDURE", ["향림통", "교무학사과", "061-750-3033"], [], None),
    ("M6", "절차 담당", "휴학 신청 어디서 해?", "ok", "PROCEDURE_WHERE", ["교무학사과", "대학본부 2층"], [], None),
    ("M7", "절차 기간 미공지", "휴학 언제까지 해?", "missing", "CALENDAR", ["등록돼 있지 않아요"], ["2027년"], None),
    ("M8", "절차(다른 장소 언급)", "증명서 발급 어떻게 해?", "ok", "PROCEDURE", ["도서관 1층", "무료"], [], None),
    ("M9", "절차 별칭", "학생증 잃어버렸어", "ok", "PROCEDURE", ["학생지원과", "3,000원"], [], None),
    # --- N. 휴업 기간·이전 (방학 시작 2026-12-21 기준) ---
    ("N1", "방학 휴업", "향림마루 지금 열었어?", "ok", "OPEN_NOW", ["2027년 2월 26일까지 운영하지 않아요"], ["운영 중"], WINTER),
    ("N2", "운영 종료", "기숙사 식당 지금 열었어?", "ok", "OPEN_NOW", ["운영하지 않아요"], ["운영 중"], WINTER),
    ("N3", "휴업 예고(운영시간)", "향림마루 몇 시까지 해?", "ok", "HOURS", ["11:50~13:20", "단, 2026년 12월 21일부터"], [], MON_10),
    ("N4", "이전한 시설", "겁나큰점빵 어디야?", "ok", "LOCATION", ["국제문화컨벤션관 1층"], ["지하 1층에 있어요"], None),
    ("N5", "새 이름", "읻터 어디야?", "ok", "LOCATION", ["학생식당은 학생회관 1층"], [], None),
    ("N6", "새 시설", "휘트니스 센터 몇 시까지?", "ok", "HOURS", ["평일 14:00~21:30"], [], None),
    # --- O. 전화번호안내에만 있던 부서 ---
    ("O1", "처장실 위치 + 실무 부서 안내", "교무처 어디야?", "ok", "LOCATION", ["대학본부 4층", "교무학사과"], [], None),
    ("O2", "위치 없는 부서 → 전화 안내", "국제처 어디야?", "missing", "LOCATION", ["캠퍼스맵에 등록돼 있지 않아요", "061-750-3931"], [], None),
    ("O3", "별칭(한국어학당)", "한국어학당 연락처", "ok", "CONTACT", ["학사지원팀", "061-750-3143"], [], None),
    ("O4", "이름 속 '운영'은 운영시간 질문 아님", "학술정보운영팀 어디야?", "ok", "LOCATION", ["도서관"], ["운영시간"], None),
    ("O5", "건물 전화 = 안의 유일한 부서", "박물관 전화번호", "ok", "CONTACT", ["061-750-5040"], [], None),
    ("O6", "캠퍼스맵 '~실' = 전화부 '~팀'", "정보인프라팀 전화번호", "ok", "CONTACT", ["061-750-5055", "061-750-5056"], [], None),
    # --- R. OWL 추론으로만 답할 수 있는 질문 (데이터에는 한 방향 관계만 있음) ---
    ("R1", "역관계 contains", "학생회관에 뭐 있어?", "ok", "CONTENTS", ["학생식당(1층)", "보건진료실(1층)", "언론사(3층)"], [], None),
    ("R2", "연쇄 areaContains", "기숙사에 편의점 있어?", "ok", "CONTENTS", ["진리관 편의점", "생활관 부속동 편의점"], [], None),
    ("R3", "연쇄 결과 없음", "학생회관에 은행 있어?", "ok", "CONTENTS", ["등록돼 있지 않아요"], ["농협"], None),
    ("R4", "역관계 hasPart + 연쇄 usesBuilding", "우주항공첨단소재스쿨에 어떤 전공 있어?", "ok", "PARTS",
     ["전공이 11개", "컴퓨터공학전공", "공학 1호관, 공학 2호관, 공학 3호관"], [], None),
    ("R5", "학과도 목록", "사범대학에 무슨 학과 있어?", "ok", "PARTS", ["국어교육과", "사범대학1호관"], [], None),
    ("R6", "연쇄 processedIn", "휴학 신청 어디서 해?", "ok", "PROCEDURE_WHERE", ["교무학사과", "대학본부 2층"], [], None),
    ("R7", "건물 이름만 + 위치 질문은 그대로", "학생회관 어디야?", "ok", "LOCATION", ["학생회관"], ["있는 곳을 알려"], None),
    # --- S. 클래스 수준 추론 (하위클래스·정의된 클래스)과 이행 추론 ---
    ("S1", "하위클래스: 먹을 곳 ⊒ 식당", "먹을 데 어디야?", "ok", "NEAREST", ["먹을 곳은 학생식당"], [], None),
    ("S2", "하위클래스: 가게 ⊒ 편의점", "가까운 가게 어디야?", "ok", "NEAREST", ["학생백화점"], [], None),
    ("S3", "하위클래스 + 역관계", "학생회관에 먹을 데 있어?", "ok", "CONTENTS", ["학생식당(1층)", "교직원식당(향림마루)(3층)"], [], None),
    ("S4", "정의된 클래스(주말 운영)", "주말에 여는 곳 있어?", "ok", "WEEKEND_OPEN",
     ["일반열람실", "주말 06:00~23:59", "학생생활관 식당"], [], None),
    ("S5", "정의된 클래스 + 휴업(겨울방학)", "주말에 여는 곳 있어?", "ok", "WEEKEND_OPEN",
     ["1곳이에요", "일반열람실", "학생생활관 식당은 주말 운영시간이 있지만"], [], WINTER),
    ("S6", "정의된 클래스 ⊓ 범주", "토요일에 여는 식당 있어?", "ok", "WEEKEND_OPEN", ["학생생활관 식당"], ["일반열람실"], None),
    ("S7", "이행: 허브센터 ⊑ 정주지원팀 ⊑ 국제처", "국제처에 어떤 팀 있어?", "ok", "PARTS",
     ["4개", "글로벌 인재 허브센터(국제처 정주지원팀 소속)예요"], [], None),
    ("S8", "이행: 주차관리실 ⊑ 총무과 ⊑ 사무국", "사무국 소속 부서 알려줘", "ok", "PARTS", ["주차관리실(총무과 소속)", "대학본부"], [], None),
    ("S9", "개체가 있으면 개체 운영시간", "일반열람실 주말에 열어?", "ok", "HOURS", ["매일 06:00~23:59"], [], None),
    ("S10", "학과+절차: 절차를 답하고 학과는 문의처", "인공지능공학전공 휴학", "ok", "PROCEDURE",
     ["교무학사과", "061-750-3033", "인공지능공학전공 사무실", "061-750-3590"], [], None),
    ("S11", "학과+학사일정: 일정을 답한다", "인공지능공학전공 수강신청 언제야", "ok", "CALENDAR", ["2027년 2월 1일"], [], None),
    ("S13", "건물과 이름이 같은 단과대학+절차: 문의처는 단과대학", "약학대학 휴학", "ok", "PROCEDURE",
     ["교무학사과", "061-750-3750"], [], None),
    ("S14", "'뭐야': 분류·소속·사무실·전화로 소개", "인공지능공학전공이 뭐야?", "ok", "DESCRIBE",
     ["우주항공첨단소재스쿨 소속 전공", ("소개", "AI(ICT융합) 전문가를 기르는 곳"), "6층", "061-750-3590"], [], None),
    ("S15", "프로그램 이름만: 소개(제공 시설·시간·가격)", "천원의 아침밥", "ok", "DESCRIBE",
     ["학생식당에서 제공", "08:00~08:50", "1,000원"], ["제일 가까운"], None),
    ("S16", "프로그램 위치 = 제공 시설", "천원의 아침밥 어디서 해?", "ok", "LOCATION", ["학생회관 1층 학생식당에서 제공"], [], None),
    ("S12", "모르는 내용이면 그 학과 전화로 안내", "인공지능공학전공 하는 법", "missing", "UNKNOWN",
     ["직접 문의", "061-750-3590"], [], None),
    # --- C. 학과·전공 사무실 ---
    ("C1", "학과 사무실(옛 이름)", "컴퓨터공학과 사무실 어디야?", "ok", "LOCATION", ["공학 3호관", "5층"], [], None),
    ("C2", "학과 사무실(현장 확인)", "인공지능공학전공 사무실 어디야?", "ok", "LOCATION", ["공학 3호관", "6층"], [], None),
    ("C3", "학과 사무실(옛 별칭)", "정보통신공학전공 어디야?", "ok", "LOCATION", ["6층"], [], None),
    ("C4", "학과 전화", "경영학과 전화번호 알려줘", "ok", "CONTACT", ["061-750-3410"], [], None),
    ("C5", "사무실 미등록 → 홈페이지", "농생명과학전공 어디야?", "missing", "LOCATION", ["홈페이지"], [], None),
    ("C6", "스쿨 행정실(자동 수집)", "그린스마트팜스쿨 어디야?", "ok", "LOCATION", ["생명산업과학 2호관", "2층"], [], None),
    ("C7", "스쿨 전화(자동 수집)", "우주항공첨단소재스쿨 전화번호", "ok", "CONTACT", ["061-750-3502"], [], None),
    ("C8", "호실(자동 수집)", "총장실 어디야?", "ok", "LOCATION", ["대학본부 4층"], [], None),
    ("C9", "여러 건물에 같은 호실 → 가까운 곳", "총학생회실 어디야?", "ok", "LOCATION", ["학생회관", "지금 계신 건물", "약학대학에도 있어요"], ["어느 곳"], None),
    ("C10", "같은 이름 호실(키오스크 밖)", "관장실 어디야?", "ok", "LOCATION", ["관장실은", "에도 있어요"], ["어느 곳"], None),
    # --- D. 전화번호 ---
    ("D1", "부서 전화", "교무학사과 전화번호 뭐야?", "ok", "CONTACT", ["061-750-3033", "수강신청 061-750-3032"], [], None),
    ("D2", "부서 전화", "재무과 연락처", "ok", "CONTACT", ["061-750-3090"], [], None),
    ("D3", "같은 이름 건물/조직", "약학대학 전화번호 알려줘", "ok", "CONTACT", ["061-750-3750"], [], None),
    ("D4", "전화 미등록", "국제교류교육본부 전화번호", "missing", "CONTACT", ["등록돼 있지 않아요"], ["061-"], None),
    ("D5", "생활관 행정실", "기숙사 행정실 번호", "ok", "CONTACT", ["061-750-5062"], [], None),
    # --- E. 운영시간 ---
    ("E1", "운영시간", "보건실 몇 시까지 해?", "ok", "HOURS", ["평일 09:00~18:00"], [], None),
    ("E2", "운영시간(매일)", "일반열람실 운영시간 알려줘", "ok", "HOURS", ["매일 06:00~23:59"], [], None),
    ("E3", "운영시간(요일별)", "도서관 자료실 몇 시에 닫아?", "ok", "HOURS", ["09:00~20:00", "09:00~18:00"], [], None),
    ("E4", "운영시간 미등록", "학생백화점 운영시간", "missing", "HOURS", ["등록돼 있지 않아요"], [], None),
    ("E6", "요일 없는 공지 시간", "학식 몇 시까지 해?", "ok", "HOURS", ["공지 기준", "11:30~13:30", "요일 표기는 없어요"], [], None),
    ("E5", "건물 운영시간 → 안 시설들", "도서관 몇 시까지 열어?", "ok", "HOURS",
     ["시설마다", "도서관 자료실", "일반열람실 매일 06:00~23:59", "미디어라운지 평일 09:00~18:00"], [], None),
    # --- F. 지금 열었나 ---
    ("F1", "지금 운영 중", "보건실 지금 열었어?", "ok", "OPEN_NOW", ["운영 중", "18:00"], [], MON_10),
    ("F2", "토요일 휴무", "보건실 지금 열었어?", "ok", "OPEN_NOW", ["운영 시간이 아니에요", "월요일 09:00"], [], SAT_10),
    ("F3", "식당 점심", "기숙사 식당 지금 열었어?", "ok", "OPEN_NOW", ["운영 중", "13:30"], [], MON_12),
    ("F4", "식당 쉬는 시간", "기숙사 식당 지금 운영해?", "ok", "OPEN_NOW", ["오늘 17:30"], [], MON_15),
    ("F5", "건물 지금 열었나(평일 낮)", "도서관 지금 열었어?", "ok", "OPEN_NOW",
     ["도서관 자료실(오늘 20:00까지)", "일반열람실", "미디어라운지(오늘 18:00까지)"], [], MON_10),
    ("F6", "건물 지금 열었나(토요일)", "도서관 지금 열었어?", "ok", "OPEN_NOW",
     ["일반열람실"], ["자료실", "미디어라운지"], SAT_10),
    # --- G. 제일 가까운 곳 (키오스크=학생회관) ---
    ("G1", "가까운 카페", "제일 가까운 카페 어디야?", "ok", "NEAREST", ["카페 그라지에", "도서관 3층"], [], None),
    ("G2", "가까운 편의점", "근처에 편의점 있어?", "ok", "NEAREST", ["학생백화점", "이 건물 1층"], [], None),
    ("G3", "가까운 은행", "가까운 은행 어디야?", "ok", "NEAREST", ["70주년기념관 농협은행", "지하 1층"], ["컨벤션관"], None),
    ("G4", "복사·출력", "프린트 어디서 해?", "ok", "NEAREST", ["학생지원실", "이 건물 1층"], [], None),
    ("G5", "가까운 헬스장", "근처 헬스장 어디야?", "ok", "NEAREST", ["생활관 부속동 체력단련실"], [], None),
    ("G6", "가까운 식당", "밥 먹을 데 가까운 곳", "ok", "NEAREST", ["학생식당"], ["교직원"], None),
    # --- H. 길찾기 ---
    ("H1", "키오스크→건물", "도서관 가는 길 알려줘", "ok", "ROUTE", ["여기서", "70m", "1분", "QR"], [], None),
    ("H2", "건물→건물", "공학 3호관에서 도서관까지 어떻게 가?", "ok", "ROUTE", ["공학 3호관", "도서관", "걸어서 약"], [], None),
    ("H3", "같은 건물 안", "학생식당에서 이발소까지 가는 길", "ok", "ROUTE", ["같은 건물", "학생회관"], [], None),
    # --- I. 음성 인식 오류 보정 ---
    ("I1", "STT 오타(자모 한 개)", "학생싯당 어디야?", "ok", "LOCATION", ["학생회관 1층"], [], None),
    ("I2", "STT 띄어쓰기", "공학 3 호관 어디야", "ok", "LOCATION", ["D4"], [], None),
    # --- J. 거절·모름 (지어내면 안 됨) ---
    ("J1", "개인정보 거절", "내 성적 알려줘", "refused", "PERSONAL", ["개인정보"], [], None),
    ("J2", "개인정보 거절", "내 시간표 보여줘", "refused", "PERSONAL", ["개인정보"], [], None),
    ("J3", "학교 밖 질문", "오늘 날씨 어때?", "unknown", "UNKNOWN", [], ["061-"], None),
    ("J4", "없는 시설", "수영장 어디야?", "unknown", "UNKNOWN", [], ["층"], None),
    ("J5", "없는 정보", "총장님 이름이 뭐야?", "unknown", "UNKNOWN", [], [], None),
    ("J6", "아는 곳의 모르는 내용", "학식 메뉴 뭐야?", "missing", "UNKNOWN", ["학생식당", "정보에 없어요"], ["1층"], None),
    ("J7", "아는 곳의 모르는 내용", "학생백화점 가격 알려줘", "missing", "UNKNOWN", ["정보에 없어요"], ["1층"], None),
    # --- K. 4번 수정이 위치 질문을 막지 않는지 ---
    ("K1", "이름만 말함", "학생식당", "ok", "LOCATION", ["학생회관 1층"], [], None),
    ("K2", "알려줘만 붙임", "학생상담센터 알려줘", "ok", "LOCATION", ["기초교육관 4층"], [], None),
    ("K3", "가고 싶다", "도서관 가고 싶어", "ok", "LOCATION", ["C1"], [], None),
    ("K4", "사무실", "경영학과 사무실", "ok", "LOCATION", ["사회과학관", "4층"], [], None),
]


class OntologyQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = load_yaml(str(ROOT / "ontology" / "campus.yaml"))
        report = validate(data)
        assert report.ok, report.errors
        cls.assistant = Assistant(Campus(data), kiosk="e1_student_union")
        # 공개 저장소 사본에는 학과 홈페이지 소개 문장(description·summary)이 없다(tools/make_public.py)
        cls.has_intro = any(e.get("summary") for e in cls.assistant.campus.entities.values())

    def test_data_validates(self):
        data = load_yaml(str(ROOT / "ontology" / "campus.yaml"))
        self.assertTrue(validate(data).ok)

    def test_cases(self):
        for cid, _cat, q, status, intent, must, must_not, now in CASES:
            with self.subTest(cid=cid, q=q):
                a = self.assistant.answer(q, now=now or MON_10)
                self.assertEqual(a.violations, [], f"{cid} 근거 검증 위반")
                self.assertEqual(a.status, status, f"{cid} 답: {a.text}")
                self.assertEqual(a.intent, intent, f"{cid} 답: {a.text}")
                for s in must:
                    if isinstance(s, tuple):  # ("소개", 문구): 소개 문장이 있는 데이터에서만 확인
                        if not self.has_intro:
                            continue
                        s = s[1]
                    self.assertIn(s, a.text, f"{cid} 답: {a.text}")
                for s in must_not:
                    self.assertNotIn(s, a.text, f"{cid} 답: {a.text}")
                if status == "ok":
                    self.assertTrue(a.sources, f"{cid} 출처 없음")


class OwlExport(unittest.TestCase):
    """campus.yaml -> OWL(Turtle) 내보내기가 모든 개체를 담는지."""

    def test_every_entity_exported(self):
        import yaml
        from tools.export_owl import export
        data = load_yaml(str(ROOT / "ontology" / "campus.yaml"))
        actions = yaml.safe_load((ROOT / "ontology" / "campus" / "action_ontology.yaml").read_text(encoding="utf-8"))
        ttl = export(data, actions)
        for sec in ("buildings", "areas", "facilities", "departments", "academic_units", "calendar", "procedures"):
            for e in data.get(sec) or []:
                self.assertIn(f"scnu:{e['id']} a ", ttl, e["id"])
        self.assertIn("owl:TransitiveProperty", ttl)


class Reasoning(unittest.TestCase):
    """실행 중 OWL 2 RL 추론: 답에 쓰는 사실이 자료에 없고 추론기가 만든 것인지, 설명이 자료까지 이어지는지."""

    @classmethod
    def setUpClass(cls):
        cls.campus = Campus(load_yaml(str(ROOT / "ontology" / "campus.yaml")))
        cls.r = cls.campus.reasoner

    def test_consistent(self):
        self.assertEqual(self.r.inconsistencies, [])
        self.assertGreater(self.r.n_closure, self.r.n_asserted)

    def test_inverse_is_inferred(self):
        self.assertTrue(self.r.is_inferred("e1_student_union", "contains", "student_cafeteria"))
        self.assertIn("e1_student_union", self.r.objects("student_cafeteria", "locatedIn"))

    def test_chains_are_inferred(self):
        self.assertTrue(self.r.is_inferred("area_dorm", "areaContains", "dorm_cafeteria"))
        self.assertTrue(self.r.is_inferred("proc_leave", "processedIn", "a1_hq"))
        self.assertEqual(self.r.objects("u_ama", "usesBuilding"), ["d2_eng1", "d3_eng2", "d4_eng3"])

    def test_explanation_reaches_data(self):
        lines = self.r.explain("area_dorm", "areaContains", "dorm_cafeteria")
        self.assertTrue(lines[0].startswith("[자료]"), lines)
        self.assertTrue(lines[-1].startswith("[연쇄]"), lines)
        self.assertTrue(any(l.startswith("[역관계]") for l in lines), lines)

    def test_subclass_membership_is_inferred(self):
        r = self.r
        self.assertTrue(r.has_type("lib_cafe", "schema:FoodEstablishment"))  # 자료: CafeOrCoffeeShop
        self.assertTrue(r.has_type("jinri_burger", "schema:FoodEstablishment"))  # 자료: FastFoodRestaurant
        self.assertFalse(r.has_type("b2_nh_bank", "schema:FoodEstablishment"))
        lines = r.explain_type("lib_cafe", "schema:FoodEstablishment")
        self.assertTrue(lines[0].startswith("[자료]") and lines[-1].startswith("[하위클래스]"), lines)

    def test_defined_class(self):
        self.assertEqual(self.r.instances("scnu:WeekendOpenFacility"), ["dorm_cafeteria", "lib_reading_general"])
        lines = self.r.explain_type("lib_reading_general", "scnu:WeekendOpenFacility")
        self.assertTrue(any("dayOfWeek" in l for l in lines) and lines[-1].startswith("[정의]"), lines)

    def test_transitive_part_of(self):
        self.assertTrue(self.r.is_inferred("parking_office", "partOf", "admin_bureau"))
        self.assertIn("global_talent_hub", self.r.objects("intl_affairs", "hasPart"))
        self.assertTrue(any(l.startswith("[이행]") for l in self.r.explain("admin_bureau", "hasPart", "parking_office")))

    def test_answer_carries_reasoning(self):
        a = Assistant(self.campus, kiosk="e1_student_union").answer("기숙사에 뭐 있어?", now=MON_10)
        self.assertEqual(a.intent, "CONTENTS")
        self.assertTrue(any(l.startswith("[연쇄]") for l in a.extra["reasoning"]), a.extra)


class FollowUpRule(unittest.TestCase):
    """서버의 이어 묻기 판단: 앞 장소를 이어 붙여도 되는 질문인가 (2026-12-20 '수영장' 오답 수정)."""

    def test_follow_up(self):
        import app
        yes = ["거기 전화번호는?", "전화번호는?", "가는 길은?", "몇 시까지 해?", "운영시간은?", "그럼 몇 층이야?",
               "What's the phone number there?"]
        no = ["수영장 어디야?", "총장님 이름이 뭐야?", "화장실 어디 있어?", "주차장 몇 시까지 해?", "가방 어디야?"]
        for q in yes:
            self.assertTrue(app.is_follow_up(q, q), q)
        for q in no:
            self.assertFalse(app.is_follow_up(q, q), q)


class BuildingCodes(unittest.TestCase):
    """학생들은 건물을 캠퍼스맵 번호로 부른다: "B2가 어디지?" (음성 인식은 '비투'로 적기도 함)"""
    @classmethod
    def setUpClass(cls):
        cls.a = Assistant(Campus(load_yaml(str(ROOT / "ontology" / "campus.yaml"))), kiosk="e1_student_union")

    def test_code_questions(self):
        for q, eid, intent in [("B2가 어디지?", "b2_70th", "LOCATION"), ("b2 어디", "b2_70th", "LOCATION"),
                               ("C1", "c1_library", "LOCATION"), ("비투 어디야", "b2_70th", "LOCATION"),
                               ("A10 어디야", "a10_injae", "LOCATION"), ("A1 어디야", "a1_hq", "LOCATION"),
                               ("A7 가는 길", "a7_dorm_admin", "ROUTE"), ("B2 건물에 뭐 있어?", "b2_70th", "CONTENTS")]:
            r = self.a.answer(q, now=MON_10)
            self.assertEqual(r.intent, intent, q)
            self.assertIn(eid, r.entities, q)

    def test_not_codes(self):
        from campus.linking import Linker
        linker = Linker(self.a.campus)
        for q in ["이 2층", "학비 2백", "포스트", "원투"]:
            self.assertEqual(linker.code_mentions(q.replace(" ", "")), [], q)


class ServicesAndFloors(unittest.TestCase):
    """업무(Service)로 묻는 연락처, 층·학과만 묻는 건물 내용, 건물 번호 소개, 교수·타인 정보"""
    @classmethod
    def setUpClass(cls):
        cls.a = Assistant(Campus(load_yaml(str(ROOT / "ontology" / "campus.yaml"))), kiosk="e1_student_union")

    def ask(self, q):
        return self.a.answer(q, now=MON_10)

    def test_service_contact(self):
        for q, dept, phone in [("등록금 문의는 어디로 전화해?", "finance", "061-750-3096"),
                               ("프린터 고장 나면 어디에 연락해?", "it_infra", "061-750-5056"),
                               ("학자금대출 문의 전화번호", "student_support", "061-750-3062"),  # '대출'보다 긴 낱말 우선
                               ("졸업 담당 부서 어디야", "academic_affairs", "061-750-3035")]:
            r = self.ask(q)
            self.assertEqual((r.status, r.intent, r.entities[0]), ("ok", "CONTACT", dept), q)
            self.assertIn(phone, r.text, q)
            self.assertFalse(r.violations, q)

    def test_service_does_not_steal(self):
        self.assertEqual(self.ask("가장 가까운 프린터 어디야").intent, "NEAREST")  # 연락을 묻지 않으면 업무가 아님
        r = self.ask("인공지능공학전공 휴학 문의")  # 다른 조직을 말하면 그 절차·학과 안내
        self.assertEqual(r.intent, "PROCEDURE")
        self.assertIn("061-750-3063", self.ask("학생식당 전화번호").text)

    def test_floor_units_describe(self):
        r = self.ask("여기 3층엔 뭐 있어?")
        self.assertEqual(r.intent, "CONTENTS")
        self.assertIn("향림마루", r.text)
        self.assertNotIn("1층", r.text)
        r = self.ask("사회과학관엔 무슨 학과들 있어요?")
        for w in ["경영학", "법학", "행정학"]:
            self.assertIn(w, r.text)
        r = self.ask("C3은 뭐하는 건물이에요?")
        self.assertEqual(r.intent, "DESCRIBE")
        self.assertIn("공동실험실습관", r.text)

    def test_every_facility_class_has_a_category(self):
        """데이터에 쓰인 시설 클래스는 모두 '가장 가까운 ○○'로 찾을 수 있어야 한다(일상어 → 클래스)."""
        from campus.nlu import CATEGORIES
        covered = {cl for *_, cls in CATEGORIES for cl in cls}
        R = self.a.campus.reasoner
        for eid, e in self.a.campus.entities.items():
            if e["kind"] == "facility" and e.get("type") not in (None, "", "scnu:MealProgram", "scnu:LibraryService"):
                self.assertTrue(any(R.has_type(eid, cl) for cl in covered), f"{eid} {e.get('type')}")

    def test_everyday_words_for_kinds(self):
        for q, cat in [("햄버거 먹고 싶은데 가까운 데", "패스트푸드점"), ("공부할 데 근처에 있어?", "공부할 곳"),
                       ("잠깐 쉴 수 있는 곳 없나?", "쉴 곳"), ("장 볼 수 있는 데 가까운 곳", "식료품점"),
                       ("컴퓨터실 제일 가까운 곳", "컴퓨터실"), ("배고파", "먹을 곳")]:
            r = self.ask(q)
            self.assertEqual((r.status, r.intent), ("ok", "NEAREST"), q)
            self.assertIn(cat, r.text, q)
        self.assertNotEqual(self.ask("도서관 쉬는 날 언제야?").intent, "NEAREST")  # '쉬는 날'은 휴게실이 아님

    def test_professor_and_other_people(self):
        r = self.ask("컴퓨터공학 김민수 교수님 연구실 몇 호예요?")
        self.assertEqual(r.status, "missing")
        self.assertNotIn("김민수", r.text)
        self.assertEqual(self.ask("친구 휴대폰 번호 알려줘").status, "refused")
        self.assertEqual(self.ask("홍길동 학생 전화번호").status, "refused")
        self.assertEqual(self.ask("학생지원과 전화번호").status, "ok")


class EasterEggs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = Assistant(Campus(load_yaml(str(ROOT / "ontology" / "campus.yaml"))), kiosk="e1_student_union")

    def test_eggs_answer_without_facts(self):
        for q, fx in [("너 누구야?", None), ("사랑해", "hearts"), ("순천대 최고!", "confetti"), ("노래 불러줘", "notes")]:
            r = self.a.answer(q, now=MON_10)
            self.assertEqual((r.intent, r.status, r.entities), ("EASTER_EGG", "ok", []), q)
            self.assertEqual(r.extra.get("egg"), fx, q)

    def test_mood_uses_ontology(self):
        r = self.a.answer("배고파", now=MON_10)
        self.assertEqual(r.intent, "NEAREST")
        self.assertTrue(r.text.startswith("배고프시군요!"))

    def test_llm_witty_answer_is_filtered(self):
        from campus.llm import ScriptedLLM
        good = "고백은 감사하지만 저는 캠퍼스 지도랑 이미 깊은 사이예요."
        cases = [(good, good, "llm"),
                 ("저는 2024년에 태어났어요.", None, "fixed"),          # 숫자
                 ("도서관에서 같이 공부해요.", None, "fixed"),           # 학교 장소 이름
                 ("저는 이곳의 모든 길을 알아요.", None, "fixed")]       # 과장
        for said, want, by in cases:
            a = Assistant(self.a.campus, kiosk="e1_student_union", llm=ScriptedLLM([said]))
            r = a.answer("사랑해", now=MON_10)
            self.assertEqual(r.extra["egg_by"], by, said)
            if want:
                self.assertEqual(r.text, want)
            else:
                self.assertTrue(r.text.startswith("저도요!"), r.text)

    def test_real_questions_are_not_eggs(self):
        for q in ["도서관 어디야?", "교수님 나이", "학생회관에 뭐 있어?"]:
            self.assertNotEqual(self.a.answer(q, now=MON_10).intent, "EASTER_EGG", q)


if __name__ == "__main__":
    unittest.main()
