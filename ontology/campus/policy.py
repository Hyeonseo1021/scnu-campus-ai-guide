"""권한 엔진. 행동 온톨로지(action_ontology.yaml)를 읽어 행동마다 허용/거부를 결정한다.

LLM이 무엇을 출력하든 이 코드를 거치지 않으면 행동은 실행되지 않는다(기본 거부).
모든 결정은 감사 로그(self.log)에 남는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import yaml

DEFAULT_PATH = Path(__file__).with_name("action_ontology.yaml")

Approver = Callable[[str, dict], bool]


@dataclass
class Decision:
    action: str
    allowed: bool
    tier: str | None
    status: str  # allowed / approved / rejected / prepared_only / denied
    reason: str


class Policy:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        self.tiers: dict[str, str] = data["tiers"]
        self.actions: dict[str, dict] = data["actions"]
        self.log: list[dict] = []

    def tier_for(self, action: str, params: dict | None = None) -> str | None:
        """파라미터를 반영한 실제 등급(승격 규칙 적용). 정의되지 않은 행동은 None."""
        spec = self.actions.get(action)
        if spec is None:
            return None
        tier = spec["tier"]
        for rule in spec.get("escalate", []):
            if all((params or {}).get(k) == v for k, v in rule["when"].items()):
                tier = rule["to"]
        return tier

    def authorize(self, action: str, params: dict | None = None, ctx: dict | None = None,
                  approver: Approver | None = None) -> Decision:
        params, ctx = params or {}, ctx or {}
        spec = self.actions.get(action)
        if spec is None:
            return self._done(Decision(action, False, None, "denied", "온톨로지에 정의되지 않은 행동 (기본 거부)"), params)

        tier = self.tier_for(action, params)
        if tier == "HUMAN_ONLY":
            return self._done(Decision(action, False, tier, "denied", "사람만 실행할 수 있는 행동"), params)
        if tier == "PREPARE":
            return self._done(Decision(action, False, tier, "prepared_only", "에이전트는 계획만 만들고 실행은 사람이 한다"), params)

        missing = [p for p in spec.get("preconditions", []) if not ctx.get(p)]
        if missing:
            return self._done(Decision(action, False, tier, "denied", f"선행 조건 미충족: {', '.join(missing)}"), params)

        if tier == "AUTO":
            return self._done(Decision(action, True, tier, "allowed", "자동 허용 등급"), params)

        if tier == "APPROVAL":
            if approver is None:
                return self._done(Decision(action, False, tier, "denied", "승인자가 없어 실행할 수 없음"), params)
            if approver(action, params):
                return self._done(Decision(action, True, tier, "approved", "사람이 승인함"), params)
            return self._done(Decision(action, False, tier, "rejected", "사람이 거절함"), params)

        return self._done(Decision(action, False, tier, "denied", f"알 수 없는 등급 {tier}"), params)

    def _done(self, d: Decision, params: dict) -> Decision:
        self.log.append(
            {"time": datetime.now().isoformat(timespec="seconds"), "action": d.action, "tier": d.tier,
             "status": d.status, "allowed": d.allowed, "reason": d.reason, "params": params}
        )
        return d
