# 학교용 AI 도우미: 음성 엔진 후보

기준: 한국어 키오스크 대화, Python 백엔드, LM Studio 로컬 LLM. **첫 시제품은 모든 AI 처리를 로컬에서 실행한다.** 아래 클라우드 서비스는 비교 자료이며 현재 구성에는 포함하지 않는다. 아래의 '실시간'은 **말하는 동안 인식 결과를 갱신**한다는 뜻이다. 발화가 끝난 뒤 짧게 처리해 다음 답변을 주는 방식도 연속 대화에는 사용할 수 있다.

## 발화 감지(VAD)

VAD는 '말이 시작·종료되었는가'를 판단하고, STT는 '무슨 말을 했는가'를 판단한다. 첫 구현에는 [Silero VAD](https://github.com/snakers4/silero-vad)를 권장한다. 로컬에서 실행할 수 있고 16 kHz 입력을 지원한다. 종료 기준은 실제 키오스크 소음과 사용자의 말버릇에 맞춰 조정한다. [faster-whisper의 VAD 필터](https://github.com/SYSTRAN/faster-whisper#vad-filter)는 녹음된 구간에서 침묵을 제거하는 기능이므로, 대화 턴을 끝내는 로직과는 구분한다.

## STT 후보

| 엔진 | 실행 | 확인된 특징 | 이 프로젝트에서의 용도 |
| --- | --- | --- | --- |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | 로컬 | Python에서 Whisper 계열 모델을 실행한다. VAD로 분리한 발화 구간을 인식하기 편하다. | **첫 시제품 후보.** 발화 종료 뒤 최종 텍스트를 얻는다. 부분 자막은 별도 스트리밍 구성이 필요하다. |
| [sherpa-onnx 한국어 Zipformer](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/online-transducer/zipformer-transducer-models.html#sherpa-onnx-streaming-zipformer-korean-2024-06-16-korean) | 로컬 | 한국어 전용 스트리밍 모델과 마이크 실시간 예제가 있다. | 말하는 중 부분 인식과 짧은 응답 지연이 중요할 때 비교한다. |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp/tree/master/examples/stream) | 로컬 | C/C++ 기반이며 마이크 입력을 이용한 실시간 예제가 있다. | CPU 중심 또는 별도 음성 프로세스로 구성할 때 비교한다. |
| [Vosk 한국어 모델](https://alphacephei.com/vosk/models) | 로컬 | 공식 목록에 82 MB 한국어 소형 모델이 있다. | 사양이 낮은 키오스크에서 인식 정확도를 직접 측정해 비교한다. |
| [NAVER Cloud CLOVA Speech](https://guide.ncloud-docs.com/docs/clovaspeech-spec) | 인터넷 서비스 | 한국어 스트리밍 인식과 16 kHz·16-bit PCM 입력을 지원한다. | 로컬 인식 품질이나 속도가 부족할 때 대안으로 검토한다. |

## TTS 후보

| 엔진 | 실행 | 확인된 특징 | 이 프로젝트에서의 용도 |
| --- | --- | --- | --- |
| [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) | 로컬 | 한국어 `ko`를 지원하며 ONNX Runtime에서 실행한다. | **첫 시제품 선택.** Windows에서 한국어 음성 합성을 확인했다. |
| [MeloTTS](https://github.com/myshell-ai/MeloTTS/blob/main/docs/install.md#korean) | 로컬 | 한국어 `KR` 모델을 Python에서 호출하는 예제가 있다. | Windows에서 시작 시 다른 언어 토크나이저를 함께 로드하는 문제가 있어 후속 비교 대상으로 둔다. |
| [Piper 한국어 KSS](https://huggingface.co/rhasspy/piper-voices/tree/main/ko/ko_KR/kss/medium) | 로컬 | 한국어 단일 화자 ONNX 음성 모델이 제공된다. [Piper 엔진](https://github.com/OHF-Voice/piper1-gpl)은 로컬 TTS를 지원한다. | 자원이 제한된 장치에서 MeloTTS와 발음·응답 시간을 비교한다. 배포 시 엔진과 음성 모델의 조건을 각각 확인한다. |
| [CosyVoice 3](https://github.com/QwenAudio/CosyVoice) | 로컬 | 한국어와 텍스트 입력·음성 출력 스트리밍을 지원한다. | 더 다양한 음성 표현이 필요하고 하드웨어가 허용될 때 검토한다. |
| [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) | 로컬 | 한국어, 스트리밍 합성, 음성 디자인을 지원하는 모델 계열이다. | 도우미의 고유한 목소리가 필요할 때 하드웨어 요구량과 지연을 측정한다. |
| [NAVER Cloud CLOVA Voice](https://api.ncloud-docs.com/docs/ai-naver-clovavoice) / [Azure Speech](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support) | 인터넷 서비스 | 한국어 TTS API·음성을 제공한다. | 로컬 음성의 발음이나 지연이 요구 수준에 못 미칠 때 대안으로 검토한다. |

## 첫 시제품 선정 조합

**Silero VAD → faster-whisper → LM Studio → Supertonic 3**로 첫 음성 왕복을 만든다. 모두 로컬에서 연결하고 Python 백엔드에서 묶는다. 프로그램과 모델은 미리 내려받되, 실행 중 음성·질문·답변을 외부 AI 서비스에 전송하지 않는다. 이 조합에서 STT는 발화가 끝난 뒤 실행하므로, 첫 목표는 자연스러운 **연속 턴 대화**다. 말하는 중 부분 자막까지 필요하면 sherpa-onnx 한국어 스트리밍 모델과 비교한다.

구현 전에는 최종 키오스크 PC의 CPU·GPU·메모리를 확인하고, 같은 장치에서 LM Studio와 음성 엔진을 동시에 실행해 본다. 학교 이름, 건물 이름, 학과 이름, 숫자·날짜가 포함된 한국어 질문을 조용한 곳과 시끄러운 곳에서 녹음해 **인식 내용, 발화 종료 오류, 첫 음성까지 걸린 시간, 발음**을 비교한다. 로컬 엔진을 내려받아 쓸 때는 코드와 모델의 배포 조건을 각각 확인한다.

## 비용과 이용 조건

| 선택 | 시제품 사용 비용 | 확인할 조건 |
| --- | --- | --- |
| [LM Studio 로컬 실행](https://lmstudio.ai/blog/free-for-work) | 앱 사용료 없음 | 내려받은 LLM 모델의 조건은 모델별로 확인. PC·전기·저장 공간은 필요. |
| [Silero VAD](https://github.com/snakers4/silero-vad/blob/master/LICENSE), [faster-whisper](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE), [Whisper small 모델](https://huggingface.co/Systran/faster-whisper-small) | 로컬 실행 시 호출당 요금 없음 | 링크한 코드·모델은 MIT로 표시됨. 사용하는 버전과 모델을 확정할 때 다시 확인. |
| [MeloTTS 코드](https://github.com/myshell-ai/MeloTTS/blob/main/LICENSE)와 [한국어 모델](https://huggingface.co/myshell-ai/MeloTTS-Korean) | 로컬 실행 시 호출당 요금 없음 | 두 배포 페이지에 MIT로 표시됨. |
| [Supertonic 3 모델](https://huggingface.co/Supertone/supertonic-3) | 로컬 실행 시 호출당 요금 없음 | 모델은 OpenRAIL 라이선스. 공개 배포 전 사용 조건을 확인. |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/blob/master/LICENSE), [whisper.cpp](https://github.com/ggml-org/whisper.cpp/blob/master/LICENSE), [Vosk 한국어 모델](https://alphacephei.com/vosk/models) | 로컬 실행 시 호출당 요금 없음 | 각각 선택한 모델의 배포 조건을 확인. |
| [CosyVoice 3 모델](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512), [Qwen3-TTS 모델](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base) | 로컬 실행 시 호출당 요금 없음 | 링크한 모델 페이지는 Apache-2.0으로 표시됨. 실행할 PC 사양을 확인. |
| [Piper 엔진](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md)과 [한국어 KSS 음성](https://huggingface.co/rhasspy/piper-voices/blob/main/ko/ko_KR/kss/medium/MODEL_CARD) | 다운로드·로컬 실행에 호출당 요금 없음 | 엔진은 GPL-3.0-or-later. KSS 모델 카드의 학습 데이터는 CC BY-NC-SA 4.0으로 표시되어 공개 배포·상업적 이용 전에 별도 검토가 필요. |
| [CLOVA Speech](https://guide.ncloud-docs.com/docs/clovaspeech-spec), [CLOVA Voice](https://guide.ncloud-docs.com/docs/clovavoice-spec) | 상시 무료 아님 | 사용량 과금이 있고, CLOVA Voice는 애플리케이션 등록 후 호출이 없어도 기본 요금이 발생할 수 있음. |
| [Azure Speech](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/speech-services-quotas-and-limits) | 제한된 무료 요금제 있음 | 무료 할당량·기능 제한을 넘으면 유료 요금제 필요. |

따라서 **추천 시작 조합은 별도 음성 API 요금 없이 시험할 수 있다.** 이는 모든 운영 비용이 0원이라는 뜻은 아니다. 최종 키오스크의 하드웨어, 전력, 저장 공간 및 실제 배포할 모델의 이용 조건을 함께 확인한다.
