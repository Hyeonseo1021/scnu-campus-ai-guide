# 음성 부분 설정과 현장 시험 (STT·VAD·TTS)

시작 버튼을 누른 뒤 말하면 Silero VAD가 발화 종료를 감지하고, faster-whisper가 한국어 문장을 인식합니다. FastAPI가 LM Studio의 로컬 LLM에 질문을 보내고, 완성된 문장부터 Supertonic 3로 음성을 만듭니다. 브라우저는 음성 조각을 순서대로 재생한 뒤 도우미를 경청 자세로 돌립니다.

## 준비

- Python 3.11, 마이크·스피커, LM Studio와 로컬 채팅 모델
- 모델 파일을 처음 내려받을 때는 인터넷이 필요합니다. 이후 음성·질문·답변은 로컬에서 처리합니다.
- 첫 실행에서는 STT와 TTS 모델을 내려받습니다. 모델은 프로젝트의 `.cache/`와 `models/`에 저장됩니다.

Windows PowerShell에서:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

macOS·Linux 설치 명령과 노트북 이전 방법은 [노트북 설치 안내](LAPTOP_SETUP.md)를 참고하세요.

MeloTTS를 처음 시험했지만 Windows 환경에서 한국어 실행 전 다른 언어의 토크나이저까지 불러오는 문제가 있어, 시제품은 [Supertonic 3](https://huggingface.co/Supertone/supertonic-3)를 사용합니다. 모델 가중치는 이 저장소에 포함하지 않습니다. 가중치를 내려받거나 배포할 때는 모델의 [OpenRAIL-M 사용 조건](https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE)을 확인하세요.

LM Studio에서 로컬 채팅 모델을 내려받아 로드하고 Developer 탭에서 서버를 켭니다. 기본 주소는 `http://127.0.0.1:1234/v1`입니다.

```powershell
.\.venv\Scripts\python.exe launch_laptop.py
```

목록에서 채팅 모델을 선택한 뒤 브라우저에서 [http://127.0.0.1:8000](http://127.0.0.1:8000)을 열고 **대화 시작**을 누릅니다. [상태 확인](http://127.0.0.1:8000/health)에서 `vad`, `stt`, `tts`가 모두 `true`인지 확인할 수 있습니다. 다른 서버 주소를 쓰면 `LM_STUDIO_BASE_URL`을, 모델을 지정하려면 `LM_STUDIO_MODEL_ID`를 설정합니다.

서버는 시작할 때 STT·TTS 모델을 미리 로드합니다. LLM 답변의 출력 한도는 `LLM_MAX_TOKENS`로 조정하며 기본값은 `512`입니다. 모델이 내부 추론만 출력하고 한도에 도달하면 한 번 더 넉넉한 한도로 재시도합니다. 답변 음성의 속도를 실험하려면 `TTS_STEPS`를 설정할 수 있습니다. 기본값은 `8`이며 낮추면 합성은 빨라질 수 있지만 음질을 직접 비교해야 합니다.

## 응답 시간 확인

한 턴이 끝나면 서버 콘솔에 `turn_metrics` JSON이 기록됩니다. 값은 발화 종료부터 지난 밀리초입니다. `stt_done_ms`, `llm_first_token_ms`, `llm_first_sentence_ms`, `llm_done_ms`, `first_audio_ready_ms`, `playback_started_ms`, `playback_done_ms`로 단계를 비교할 수 있습니다. `tts_chunk_ms`에는 각 문장의 합성 시간이 기록됩니다. 음성·질문 원문은 로그에 남기지 않습니다.

서버를 실행한 터미널에서 새 측정값을 볼 수 있습니다.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/test_playback.cjs
node tests/test_calibration.cjs
```

## 첫 버전 범위

- STT 모델은 기본적으로 `small`을 CPU `int8`로 사용합니다. 첫 인식 때 다운로드되므로 시간이 걸릴 수 있습니다. 환경 변수 `STT_MODEL_SIZE`, `STT_DEVICE`, `STT_COMPUTE_TYPE`로 변경할 수 있습니다.
- TTS는 Supertonic 3의 한국어 음성을 사용합니다. 기본 목소리는 `M1`이며 `TTS_VOICE`로 바꿀 수 있습니다.
- 완성된 문장을 순서대로 합성·재생합니다. 긴 답변에서 첫 음성까지의 시간을 줄이는 구조이며, 효과는 LLM 생성 속도와 문장 길이에 따라 달라집니다.
- 답변 재생 중 새 발화가 감지되면 기존 음성을 중지하고 새 질문을 받습니다. 브라우저가 에코 제거 적용을 확인하지 못하면 답변 중 마이크 전송을 꺼 끼어들기를 비활성화합니다. 에코 제거가 적용돼도 실제 마이크·스피커 배치에서 오인식 여부를 확인해야 합니다.
- 끼어들기에는 VAD 기준 `BARGE_IN_VAD_THRESHOLD=0.7`, 입력 음량 기준 `BARGE_IN_MIN_RMS=0.012`, 확인 프레임 수 `BARGE_IN_CONFIRM_FRAMES=6`을 사용합니다. 16 kHz에서 6프레임은 약 192 ms입니다. 장치 시험 뒤 환경 변수로 조절할 수 있습니다.
- 중단한 답변의 늦은 자막·음성은 턴 ID로 무시합니다. 재생을 끝까지 마친 답변만 대화 기록에 남깁니다.
- 학교 자료 검색은 아직 연결하지 않았습니다. 확인되지 않은 학교 정보는 답을 지어내지 않도록 안내합니다.
- 화면 도우미는 동작을 확인하기 위한 CSS 시제품입니다. 최종 아바타 디자인과 교체할 수 있습니다.
- 브라우저 화면과 모든 엔진은 같은 PC에서 `localhost`로 연결합니다.

## 주변 대화 억제

시작 버튼으로 열린 세션에서 VAD가 말소리를 감지해도 바로 질문으로 넘기지 않습니다. 입력 음성의 RMS가 기본 `0.012` 이상인 512샘플 프레임이 연속 4개(약 128 ms) 들어와야 발화를 시작합니다. `NEAR_SPEECH_MIN_RMS`, `NEAR_SPEECH_CONFIRM_FRAMES`로 조절할 수 있습니다. 브라우저는 가까운 사람과 먼 사람의 음량 차이를 유지하도록 자동 음량 조절을 끄도록 요청합니다. 브라우저나 장치가 이 요청을 적용하지 않을 수도 있습니다. 경청 상태에서 60초 동안 질문이 없으면 세션을 종료합니다.

이 기준은 조용한 사용자 발화도 거를 수 있고, 마이크 가까이 있는 다른 사람의 말을 구분하지는 못합니다. 화면 앞 30~50 cm 사용을 전제로 실제 설치 장소에서 사용자의 말과 주변 대화를 비교해 수치를 조정하고, 키오스크 전면을 향한 지향성 마이크를 사용해야 합니다.

감도를 측정하려면 일반 대화 화면에서 **대화 종료**를 누르고 [마이크 감도 보정 페이지](http://127.0.0.1:8000/calibrate)를 엽니다. 가까운 사용자와 먼 사람의 말을 각각 2~3회씩 측정하면 현재 기준 통과 여부와 추천 RMS 기준이 표시됩니다. 이 페이지는 대화 음성·텍스트를 저장하거나 서버에 보내지 않습니다. 가까운 말과 먼 말의 음량이 겹치면 숫자만 조정하지 말고 마이크 위치·방향을 먼저 바꿔야 합니다.

끼어들기 현장 시험은 답변이 길게 나오는 질문을 한 뒤, 도우미가 말하는 중 새 질문을 말해 확인합니다. 기존 음성이 즉시 멈추고 새 질문 자막·답변으로 바뀌어야 합니다. 이어서 아무 말도 하지 않고 답변을 끝까지 들어, 스피커 소리가 사용자 발화로 오인되지 않는지도 확인합니다. 오인식이 잦으면 `BARGE_IN_VAD_THRESHOLD`를 높이고, 사용자 말을 놓치면 낮춰 비교합니다.

마이크·스피커 간 유입을 별도로 재려면 `requirements-audio-test.txt`를 설치하고 장치 번호를 확인합니다. 아래 검사는 짧은 합성 음성을 지정한 출력 장치에서 재생하고 입력 음량과 VAD 판정만 출력합니다. 원본 녹음은 저장하지 않습니다. 장치 번호는 PC마다 다르며 입력과 출력은 같은 오디오 API 방식의 장치를 선택해야 합니다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-audio-test.txt
.\.venv\Scripts\python.exe -m tools.audio_loopback_check --devices
.\.venv\Scripts\python.exe -m tools.audio_loopback_check --input 23 --output 18
```

출력의 `raw_vad_events`는 기본 VAD 판정이고 `guarded_interrupt_events`는 실제 끼어들기 조건의 판정입니다. 아무도 말하지 않았다면 후자는 빈 목록이어야 합니다. 이 스크립트는 브라우저의 에코 제거를 거치지 않은 마이크 원음을 측정하므로, 최종 판단에는 브라우저에서의 대화 시험이 필요합니다.

설계와 엔진 선택 근거는 [ARCHITECTURE.md](ARCHITECTURE.md), [ENGINE_OPTIONS.md](ENGINE_OPTIONS.md)를 참고하세요.
