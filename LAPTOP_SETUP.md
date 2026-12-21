# 노트북에서 로컬 음성 대화 시험

이 안내는 프로젝트 소스 압축파일을 **다른 노트북**으로 옮겨 시험할 때 사용합니다. 압축파일에는 가상환경과 모델 파일이 없습니다. 노트북에서 한 번 내려받은 뒤 STT·LLM·TTS는 로컬에서 실행됩니다.

## 1. 준비

- Python 3.11 (64비트), LM Studio, Chrome 또는 Edge, 마이크와 스피커
- 첫 설치와 모델 다운로드를 위한 인터넷 연결
- 압축파일을 노트북의 로컬 폴더에 풉니다. 압축파일 안에 `school-helper` 폴더가 있으므로 Windows에서 `C:\`에 풀면 `C:\school-helper`가 됩니다.

### LM Studio가 아직 없는 경우

1. [LM Studio 공식 다운로드 페이지](https://lmstudio.ai/download)에서 노트북 운영체제에 맞는 설치 파일을 받아 설치합니다.
2. LM Studio의 **Discover**에서 한국어 질문에 답할 수 있는 채팅 모델을 내려받습니다. 모델 크기는 노트북 RAM·GPU에 맞춥니다.
3. 다운로드한 모델을 로드합니다. **Developer** 화면에서 서버를 시작하고 주소가 `127.0.0.1:1234`인지 확인합니다.

이 프로젝트의 LLM 연결 주소는 노트북 자신을 가리킵니다. 따라서 노트북에서 전체 음성 대화를 시험하려면 노트북에 LM Studio와 채팅 모델이 있어야 합니다.

이 프로젝트를 작성한 PC에서는 `google/gemma-4-e2b`를 시험했지만 노트북에 꼭 같은 모델을 쓸 필요는 없습니다. 모델 ID는 실행할 때 선택합니다.

## 2. Python 설치

Windows PowerShell에서 압축을 푼 폴더로 이동한 뒤:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

macOS 또는 Linux 터미널에서:

```bash
python3.11 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
```

설치 과정에서는 STT·TTS 모델이 아직 내려받아지지 않을 수 있습니다. 첫 서버 시작 시 자동으로 준비하며 인터넷 연결과 저장 공간이 필요합니다.

서버를 켜기 전에 모델 준비만 확인하려면 LM Studio 서버를 켠 뒤 아래 명령을 실행합니다. 처음 실행하면 STT·TTS 모델 다운로드 때문에 시간이 걸릴 수 있습니다.

Windows:

```powershell
.\.venv\Scripts\python.exe launch_laptop.py --check
```

macOS 또는 Linux:

```bash
./.venv/bin/python launch_laptop.py --check
```

## 3. 실행

LM Studio의 모델과 서버를 켠 상태에서 다음 명령을 실행합니다. 보이는 모델 목록에서 **채팅 모델**의 번호 또는 ID를 입력합니다. 임베딩 모델은 선택하지 않습니다.

Windows:

```powershell
.\.venv\Scripts\python.exe launch_laptop.py
```

macOS 또는 Linux:

```bash
./.venv/bin/python launch_laptop.py
```

서버에 `Application startup complete`가 표시되면 Chrome 또는 Edge에서 `http://127.0.0.1:8000/`을 엽니다. **대화 시작**을 누르고 마이크 권한을 허용한 뒤 질문합니다. 답변 중 새 질문을 말하면 끼어들기를 시험할 수 있습니다. 에코 제거가 적용되지 않은 장치에서는 화면 안내와 함께 끼어들기가 비활성화됩니다.

## 확인과 조정

- `http://127.0.0.1:8000/health`: VAD·STT·TTS 패키지 설치 확인
- 첫 실행이 느리면 모델 다운로드와 로드를 기다립니다. 이후에는 다운로드된 파일을 사용합니다.
- 노트북 CPU가 느리면 서버 실행 전에 `STT_MODEL_SIZE=base`를 설정해 작은 STT 모델로 비교할 수 있습니다. 정확도는 다시 확인해야 합니다.
- LLM이 답변 전에 내부 추론을 길게 생성한다면 `LLM_MAX_TOKENS`를 조정할 수 있습니다. 기본값은 `512`이고, 답변이 비어 있으면서 출력 한도에 도달하면 한 번 더 넉넉한 한도로 재시도합니다.
- 답변 음성 합성 시간을 줄여 비교하려면 `TTS_STEPS=5`를 설정할 수 있습니다. 기본값은 `8`이며 음질을 직접 들어 보고 결정합니다.
- 음성·질문 원문은 저장하지 않습니다. 서버 콘솔의 `turn_metrics`로 단계별 시간을 확인할 수 있습니다.
- 주변 대화가 질문으로 들어오면 `NEAR_SPEECH_MIN_RMS`와 `NEAR_SPEECH_CONFIRM_FRAMES`를 현장 마이크에 맞게 조정합니다. 기본값은 `0.012`, `4`이며 가까운 사용자의 작은 목소리도 누락될 수 있으므로 함께 확인합니다.
- 마이크 감도 보정은 `http://127.0.0.1:8000/calibrate`에서 가까운 말과 먼 말을 각각 측정해 비교합니다. 음성 파일이나 말한 내용은 저장하지 않습니다.

프로젝트 전체 설명은 [README.md](README.md)를 참고하세요.
