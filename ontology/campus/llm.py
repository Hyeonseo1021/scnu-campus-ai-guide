"""LLM 인터페이스. complete(system, user) -> str 만 있으면 된다.

AnthropicLLM  실제 LLM. ANTHROPIC_API_KEY 필요. 모델은 환경변수 ANTHROPIC_MODEL 로 바꿈.
ScriptedLLM   테스트용. 미리 정한 답을 순서대로 돌려준다.
"""
from __future__ import annotations

import os


class AnthropicLLM:
    def __init__(self, model: str | None = None):
        import anthropic  # 지연 import: 설치/키가 없어도 다른 코드는 돌아간다

        self.client = anthropic.Anthropic()
        self.model = model or os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
        self.name = f"anthropic:{self.model}"

    def complete(self, system: str, user: str) -> str:
        resp = self.client.messages.create(
            model=self.model, max_tokens=500, system=system,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


class ScriptedLLM:
    name = "scripted"

    def __init__(self, answers: list[str]):
        self.answers = list(answers)
        self.prompts: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.prompts.append((system, user))
        return self.answers.pop(0)


class LMStudioLLM:
    """LM Studio(OpenAI 호환 /chat/completions). 키오스크가 쓰는 로컬 모델."""

    def __init__(self, model: str | None = None, base_url: str | None = None, timeout: float = 30, max_tokens: int = 300):
        self.base_url = (base_url or os.getenv("LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1")).rstrip("/")
        self.model = model or os.getenv("LM_STUDIO_MODEL_ID", "school-helper")
        self.timeout, self.max_tokens = timeout, max_tokens
        self.name = f"lmstudio:{self.model}"

    def complete(self, system: str, user: str, temperature: float = 0) -> str:
        import httpx

        # 추론형 모델은 생각하느라 한도를 다 쓸 수 있어 1차는 추론을 끄고, 거절되거나 비면 넉넉한 한도로 한 번 더
        for extra, budget in (({"reasoning_effort": "none"}, self.max_tokens), ({}, max(1500, self.max_tokens * 2))):
            r = httpx.post(f"{self.base_url}/chat/completions", timeout=self.timeout, json={
                "model": self.model, "temperature": temperature, "max_tokens": budget, "stream": False, **extra,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            })
            if r.is_error:
                continue
            out = (r.json()["choices"][0]["message"].get("content") or "").strip()
            if out:
                return out
        return ""
