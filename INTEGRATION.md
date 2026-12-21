# 화면 + 온톨로지 연결 (2026-12-20)

팀의 STT → LLM → TTS 흐름은 그대로 두고, 두 가지를 붙였습니다.

## 1. 학교 정보 = 온톨로지 (`ontology/`)
- `ontology/campus/` : campus_assistant 엔진(개체 연결·의도·온톨로지 추론·근거 검증 G1~G3·행동 권한).
- `ontology/campus.yaml` : 국립순천대 데이터 (건물 49·시설 46·부서 23·학과/전공/스쿨 68, 캠퍼스맵 좌표).
- 대화 한 턴: STT 문장 → **온톨로지** → 답이 있으면 근거 검증을 통과한 그 문장을 그대로 TTS로 읽음.
  온톨로지가 모르는 질문(status `unknown`)만 LM Studio LLM으로 넘깁니다. LLM이 꺼져 있으면 "모른다" 안내를 읽습니다.
- 엔진에 더한 것: 키오스크 위치 기준 길찾기(좌표로 거리·도보 추정), "제일 가까운 카페/식당/편의점/은행/복사실…",
  학과·전공 사무실 위치·전화, 행동 `find_nearest`(AUTO). 원래 테스트 76개는 그대로 통과.
- 서버 → 화면 새 이벤트 `ontology.result` : `{status, intent, entities, names, kinds, sources, violations, extra.route}`.

환경 변수
| 이름 | 기본값 | 뜻 |
|---|---|---|
| `KIOSK_BUILDING` | `e1_student_union` | 키오스크가 놓인 건물 id (campus.yaml 의 buildings id) |
| `ONTOLOGY_MODE` | `direct` | `off` 면 온톨로지를 건너뛰고 전부 LLM |
| `CAMPUS_DATA` | `ontology/campus.yaml` | 학교 데이터 파일 |

## 2. 화면 (`web/kiosk.html`, `kiosk.js`, `kiosk.css`, `pixel-robot.js`)
- `/` 가 세로 키오스크 화면, 원래 화면은 `/basic`.
- 음성 부분(마이크·VAD·끼어들기·재생 큐)은 팀의 `app.js` 로직을 그대로 옮겼고, 상태를 픽셀 로봇에 연결:
  listening·user_speaking → 듣기, thinking → 생각, assistant_speaking → 말하기.
- 버튼·글자 질문: 새 제어 메시지 `{"type":"text.question","text":"..."}` (STT 만 건너뛰고 같은 턴 흐름). 마이크 없이도 동작.
- 길찾기·가까운 곳 답에는 지도(49개 건물 좌표)와 카카오맵 도보 길찾기 QR이 나옴. QR 라이브러리는 `web/vendor/qrcode.js`(MIT)라 인터넷 없이 동작.
- 오른쪽 "온톨로지가 이렇게 답했어요"는 발표용. 실제 키오스크에선 `/?kiosk=1`.
- 행사·공지, 방문객, 재학생 메뉴는 아직 "준비 중" 안내만 있음(공지 크롤링·RAG 연결 전).

## 확인한 것 / 못 한 것
- 확인: 음성 모델을 가짜로 바꾼 상태에서 서버 WebSocket 흐름(글자 질문 → 온톨로지 → 음성 조각 → 재생 완료 → 다시 듣기), 브라우저 화면(지도·QR·추론 칸), 팀 테스트(`tests/` 파이썬 7개, node 2개) 통과.
- 못 함: 실제 마이크·faster-whisper·Supertonic·LM Studio 로 말로 묻는 시험. 노트북에서 `launch_laptop.py` 로 한 번 확인해 주세요.
