"""기존 도우미 프로그램(STT -> 답변 -> TTS)에 끼우기 위한 작은 HTTP 서버. 표준 라이브러리만 쓴다.

  python -m campus.server --data data/campus.yaml --port 8000

  POST /ask  {"question": "학생식당 몇 시까지야?", "now": "2027-03-03 12:30", "polish": false}
  -> {"text": "...", "status": "ok", "intent": "HOURS", "entities": [...], "sources": [...], "sample": false, ...}
  GET  /health

STT 결과 문자열을 question 으로 보내고, 응답의 text 를 TTS 로 읽으면 된다.
status 가 clarify 면 되묻는 문장이고, refused/unknown 이면 안내 문장이 text 에 들어 있다.
기본은 127.0.0.1 에서만 받는다(외부 공개 시 인증을 따로 붙일 것).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

from .answer import Assistant
from .data import load_yaml, validate
from .ontology import Campus


def make_handler(assistant: Assistant):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, obj: dict):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"ok": True, "school": assistant.campus.meta.get("school"),
                                 "sample": assistant.campus.is_sample})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/ask":
                return self._send(404, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(length).decode("utf-8"))
                q = str(req["question"])
                now = dt.datetime.strptime(req["now"], "%Y-%m-%d %H:%M") if req.get("now") else None
            except (KeyError, ValueError, json.JSONDecodeError):
                return self._send(400, {"error": "body must be JSON like {\"question\": \"...\"}"})
            ans = assistant.answer(q, now, polish=bool(req.get("polish")))
            self._send(200, ans.to_dict())

        def log_message(self, *args):  # 질문 내용을 콘솔에 남기지 않는다
            pass

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    data = load_yaml(a.data)
    rep = validate(data)
    if not rep.ok:
        raise SystemExit("데이터 검증 실패:\n" + "\n".join(rep.errors))
    campus = Campus(data)
    print(f"serving {campus.meta.get('school')} on http://{a.host}:{a.port}  (sample={campus.is_sample})")
    HTTPServer((a.host, a.port), make_handler(Assistant(campus))).serve_forever()


if __name__ == "__main__":
    main()
