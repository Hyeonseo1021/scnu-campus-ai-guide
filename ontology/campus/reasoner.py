"""실행 중 OWL 2 RL 추론.

campus.yaml 을 owl.py 로 OWL(Turtle)로 바꾸고, owlrl 추론기로 닫힘(closure)을 만든다.
데이터에는 한 방향 관계만 적는다(예: 식당 locatedIn 학생회관). 반대 방향(학생회관 contains 식당),
연쇄 관계(학생생활관 areaContains 기숙사식당, 휴학 processedIn 대학본부) 같은 사실은 추론기가 TBox 공리로 만든다.
답변은 이 추론된 사실을 쓰고, explain() 으로 어떤 자료와 어떤 공리에서 나왔는지 단계별로 보여 준다.

서로소 공리(건물 ≠ 시설, 조직 ≠ 장소)를 어기는 개체가 있으면 inconsistencies 에 남긴다(시작할 때 검사).
"""
from __future__ import annotations

import re
from pathlib import Path

import owlrl
import yaml
from rdflib import OWL, RDF, RDFS, BNode, Graph, URIRef
from rdflib.collection import Collection

from .owl import BASE, export

ACTIONS = Path(__file__).with_name("action_ontology.yaml")
# SPARQL 질의에 미리 붙는 접두어(키오스크 /sparql 창구와 서비스 코드가 같이 쓴다)
PREFIXES = {
    "scnu": BASE, "schema": "https://schema.org/", "owl": str(OWL), "rdf": str(RDF), "rdfs": str(RDFS),
    "skos": "http://www.w3.org/2004/02/skos/core#", "geo": "http://www.w3.org/2003/01/geo/wgs84_pos#",
    "dct": "http://purl.org/dc/terms/", "xsd": "http://www.w3.org/2001/XMLSchema#",
}
UPDATE_RE = re.compile(r"\b(INSERT|DELETE|LOAD|CLEAR|DROP|CREATE|ADD|MOVE|COPY)\b", re.I)
SCHEMA = "https://schema.org/"


def _local(u) -> str | None:
    s = str(u)
    return s[len(BASE):] if s.startswith(BASE) else None


class Reasoner:
    def __init__(self, data: dict, actions: dict | None = None):
        actions = actions or yaml.safe_load(ACTIONS.read_text(encoding="utf-8"))
        self.asserted = Graph()
        self.asserted.parse(data=export(data, actions), format="turtle")
        self.closure = Graph()
        for t in self.asserted:
            self.closure.add(t)
        owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(self.closure)
        self.n_asserted, self.n_closure = len(self.asserted), len(self.closure)
        self.names = {}
        for s, o in self.asserted.subject_objects(RDFS.label):
            if getattr(o, "language", None) == "ko" and _local(s):
                self.names.setdefault(_local(s), str(o))
        # TBox 공리: 역관계, 연쇄, 이행성
        self.inverse: dict[str, set[str]] = {}
        for a, b in self.asserted.subject_objects(OWL.inverseOf):
            self.inverse.setdefault(_local(a), set()).add(_local(b))
            self.inverse.setdefault(_local(b), set()).add(_local(a))
        self.chains: dict[str, list[list[str]]] = {}
        for p, lst in self.asserted.subject_objects(OWL.propertyChainAxiom):
            self.chains.setdefault(_local(p), []).append([_local(x) for x in Collection(self.asserted, lst)])
        self.transitive = {_local(p) for p in self.asserted.subjects(RDF.type, OWL.TransitiveProperty)}
        self.inconsistencies = self._check_disjoint()

    # ---- 조회 ----
    @staticmethod
    def _u(x: str) -> URIRef:
        return URIRef(BASE + x)

    def objects(self, s: str, p: str) -> list[str]:
        """추론 결과(닫힘)에서 s p ?o. 개체 id 만 돌려준다."""
        return sorted({_local(o) for o in self.closure.objects(self._u(s), self._u(p)) if _local(o)})

    def sparql(self, query: str, inferred: bool = True, **bindings):
        """추론 결과(닫힘) 또는 자료 그래프에 SPARQL 질의(읽기 전용). bindings 의 값은 개체 id."""
        if UPDATE_RE.search(re.sub(r"<[^>]*>|\"[^\"]*\"", "", query)):
            raise ValueError("읽기 전용: SELECT/ASK/CONSTRUCT/DESCRIBE 만 됩니다")
        g = self.closure if inferred else self.asserted
        return g.query(query, initNs=PREFIXES, initBindings={k: self._u(v) for k, v in bindings.items()})

    def select(self, query: str, **bindings) -> list[dict[str, str]]:
        """SELECT 결과를 {변수: 개체 id 또는 값} 목록으로."""
        res = self.sparql(query, **bindings)
        return [{str(v): (_local(r[v]) or str(r[v])) for v in res.vars if r[v] is not None} for r in res]

    def holds(self, s: str, p: str, o: str) -> bool:
        return (self._u(s), self._u(p), self._u(o)) in self.closure

    def is_inferred(self, s: str, p: str, o: str) -> bool:
        """자료에는 없고 추론기만 만든 사실인가."""
        t = (self._u(s), self._u(p), self._u(o))
        return t in self.closure and t not in self.asserted

    def types(self, s: str) -> set[str]:
        return {_local(o) for o in self.closure.objects(self._u(s), RDF.type) if _local(o)}

    # ---- 설명 ----
    def _n(self, x) -> str:
        """개체·클래스·운영시간 노드를 사람이 읽는 이름으로."""
        s = str(x)
        loc = _local(s)
        if loc is None:
            for pre, ns in (("schema:", SCHEMA),):
                if s.startswith(ns):
                    return pre + s[len(ns):]
            return s
        if "__hours" in loc:
            eid, k = loc.split("__hours")
            return f"{self.names.get(eid, eid)}의 운영시간{k}"
        return self.names.get(loc, loc)

    def _fact(self, s, p, o) -> str:
        return f"{self.names.get(s, s)} {p} {self.names.get(o, o)}"

    def explain(self, s: str, p: str, o: str, _depth: int = 0, _from_inverse: bool = False) -> list[str]:
        """사실 s p o 가 나온 과정. 각 줄은 '[자료] …' 또는 '[규칙] … ⇒ …'."""
        if (self._u(s), self._u(p), self._u(o)) in self.asserted:
            return [f"[자료] {self._fact(s, p, o)}"]
        if _depth > 6 or not self.holds(s, p, o):
            return []
        if p in self.transitive:  # 이행: s p m (자료) 이고 m p o
            for m in self.objects(s, p):
                if m != o and m != s and self.holds(m, p, o) and (self._u(s), self._u(p), self._u(m)) in self.asserted:
                    return (self.explain(s, p, m, _depth + 1) + self.explain(m, p, o, _depth + 1)
                            + [f"[이행] {p} 는 이행적 ⇒ {self._fact(s, p, o)}"])
        if not _from_inverse:
            for q in sorted(self.inverse.get(p, ())):
                if self.holds(o, q, s):
                    return self.explain(o, q, s, _depth + 1, _from_inverse=True) + [
                        f"[역관계] {p} = {q}의 반대 ⇒ {self._fact(s, p, o)}"]
        for chain in self.chains.get(p, []):
            if len(chain) != 2:
                continue
            p1, p2 = chain
            for m in self.objects(s, p1):
                if self.holds(m, p2, o):
                    return (self.explain(s, p1, m, _depth + 1) + self.explain(m, p2, o, _depth + 1)
                            + [f"[연쇄] {p} = {p1} ∘ {p2} ⇒ {self._fact(s, p, o)}"])
        return [f"[추론] {self._fact(s, p, o)}"]

    # ---- 클래스 소속 ----
    @staticmethod
    def _cls(curie: str) -> URIRef:
        return URIRef(SCHEMA + curie[7:]) if curie.startswith("schema:") else URIRef(BASE + curie.split(":", 1)[-1])

    def instances(self, curie: str) -> list[str]:
        """클래스(예: 'schema:FoodEstablishment', 'scnu:WeekendOpenFacility')에 속하는 개체 id. 추론 결과 기준."""
        return sorted({_local(x) for x in self.closure.subjects(RDF.type, self._cls(curie)) if _local(x)})

    def has_type(self, eid: str, curie: str) -> bool:
        return (self._u(eid), RDF.type, self._cls(curie)) in self.closure

    def explain_type(self, eid: str, curie: str) -> list[str]:
        """eid 가 curie 클래스에 속하는 이유: 자료의 종류 → 하위클래스, 또는 정의된 클래스의 조건."""
        return self._why(self._u(eid), self._cls(curie), 0) or [f"[추론] {self.names.get(eid, eid)} a {curie}"]

    def _why(self, x, c, depth) -> list[str] | None:
        if depth > 6 or (x, RDF.type, c) not in self.closure:
            return None
        if (x, RDF.type, c) in self.asserted:
            return [f"[자료] {self._n(x)} a {self._n(c)}"]
        for d in self.asserted.subjects(RDFS.subClassOf, c):  # 하위클래스
            r = self._why(x, d, depth + 1)
            if r:
                return r + [f"[하위클래스] {self._n(d)} ⊑ {self._n(c)} ⇒ {self._n(x)} a {self._n(c)}"]
        for e in self.asserted.objects(c, OWL.equivalentClass):  # 정의된 클래스
            r = self._why_expr(x, e, depth + 1)
            if r is not None:
                return r + [f"[정의] {self._n(c)} 의 조건을 만족 ⇒ {self._n(x)} a {self._n(c)}"]
        return None

    def _why_expr(self, x, e, depth) -> list[str] | None:
        g = self.asserted
        if not isinstance(e, BNode):
            return self._why(x, e, depth)
        inter = g.value(e, OWL.intersectionOf)
        if inter is not None:
            out = []
            for part in Collection(g, inter):
                r = self._why_expr(x, part, depth + 1)
                if r is None:
                    return None
                out += r
            return out
        union = g.value(e, OWL.unionOf)
        if union is not None:
            for part in Collection(g, union):
                r = self._why_expr(x, part, depth + 1)
                if r is not None:
                    return r
            return None
        prop = g.value(e, OWL.onProperty)
        pn = self._n(prop).split(":")[-1].split("/")[-1].split("#")[-1]
        v = g.value(e, OWL.hasValue)
        if v is not None:
            return [f"[자료] {self._n(x)} {pn} {self._n(v)}"] if (x, prop, v) in self.closure else None
        f = g.value(e, OWL.someValuesFrom)
        if f is not None:
            for y in self.closure.objects(x, prop):
                r = self._why_expr(y, f, depth + 1)
                if r is not None:
                    return [f"[자료] {self._n(x)} {pn} {self._n(y)}"] + r + (
                        [f"[정의] {self._n(f)} 의 조건을 만족 ⇒ {self._n(y)} a {self._n(f)}"] if not isinstance(f, BNode) and
                        not any(l.endswith(f"a {self._n(f)}") for l in r) else [])
        return None

    # ---- 일관성 ----
    def _check_disjoint(self) -> list[str]:
        bad = []
        for a, b in self.asserted.subject_objects(OWL.disjointWith):
            both = set(self.closure.subjects(RDF.type, a)) & set(self.closure.subjects(RDF.type, b))
            bad += [f"{self.names.get(_local(x), x)}: {_local(a)} 이면서 {_local(b)}" for x in both]
        return bad
