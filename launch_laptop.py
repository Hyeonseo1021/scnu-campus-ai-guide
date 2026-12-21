"""노트북에서 LM Studio 모델을 선택하고 로컬 키오스크 서버를 실행한다."""

import json
import argparse
import os
import sys
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="모델과 패키지만 확인하고 서버는 실행하지 않음")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 11):
        raise SystemExit("Python 3.11로 만든 가상환경에서 실행해 주세요.")

    base_url = os.getenv("LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1").rstrip("/")
    try:
        with urllib.request.urlopen(f"{base_url}/models", timeout=5) as response:
            models = json.load(response).get("data", [])
    except (OSError, urllib.error.URLError, ValueError) as exc:
        raise SystemExit(
            f"LM Studio 서버에 연결할 수 없습니다: {exc}\n"
            "LM Studio에서 채팅 모델을 로드하고 로컬 서버를 켠 뒤 다시 실행해 주세요."
        ) from exc

    model_ids = [
        item["id"] for item in models
        if item.get("id") and not any(word in item["id"].lower() for word in ("embed", "rerank"))
    ]
    if not model_ids:
        raise SystemExit("LM Studio에 모델이 보이지 않습니다. 채팅 모델을 내려받아 로드해 주세요.")

    model_id = os.getenv("LM_STUDIO_MODEL_ID", "").strip()
    if not model_id:
        print("LM Studio에서 확인된 모델 ID:")
        for index, candidate in enumerate(model_ids, 1):
            print(f"  {index}. {candidate}")
        try:
            choice = input("사용할 채팅 모델의 번호 또는 ID: ").strip()
        except EOFError as exc:
            raise SystemExit("LM_STUDIO_MODEL_ID를 설정하거나 모델 번호를 입력해 주세요.") from exc
        if choice.isdigit() and 1 <= int(choice) <= len(model_ids):
            model_id = model_ids[int(choice) - 1]
        else:
            model_id = choice
    if model_id not in model_ids:
        raise SystemExit(f"LM Studio 모델 목록에 '{model_id}'가 없습니다. 모델 ID를 확인해 주세요.")

    os.environ["LM_STUDIO_BASE_URL"] = base_url
    os.environ["LM_STUDIO_MODEL_ID"] = model_id
    print(f"선택한 LLM: {model_id}")

    try:
        import uvicorn
    except ImportError as exc:
        raise SystemExit("의존성이 설치되지 않았습니다. LAPTOP_SETUP.md의 설치 명령을 실행해 주세요.") from exc
    if args.check:
        from app import stt_model, tts_model

        stt_model()
        tts_model()
        print("LM Studio 연결과 STT·TTS 모델 준비를 확인했습니다.")
        return
    print("모델을 준비한 뒤 http://127.0.0.1:8000/ 에서 화면을 엽니다. 종료하려면 Ctrl+C를 누르세요.")
    uvicorn.run("app:app", host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
