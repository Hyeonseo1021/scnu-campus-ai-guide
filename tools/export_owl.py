"""campus.yaml 을 OWL 온톨로지(Turtle)로 내보낸다.

데이터는 계속 YAML 하나로 관리하고(사람이 고치기 쉬움), 표준 형식이 필요할 때 이 스크립트로 OWL 을 만든다.
  - TBox(스키마): 클래스·속성·공리(역관계, 이행성, 함수형, 서로소)
  - ABox(개체): 건물·구역·시설·부서·학사조직·절차·학사일정 + 권한(행동) 온톨로지
표준 어휘 재사용: rdfs/skos(이름·별칭), schema.org(전화·운영시간), WGS84(좌표), Dublin Core(출처).

실행:  .venv\\Scripts\\python.exe -m tools.export_owl            -> ontology/campus.ttl
같은 Turtle 을 키오스크가 실행할 때 ontology/campus/reasoner.py 가 추론기에 넣는다.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology"))
from campus.data import load_yaml, validate  # noqa: E402
from campus.owl import export  # noqa: E402


def main():
    data = load_yaml(ROOT / "ontology" / "campus.yaml")
    report = validate(data)
    if not report.ok:
        raise SystemExit("campus.yaml 검증 실패: " + "; ".join(report.errors[:5]))
    actions = yaml.safe_load((ROOT / "ontology" / "campus" / "action_ontology.yaml").read_text(encoding="utf-8"))
    path = ROOT / "ontology" / "campus.ttl"
    path.write_text(export(data, actions), encoding="utf-8")
    print(f"{path} 를 만들었습니다.")


if __name__ == "__main__":
    main()
