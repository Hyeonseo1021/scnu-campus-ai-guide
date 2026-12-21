"""문장이 완성되는 즉시 음성을 보내고 재생 완료 뒤 다시 듣는지 확인한다."""

import asyncio
import json
import os
import threading
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import numpy as np
from fastapi.testclient import TestClient

# 음성 스트리밍 시험은 LM Studio 에 기대지 않는다: 질문 이해는 규칙 파서, 문서 검색(RAG)은 끔
os.environ["NLU_MODE"] = "rule"
os.environ["RAG_MODE"] = "off"
import app  # noqa: E402

app.ontology.cache_clear()


class FakeRecorder:
    def feed(self, pcm):
        if pcm == b"start":
            return "start", None
        if pcm == b"end":
            return "end", np.zeros(16_000, dtype=np.float32)
        return None, None

    def reset(self):
        pass

    def set_interruption_mode(self, enabled):
        pass

    def feed_interruption(self, pcm):
        return self.feed(pcm)


class StreamingConversationTest(unittest.TestCase):
    def test_first_audio_precedes_full_answer(self):
        first_audio_received = threading.Event()

        async def fake_stream_answer(history, send, on_delta):
            first = "첫 문장입니다."
            second = " 두 번째 문장입니다."
            await send({"type": "answer.delta", "text": first})
            await on_delta(first)
            await asyncio.to_thread(first_audio_received.wait, 2)
            await send({"type": "answer.delta", "text": second})
            await on_delta(second)
            return first + second

        with (
            patch.object(app, "VadRecorder", FakeRecorder),
            patch.object(app, "stt_model"),
            patch.object(app, "tts_model"),
            patch.object(app, "transcribe", return_value="질문"),
            patch.object(app, "stream_answer", fake_stream_answer),
            patch.object(app, "synthesize", side_effect=lambda text: text.encode()),
            patch.object(app.logger, "info") as log_info,
            TestClient(app.app) as client,
        ):
            with client.websocket_connect("/ws") as ws:
                self.assertEqual(ws.receive_json()["state"], "listening")
                ws.send_bytes(b"start")
                ws.send_bytes(b"end")
                events = []
                chunks = []
                turn_id = None
                while len(chunks) < 1:
                    message = ws.receive()
                    if message.get("bytes") is not None:
                        chunks.append(message["bytes"])
                        first_audio_received.set()
                    else:
                        event = json.loads(message["text"])
                        events.append(event["type"])
                        if event["type"] == "audio.chunk":
                            turn_id = event["turn_id"]
                            self.assertEqual(event["sequence"], 0)
                self.assertNotIn("answer.final", events)

                while "audio.complete" not in events:
                    message = ws.receive()
                    if message.get("bytes") is not None:
                        chunks.append(message["bytes"])
                    else:
                        event = json.loads(message["text"])
                        events.append(event["type"])
                self.assertEqual(chunks, ["첫 문장입니다.".encode(), "두 번째 문장입니다.".encode()])
                self.assertIn("answer.final", events)
                ws.send_json({"type": "playback.started", "turn_id": turn_id})
                ws.send_json({"type": "playback.done", "turn_id": turn_id})
                self.assertEqual(ws.receive_json()["state"], "listening")
                metrics = json.loads(log_info.call_args.args[1])
                self.assertEqual(metrics["audio_chunks"], 2)
                self.assertEqual(metrics["outcome"], "completed")
                self.assertLessEqual(metrics["first_audio_ready_ms"], metrics["llm_done_ms"])

    def test_decimal_is_not_split(self):
        sentences = app.SentenceBuffer()
        self.assertEqual(sentences.push("3."), [])
        self.assertEqual(sentences.push("14입니다. 다음"), ["3.14입니다."])
        self.assertEqual(sentences.finish(), "다음")

    def test_empty_reasoning_response_retries_with_more_tokens(self):
        budgets = []
        sent = []
        original_client = httpx.AsyncClient

        def respond(request):
            budget = json.loads(request.content)["max_tokens"]
            budgets.append(budget)
            if len(budgets) == 1:
                events = [
                    {"choices": [{"delta": {"reasoning_content": "생각 중"}, "finish_reason": None}]},
                    {"choices": [{"delta": {}, "finish_reason": "length"}]},
                ]
            else:
                events = [
                    {"choices": [{"delta": {"content": "답변입니다."}, "finish_reason": None}]},
                    {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                ]
            body = "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n"
            return httpx.Response(200, text=body)

        async def send(message):
            sent.append(message)

        with (
            patch.object(
                app.httpx, "AsyncClient",
                side_effect=lambda **kwargs: original_client(
                    transport=httpx.MockTransport(respond), **kwargs
                ),
            ),
            patch.dict(os.environ, {"LM_STUDIO_MODEL_ID": "school-helper", "LLM_MAX_TOKENS": "512"}),
            patch.object(app.logger, "warning"),
        ):
            answer = asyncio.run(app.stream_answer([{"role": "user", "content": "길 안내"}], send))

        self.assertEqual(budgets, [512, 1024])
        self.assertEqual(answer, "답변입니다.")
        self.assertEqual(sent, [{"type": "answer.delta", "text": "답변입니다."}])

    def test_interruption_requires_sustained_loud_voice(self):
        recorder = app.VadRecorder.__new__(app.VadRecorder)
        recorder.speaking = True
        recorder.pending_start = False
        recorder.frames = []
        recorder.barge_frames = 0

        def feed(pcm):
            recorder.frames.append(np.frombuffer(pcm, dtype="<i2"))
            return "start", None

        recorder.feed = feed
        quiet = (np.ones(512) * 0.005 * 32767).astype("<i2").tobytes()
        loud = (np.ones(512) * 0.03 * 32767).astype("<i2").tobytes()
        self.assertTrue(all(recorder.feed_interruption(quiet)[0] is None for _ in range(10)))
        self.assertTrue(all(recorder.feed_interruption(loud)[0] is None for _ in range(5)))
        self.assertEqual(recorder.feed_interruption(loud)[0], "start")

    def test_distant_voice_does_not_start_turn(self):
        def recorder_for_ten_frames():
            recorder = app.VadRecorder.__new__(app.VadRecorder)
            calls = 0

            def next_vad(_frame):
                nonlocal calls
                calls += 1
                return {"start": 0} if calls == 1 else {"end": 0} if calls == 10 else {}

            class StubIterator:
                def __call__(self, frame):
                    return next_vad(frame)

                def reset_states(self):
                    pass

            recorder.torch = SimpleNamespace(from_numpy=lambda frame: frame)
            recorder.iterator = StubIterator()
            recorder.preroll = deque(maxlen=10)
            recorder.frames = []
            recorder.speaking = False
            recorder.pending_start = False
            recorder.near_frames = 0
            recorder.barge_frames = 0
            return recorder

        with patch.dict(os.environ, {"NEAR_SPEECH_MIN_RMS": "0.012", "NEAR_SPEECH_CONFIRM_FRAMES": "4"}):
            quiet = (np.ones(512) * 0.005 * 32767).astype("<i2").tobytes()
            loud = (np.ones(512) * 0.03 * 32767).astype("<i2").tobytes()
            distant = recorder_for_ten_frames()
            self.assertTrue(all(distant.feed(quiet)[0] is None for _ in range(10)))
            self.assertFalse(distant.speaking)

            nearby = recorder_for_ten_frames()
            events = [nearby.feed(loud)[0] for _ in range(10)]
            self.assertEqual(events.count("start"), 1)
            self.assertEqual(events.count("end"), 1)

    def test_tts_failure_returns_to_listening(self):
        async def fake_stream_answer(history, send, on_delta):
            await send({"type": "answer.delta", "text": "답변입니다."})
            await on_delta("답변입니다.")
            return "답변입니다."

        with (
            patch.object(app, "VadRecorder", FakeRecorder),
            patch.object(app, "stt_model"),
            patch.object(app, "tts_model"),
            patch.object(app, "transcribe", return_value="질문"),
            patch.object(app, "stream_answer", fake_stream_answer),
            patch.object(app, "synthesize", side_effect=RuntimeError("TTS 실패")),
            patch.object(app.logger, "info"),
            TestClient(app.app) as client,
        ):
            with client.websocket_connect("/ws") as ws:
                ws.receive_json()
                ws.send_bytes(b"start")
                ws.send_bytes(b"end")
                received = []
                while True:
                    event = ws.receive_json()
                    received.append(event["type"])
                    if event["type"] == "state.changed" and event["state"] == "listening":
                        break
                self.assertIn("audio.cancel", received)
                self.assertIn("error", received)

    def test_interruption_cancels_old_turn_and_accepts_new_question(self):
        seen_history = []

        async def fake_stream_answer(history, send, on_delta):
            seen_history.append(history)
            if history[-1]["content"] == "첫 질문":
                await send({"type": "answer.delta", "text": "첫 답변입니다."})
                await on_delta("첫 답변입니다.")
                await asyncio.sleep(10)
            await send({"type": "answer.delta", "text": "새 답변입니다."})
            await on_delta("새 답변입니다.")
            return "새 답변입니다."

        with (
            patch.object(app, "VadRecorder", FakeRecorder),
            patch.object(app, "stt_model"),
            patch.object(app, "tts_model"),
            patch.object(app, "transcribe", side_effect=["첫 질문", "새 질문"]),
            patch.object(app, "stream_answer", fake_stream_answer),
            patch.object(app, "synthesize", side_effect=lambda text: text.encode()),
            patch.object(app.logger, "info"),
            TestClient(app.app) as client,
        ):
            with client.websocket_connect("/ws") as ws:
                ws.receive_json()
                ws.send_bytes(b"start")
                ws.send_bytes(b"end")
                while True:
                    message = ws.receive()
                    if message.get("bytes") is not None:
                        break
                ws.send_bytes(b"start")
                interrupted = None
                while True:
                    event = ws.receive_json()
                    if event["type"] == "turn.interrupted":
                        interrupted = event["turn_id"]
                    if event["type"] == "state.changed" and event["state"] == "user_speaking":
                        new_turn = event["turn_id"]
                        break
                self.assertEqual((interrupted, new_turn), (1, 2))
                ws.send_bytes(b"end")
                received = []
                while True:
                    message = ws.receive()
                    if message.get("bytes") is not None:
                        continue
                    event = json.loads(message["text"])
                    received.append(event)
                    if event["type"] == "audio.complete":
                        break
                self.assertTrue(all(item.get("turn_id") == 2 for item in received))
                self.assertEqual(seen_history[1], [
                    {"role": "user", "content": "첫 질문"},
                    {"role": "user", "content": "새 질문"},
                ])
                ws.send_json({"type": "playback.done", "turn_id": 1})
                ws.send_json({"type": "playback.done", "turn_id": 2})
                self.assertEqual(ws.receive_json()["state"], "listening")


if __name__ == "__main__":
    unittest.main()
