# 국립순천대 캠퍼스 안내 키오스크: 온톨로지 기반 음성 도우미

> 온톨로지·시맨틱 웹 수업 과제로 만든 **비공식** 프로젝트입니다. 국립순천대학교 공식 서비스가 아닙니다.

캠퍼스 안내라는 작은 도메인을 **OWL 2 온톨로지**로 만들고, 그 위에 음성으로 묻고 답하는 키오스크를 올렸다. "B2가 어디지?", "기숙사에 편의점 있어?", "등록금 문의 어디로 전화해?"처럼 말로 물으면 위치·층·전화·운영시간·담당 부서를 답하고, 지도와 휴대폰 길찾기 QR을 보여 준다.

![키오스크 화면과 추론 과정](docs/screenshot.jpg)

**핵심**
- **사실은 온톨로지에서:** 건물·시설·부서·학과·업무·학사일정을 클래스와 관계로 정리했다. 모든 값에 학교 홈페이지 출처가 붙어 있다.
- **추론:** 서버가 켜질 때 OWL 2 RL 추론기가 역관계·연쇄·이행 공리와 정의된 클래스로 데이터에 적지 않은 사실을 만든다("기숙사에 편의점 있어?"는 추론된 사실로만 답할 수 있다). 추론 과정은 화면 오른쪽에 보인다.
- **역할 분담:** AI(LLM)는 질문을 이해하고, 긴 규정 설명은 학교 문서 검색(RAG)이 맡는다. 어느 문서를 찾을지는 온톨로지가 정한다.
- **지어내지 않음:** 답에 나온 전화·시각·층·이름이 근거 데이터에 없으면 답하지 않는다. 문서 답은 근거 문장과 숫자가 원문에 있어야 한다.
- **표준:** 온톨로지를 Turtle(OWL) 파일로 내보내고, SPARQL로 직접 물을 수 있다(`/sparql`).

**결과:** 같은 질문 111개에서 AI 챗봇만 쓰면 정답 5%, 이 키오스크는 100%. 만들 때 보지 않은 새 질문 180개(3세트)에서는 정답 약 80%였고, 지어낸 전화·시각·층은 한 번도 없었다. 설계와 평가는 **[ONTOLOGY.md](ONTOLOGY.md)**에 정리했다.

**데이터와 저작권**
- 사실 정보는 2026년 12월 국립순천대학교 홈페이지(scnu.ac.kr)에서 옮겼다. 그 뒤 바뀌었을 수 있으니 정확한 정보는 학교 홈페이지에서 확인한다.
- 공개 저장소에는 학교 홈페이지 글을 그대로 옮긴 것(학사안내 본문, 학과 소개 문장)과 휴대폰 번호를 넣지 않았다([tools/make_public.py](tools/make_public.py)). 문서 답까지 쓰려면 `python -m tools.crawl_docs`로 직접 받는다. 받지 않아도 온톨로지 답은 그대로 동작한다.

## 무엇을 답하나

| 질문 예 | 의도 | 답의 출처 |
| --- | --- | --- |
| "학생싯당 어디야?" (음성 인식 오타) | 위치 | `locatedIn`, `floor` + 자모 단위 오타 보정 |
| "보건진료실 지금 열었어?" | 지금 운영 중인가 | 운영시간(schema.org) + 휴업 기간 + 현재 시각 |
| "국제처 전화번호" | 연락처 | `schema:telephone` |
| "도서관 가는 길" | 길찾기 | 건물 좌표 → 도보 추정, 지도·카카오맵 QR |
| "제일 가까운 카페" | 가장 가까운 곳 | 키오스크 건물 기준 거리 |
| "휴학 어떻게 해?" / "수강신청 언제야?" | 절차 / 학사일정 | `Procedure`, `CalendarEvent` |
| "인공지능공학전공 휴학" | 절차 + 학과 문의처 | 절차를 답하고 함께 말한 학과 사무실·전화를 덧붙임 |
| "인공지능공학전공이 뭐야?", "천원의 아침밥" | 소개 | 클래스(전공·식사 지원 프로그램), `partOf`, `servedAt`, 위치, 운영시간, 가격, 전화 |
| "학생회관에 뭐 있어?" | 안에 있는 곳 | **추론**: `contains` = `locatedIn`의 역관계 |
| "기숙사에 편의점 있어?" | 안에 있는 곳 | **추론**: `areaContains` = `hasMember ∘ contains` |
| "우주항공첨단소재스쿨에 어떤 전공 있어?" | 소속 학과·전공 | **추론**: `hasPart`(역관계), `usesBuilding` = `hasPart ∘ locatedIn` |
| "사무국 소속 부서 알려줘" | 소속 부서 | **추론**: `partOf` 이행(주차관리실 → 총무과 → 사무국) |
| "먹을 데 어디야?", "가까운 가게" | 가장 가까운 곳 | **추론**: 하위클래스(`Restaurant`·`CafeOrCoffeeShop` ⊑ `schema:FoodEstablishment`) |
| "주말에 여는 곳 있어?" | 주말에 여는 곳 | **추론**: 정의된 클래스 `WeekendOpenFacility`(운영시간으로 자동 분류) + 휴업 기간 |
| "내 성적 알려줘" | 개인정보 | 행동 온톨로지: `HUMAN_ONLY` → 거절 |

영어 모드(`/?lang=en`)는 질문을 한국어로 옮겨 같은 온톨로지에 묻는다. 답을 영어로 옮길 때는 개체의 영어 이름(`rdfs:label @en`)을 번역 지시에 넣는다.

## 구조

```
마이크 → VAD(Silero) → STT(faster-whisper) → 질문 텍스트
  → 온톨로지 엔진 (ontology/campus/)
      ① 개체 연결 ② 의도 분류 ③ 권한 확인(행동 온톨로지)
      ④ 추론된 닫힘에서 조회 ⑤ 답변 문장 ⑥ 근거 검증
  → 모르는 질문만 로컬 LLM (LM Studio)
  → TTS(Supertonic 3) → 스피커 + 화면(말풍선 답, 지도·QR 팝업, 추론 과정)
```

| 경로 | 내용 |
| --- | --- |
| [ontology/campus.yaml](ontology/campus.yaml) | 데이터 원본(ABox). 항목마다 학교 홈페이지 출처를 단다 |
| [ontology/campus/owl.py](ontology/campus/owl.py) | YAML → OWL 2 (TBox: 클래스 47, 객체 속성 27, 데이터 속성 18. schema.org 시설 종류 계층 재사용) |
| [ontology/campus/reasoner.py](ontology/campus/reasoner.py) | 실행 중 OWL 2 RL 추론, 추론 과정 설명, 일관성 검사 |
| [ontology/campus/](ontology/campus/) | 개체 연결(`linking`), 의도(`nlu`), 권한(`policy`), 답변(`answer`), 근거 검증(`verify`) |
| [ontology/campus/action_ontology.yaml](ontology/campus/action_ontology.yaml) | 행동(권한) 온톨로지 |
| [ontology/campus.ttl](ontology/campus.ttl) | OWL 파일(Protégé 등 외부 도구용). `tools/export_owl.py`로 만든다 |
| [tools/crawl_scnu.py](tools/crawl_scnu.py) | 학교 홈페이지 수집(캠퍼스맵·전화번호안내·학사일정)과 `campus.yaml` 비교 보고서 |
| [tools/crawl_docs.py](tools/crawl_docs.py) | RAG 문서 수집: 학사안내 51쪽 → `ontology/docs/`, `ontology/documents.yaml`(온톨로지 연결 about·publishedBy) |
| [ontology/campus/rag.py](ontology/campus/rag.py) | RAG: 온톨로지가 정한 범위에서 BM25+임베딩 검색 → LLM 답 → 근거 문장·숫자 대조 |
| [tools/compare_llm.py](tools/compare_llm.py) | 비교 실험: LLM만 vs 온톨로지 |
| [tools/make_public.py](tools/make_public.py) | 공개 저장소용 사본 만들기(학교 원문·소개 문장·휴대폰 번호 제외) |
| [tools/heldout_eval.py](tools/heldout_eval.py) | 처음 보는 질문 평가: 개발에 쓰지 않은 질문 세트(eval/heldout*_questions.json)로 질문 이해 방식 3가지 비교 |
| [app.py](app.py), [web/](web/) | FastAPI·WebSocket 서버, 키오스크 화면, SPARQL 창구(`/sparql`, [web/sparql.html](web/sparql.html)) |
| [tests/](tests/) | 검증 문항과 추론 테스트, 화면 재생 테스트 |

## 실행

준비물: Windows, Python 3.11, 마이크·스피커, [LM Studio](https://lmstudio.ai/)(로컬 채팅 모델을 로드하고 Developer 탭에서 서버를 켬, 기본 `http://127.0.0.1:1234/v1`). 처음 실행할 때 STT·TTS 모델을 내려받으므로 인터넷이 필요하다. 그 뒤로는 모두 로컬에서 동작한다.

```powershell
py -3.11 -m venv .venv
$env:PYTHONUTF8 = "1"        # requirements.txt 의 한글 주석 때문에 필요(cp949 오류 방지)
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tools.crawl_docs   # (선택) 문서 검색용 학사안내 본문 받기
.\.venv\Scripts\python.exe launch_laptop.py
```

`launch_laptop.py`는 LM Studio의 모델 목록을 보여 주고 고르게 한다. 바로 지정하려면 `$env:LM_STUDIO_MODEL_ID = "school-helper"`를 설정한다. 서버가 뜨면 콘솔에 `[ontology] OWL 2 RL 추론: 자료 4347 트리플 → 추론 후 9893 트리플`이 찍힌다. 그다음 브라우저에서 <http://127.0.0.1:8000>을 열고 **대화 시작**을 누른다.

- 오른쪽 칸은 발표용이다. 의도, 연결된 개체, OWL 추론 과정, 근거 검증 결과, 출처를 보여 준다. 실제 키오스크에서는 주소 뒤에 `?kiosk=1`을 붙여 숨긴다.
- 화면 아래 입력창에 글자로 물어도 된다.
- <http://127.0.0.1:8000/sparql>은 같은 온톨로지에 SPARQL로 묻는 화면이다(읽기 전용, 기본은 추론 후 그래프). 프로그램에서는 SPARQL 1.1 Protocol로 `GET /sparql?query=...` 또는 `POST /sparql`(`application/sparql-query`)을 쓴다. 온톨로지 파일은 `GET /ontology.ttl`(추론 후 그래프는 `?inferred=true`)로 받는다.

| 환경 변수 | 기본값 | 뜻 |
| --- | --- | --- |
| `LM_STUDIO_MODEL_ID` | (실행 시 선택) | 쓸 LLM |
| `LM_STUDIO_BASE_URL` | `http://127.0.0.1:1234/v1` | LM Studio 주소 |
| `KIOSK_BUILDING` | `e1_student_union` | 키오스크가 놓인 건물(거리·길찾기 기준) |
| `ONTOLOGY_MODE` | `direct` | `off`면 온톨로지를 끄고 LLM만 씀(비교 시연용) |
| `RAG_MODE` | `on` | 온톨로지에 없는 긴 설명을 학사안내 문서에서 찾아 답함(범위는 온톨로지 추론). `off`면 끔 |
| `NLU_MODE` | `llm` | 질문 이해. `llm`이면 LM Studio 모델이 의도와 이름을 뽑고 온톨로지가 확인한다(안 맞으면 규칙 파서로). `rule`이면 규칙 파서만 |
| `CAMPUS_DATA` | `ontology/campus.yaml` | 데이터 파일 |

음성은 Silero VAD(말 끝 감지) → faster-whisper(STT) → Supertonic 3(TTS)로 처리한다. 처음 실행할 때 모델을 `.cache/`와 `models/`에 내려받는다. 마이크 감도는 <http://127.0.0.1:8000/calibrate>에서 맞춘다.

## 시험과 실험

```powershell
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v   # 검증 문항 111개 + 추론·OWL·이어 묻기 + RAG 경계 + 업무 연락처·층별 목록 + 이스터에그 테스트
node tests/test_playback.cjs
node tests/test_calibration.cjs
.\.venv\Scripts\python.exe -m tools.crawl_docs              # RAG 문서 다시 받기(학사안내)
.\.venv\Scripts\python.exe -m tools.compare_llm               # 비교 실험(LM Studio 필요) → eval/compare_llm.md
.\.venv\Scripts\python.exe -m tools.heldout_eval --set 2   # 처음 보는 질문 평가(LM Studio 필요) → eval/heldout2.md
```

질문 이해를 LLM이 맡을 때(`NLU_MODE=llm`, 모델 school-helper)도 같은 111문항에서 110개가 통과했다(103문항 중 100문항을 LLM이 판단, 3문항은 규칙 파서로 되돌아감). 남은 1개 "도서관 가고 싶어"는 LLM이 길찾기로 이해해 걸어서 1분·QR 안내를 한 경우다. 규칙 파서가 놓친 표현("어떤 걸 배우는 곳이야", "통화하고 싶어", "문 닫았어?", "밑에 어떤 과들이 있어")도 LLM 파서는 맞게 이해한다.

검증 문항([tests/test_ontology_qa.py](tests/test_ontology_qa.py))의 기대값은 엔진 출력을 복사하지 않았다. YAML과 건물 좌표에서 손으로 계산했다. 비교 실험 결과는 [eval/compare_llm.md](eval/compare_llm.md), 처음 보는 질문 평가는 [eval/heldout2.md](eval/heldout2.md)에 있고, 둘 다 [ONTOLOGY.md](ONTOLOGY.md) 6장에 정리했다.

## 데이터를 고칠 때

1. `ontology/campus.yaml`을 고친다. 출처(`source`)를 반드시 단다. 확인하지 못한 값은 넣지 않는다.
2. `.\.venv\Scripts\python.exe -m tools.crawl_scnu`로 홈페이지와 다른 점을 확인한다. 보고서는 `ontology/crawl/REPORT.md`에 생긴다.
3. 테스트를 돌린다. 데이터 검증, 서로소 공리 일관성 검사, 문항 검증이 함께 돈다.
4. `.\.venv\Scripts\python.exe -m tools.export_owl`로 `campus.ttl`을 다시 만든다.

서버는 시작할 때 `campus.yaml` 검증과 OWL 일관성 검사를 한다. 하나라도 실패하면 뜨지 않는다.

## 한계

- **데이터:** 캠퍼스맵·전화번호안내·학사일정·공지(2026-12 확인) 기준이다.
  - 운영시간과 부서 위치는 바뀔 수 있다.
  - 위치를 찾지 못한 부서 29곳은 위치를 비우고 전화로만 안내한다.
  - 현장 확인이 필요한 항목이 남아 있다. 예: 대학본부 5층 '교무과', 이름이 달라 추정한 학과 사무실(`officeMatch: guess`).
  - 학사일정은 2027학년도 1학기까지만 들어 있다.
- **추론 범위:** 추론기는 OWL 2 RL이다. 역관계·연쇄·이행·하위클래스·서로소까지 다룬다.
  - "21시 넘어서 여는 곳" 같은 수치 비교 규칙은 OWL 2 RL로 표현할 수 없어 Python 코드가 계산한다.
  - 운영시간·"지금 열었나"도 Python 코드가 계산한다.
- **분류 근거:** 시설 종류(`type`)는 이름으로 종류가 분명한 것만 사람이 붙였다. "위치가 없는 부서"처럼 무엇이 없다는 걸 조건으로 쓰는 분류는 OWL의 열린 세계 가정 때문에 추론으로 할 수 없다.
- **질문 이해:** LLM이 하고 온톨로지가 확인한다(`NLU_MODE=llm`). 작은 로컬 모델이라 같은 질문을 다르게 볼 때가 있다.
- **교통:** 통학버스·시내버스는 아직 넣지 않았다.
- **RAG:** 학사안내 51쪽만 들어 있다. 학칙 원문·공지 게시판·학과별 교육과정은 아직 없다.
