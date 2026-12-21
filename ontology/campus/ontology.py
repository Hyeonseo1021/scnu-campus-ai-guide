"""캠퍼스 온톨로지: 개체, 관계, 그리고 운영시간·경로 추론."""
from __future__ import annotations

import datetime as dt
import math

import networkx as nx

from .data import DAYS, KIND, SECTIONS, normalize_scalars


class Campus:
    def __init__(self, data: dict):
        self.data = data  # 원본(추론기가 OWL 로 바꿀 때 씀)
        self._reasoner = None
        data = normalize_scalars(data)
        self.meta = data.get("meta") or {}
        self.entities: dict[str, dict] = {}
        for sec in SECTIONS:
            for e in data.get(sec) or []:
                self.entities[e["id"]] = {
                    **e,
                    "kind": KIND[sec],
                    "aliases": list(e.get("aliases") or []),
                    "source": e.get("source") or self.meta.get("default_source"),
                }
        self.graph = nx.Graph()
        for eid, e in self.entities.items():
            if e["kind"] == "building":
                self.graph.add_node(eid)
        for eid, e in self.entities.items():
            if e["kind"] != "building":
                continue
            for n in e.get("near") or []:
                nid, minutes = (n, None) if isinstance(n, str) else (n.get("id"), n.get("minutes"))
                if nid in self.graph:
                    prev = self.graph.get_edge_data(eid, nid, {}).get("minutes")
                    self.graph.add_edge(eid, nid, minutes=minutes if minutes is not None else prev,
                                        w=minutes if minutes is not None else 1)

        self.kiosk: str | None = None  # 키오스크가 놓인 건물 id (Assistant 가 정함)

    @property
    def reasoner(self):
        """OWL 2 RL 추론기(처음 쓸 때 한 번 만든다, 약 1초)."""
        if self._reasoner is None:
            from .reasoner import Reasoner
            self._reasoner = Reasoner(self.data)
        return self._reasoner

    # ---- 좌표 (캠퍼스맵 건물 좌표) ----
    def coords(self, eid: str) -> tuple[float, float] | None:
        b = self.building_of(eid)
        e = self.entities.get(b) if b else None
        if e and e.get("lat") is not None and e.get("lng") is not None:
            return float(e["lat"]), float(e["lng"])
        return None

    def distance_m(self, a: str, b: str) -> float | None:
        pa, pb = self.coords(a), self.coords(b)
        if not pa or not pb:
            return None
        r = math.radians
        h = (math.sin(r(pb[0] - pa[0]) / 2) ** 2
             + math.cos(r(pa[0])) * math.cos(r(pb[0])) * math.sin(r(pb[1] - pa[1]) / 2) ** 2)
        return 2 * 6371000 * math.asin(math.sqrt(h))

    def walk(self, a: str, b: str) -> dict | None:
        """직선거리와 도보 추정(분). 길이 굽는 것을 1.3배로, 걷는 속도를 분당 70m 로 가정한 추정치."""
        m = self.distance_m(a, b)
        if m is None:
            return None
        return {"meters": int(round(m / 10) * 10), "minutes": max(1, round(m * 1.3 / 70))}

    def map_point(self, eid: str) -> dict | None:
        b = self.building_of(eid)
        p = self.coords(eid)
        if not b or not p:
            return None
        e = self.entities[b]
        return {"id": b, "name": e["name"], "code": e.get("mapCode"), "lat": p[0], "lng": p[1],
                "vr": e.get("vrUrl")}

    @property
    def is_sample(self) -> bool:
        return bool(self.meta.get("is_sample"))

    def name(self, eid: str) -> str:
        return self.entities[eid]["name"]

    def building_of(self, eid: str) -> str | None:
        e = self.entities[eid]
        if e["kind"] == "building":
            return eid
        return e.get("building")

    def place_text(self, eid: str) -> str:
        """'공학관 1층 101호' 처럼 위치를 말로 만든다. 알 수 없는 부분은 생략."""
        e = self.entities[eid]
        b = self.building_of(eid)
        parts = [self.name(b)] if b else []
        if e["kind"] != "building" and e.get("floor") is not None:
            f = e["floor"]
            parts.append(f"지하 {-f}층" if f < 0 else f"{f}층")
        if e.get("room"):
            parts.append(str(e["room"]))
        return " ".join(parts)

    def neighbors(self, building: str) -> list[str]:
        return sorted(self.graph.neighbors(building)) if building in self.graph else []

    def route(self, a: str, b: str) -> dict | None:
        """건물 a 에서 b 까지 최단 경로. minutes 는 모든 구간에 소요시간이 있을 때만 합계를 준다."""
        try:
            path = nx.shortest_path(self.graph, a, b, weight="w")
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None
        mins = [self.graph[u][v].get("minutes") for u, v in zip(path, path[1:])]
        total = sum(mins) if mins and all(m is not None for m in mins) else None
        return {"path": path, "minutes": total}

    # ---- 운영시간 ----
    def hours(self, eid: str) -> list[dict]:
        return self.entities[eid].get("hours") or []

    def closure(self, eid: str, day: dt.date) -> dict | None:
        """그날 걸린 휴업 기간(closures: [{start, end?, note}]). end 가 없으면 다시 열 때까지."""
        for c in self.entities[eid].get("closures") or []:
            if c["start"] <= day.isoformat() and (not c.get("end") or day.isoformat() <= c["end"]):
                return c
        return None

    def is_open(self, eid: str, now: dt.datetime) -> tuple[bool, str | None]:
        """지금 열려 있는가. close 시각 정각에는 닫힌 것으로 본다. 반환: (열림 여부, 오늘 닫는 시각)."""
        if self.closure(eid, now.date()):
            return False, None
        day, t = DAYS[now.weekday()], now.strftime("%H:%M")
        for h in self.hours(eid):
            if day in h["days"] and h["open"] <= t < h["close"]:
                return True, h["close"]
        return False, None

    def next_open(self, eid: str, now: dt.datetime) -> tuple[int, str, str] | None:
        """다음 운영 시작. 반환: (며칠 뒤, 요일 키, 'HH:MM'). 7일 안에 없으면 None."""
        for offset in range(8):
            d = now + dt.timedelta(days=offset)
            if self.closure(eid, d.date()):
                continue
            day = DAYS[d.weekday()]
            starts = sorted(h["open"] for h in self.hours(eid) if day in h["days"])
            for s in starts:
                if offset > 0 or s > now.strftime("%H:%M"):
                    return offset, day, s
        return None
