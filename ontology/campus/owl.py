"""campus.yaml 을 OWL 2 온톨로지(Turtle)로 만든다.

키오스크는 실행할 때 이 Turtle 을 reasoner.py 의 OWL 2 RL 추론기에 넣어 역관계·연쇄 관계를 추론하고,
tools/export_owl.py 는 같은 내용을 ontology/campus.ttl 파일로 저장한다.
  - TBox(스키마): 클래스·속성·공리(역관계, 이행성, 함수형, 서로소, 연쇄 속성)
  - ABox(개체): 건물·구역·시설·부서·학사조직·절차·학사일정 + 권한(행동) 온톨로지
표준 어휘 재사용: rdfs/skos(이름·별칭), schema.org(전화·운영시간), WGS84(좌표), Dublin Core(출처).
"""
from __future__ import annotations

import json


# 온톨로지 IRI: GitHub Pages 주소(github.com/Hyeonseo1021/scnu-campus-ai-guide).
# 이 주소를 열면 ontology/index.html(안내)과 ontology/campus.ttl 이 나온다
ONTOLOGY_IRI = "https://hyeonseo1021.github.io/scnu-campus-ai-guide/ontology"
BASE = ONTOLOGY_IRI + "#"
DAY = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday",
       "sat": "Saturday", "sun": "Sunday"}
# 시설 종류: schema.org 클래스 계층을 재사용(없는 것만 scnu:). 값 = (한국어 이름, 상위 클래스)
# 데이터(campus.yaml facilities.type)에는 가장 구체적인 종류 하나만 적고, 상위 클래스 소속은 추론기가 만든다.
FACILITY_TYPES = {
    "schema:FoodEstablishment": ("먹을 곳", None),
    "schema:Restaurant": ("식당", "schema:FoodEstablishment"),
    "schema:FastFoodRestaurant": ("패스트푸드점", "schema:FoodEstablishment"),
    "schema:CafeOrCoffeeShop": ("카페", "schema:FoodEstablishment"),
    "schema:Store": ("가게", None),
    "schema:ConvenienceStore": ("편의점·매점", "schema:Store"),
    "schema:GroceryStore": ("식료품점", "schema:Store"),
    "schema:BookStore": ("서점", "schema:Store"),
    "schema:FinancialService": ("금융", None),
    "schema:BankOrCreditUnion": ("은행", "schema:FinancialService"),
    "schema:MedicalClinic": ("보건·진료", None),
    "schema:HairSalon": ("이발·미용", None),
    "schema:SportsActivityLocation": ("운동 시설", None),
    "schema:ExerciseGym": ("체력단련실", "schema:SportsActivityLocation"),
    "schema:GolfCourse": ("골프 연습장", "schema:SportsActivityLocation"),
    "schema:EventVenue": ("강당·공연장", None),
    "scnu:PrintingService": ("복사·출력", None),
    "scnu:CounselingService": ("상담", None),
    "scnu:Lounge": ("휴게실", None),
    "scnu:StudySpace": ("열람·공부 공간", None),
    "scnu:LibraryService": ("도서관 서비스", None),
    "scnu:ComputerLab": ("컴퓨터실", None),
    "scnu:ExhibitionSpace": ("전시실", None),
    "scnu:MealProgram": ("식사 지원 프로그램", None),
}
UNIT_CLASS = {"school": "School", "college": "College", "department": "AcademicDepartment", "major": "Major"}

TBOX = """
<https://hyeonseo1021.github.io/scnu-campus-ai-guide/ontology> a owl:Ontology ;
    rdfs:label "국립순천대 캠퍼스 안내 키오스크 온톨로지"@ko , "SCNU campus kiosk ontology"@en ;
    rdfs:comment "ontology/campus.yaml 에서 tools/export_owl.py 로 생성. 키오스크 답변은 이 개체·관계에서만 사실을 가져오고 근거 검증(G1~G3)을 통과해야 한다."@ko ;
    dct:source "국립순천대학교 홈페이지(캠퍼스맵·전화번호안내·학사안내·학사일정·공지사항), 2026-12 확인"@ko .

#################### 클래스 ####################
scnu:Place a owl:Class ; rdfs:label "장소"@ko , "Place"@en .
scnu:Building a owl:Class ; rdfs:subClassOf scnu:Place ; rdfs:label "건물"@ko , "Building"@en .
scnu:Area a owl:Class ; rdfs:subClassOf scnu:Place ; rdfs:label "구역(여러 건물 묶음)"@ko , "Area"@en .
scnu:Facility a owl:Class ; rdfs:subClassOf scnu:Place ; rdfs:label "시설"@ko , "Facility"@en .
scnu:Room a owl:Class ; rdfs:subClassOf scnu:Place ; rdfs:label "강의실·호실"@ko , "Room"@en .
scnu:Building owl:disjointWith scnu:Facility , scnu:Area , scnu:Room .

scnu:OrganizationalUnit a owl:Class ; rdfs:label "조직"@ko , "Organizational unit"@en .
scnu:AdministrativeOffice a owl:Class ; rdfs:subClassOf scnu:OrganizationalUnit ; rdfs:label "행정부서"@ko , "Administrative office"@en .
scnu:AcademicUnit a owl:Class ; rdfs:subClassOf scnu:OrganizationalUnit ; rdfs:label "학사조직"@ko , "Academic unit"@en .
scnu:School a owl:Class ; rdfs:subClassOf scnu:AcademicUnit ; rdfs:label "스쿨"@ko , "School"@en .
scnu:College a owl:Class ; rdfs:subClassOf scnu:AcademicUnit ; rdfs:label "단과대학"@ko , "College"@en .
scnu:AcademicDepartment a owl:Class ; rdfs:subClassOf scnu:AcademicUnit ; rdfs:label "학과"@ko , "Department"@en .
scnu:Major a owl:Class ; rdfs:subClassOf scnu:AcademicUnit ; rdfs:label "전공"@ko , "Major"@en .
scnu:OrganizationalUnit owl:disjointWith scnu:Place .

scnu:Procedure a owl:Class ; rdfs:label "행정 절차"@ko , "Procedure"@en .
scnu:CalendarEvent a owl:Class ; rdfs:label "학사일정"@ko , "Academic calendar event"@en .
scnu:Closure a owl:Class ; rdfs:label "휴업 기간"@ko , "Closure period"@en .
scnu:Action a owl:Class ; rdfs:label "도우미 행동"@ko , "Assistant action"@en .
scnu:Document a owl:Class ; rdfs:subClassOf schema:DigitalDocument ; rdfs:label "안내 문서(RAG 대상)"@ko , "Guide document"@en ;
    rdfs:comment "학교 홈페이지의 긴 안내 글. 온톨로지는 문서의 주제(about)와 낸 곳(publishedBy)만 갖고, 본문은 RAG 가 검색한다."@ko .
scnu:Document owl:disjointWith scnu:Place , scnu:OrganizationalUnit , scnu:Procedure .
scnu:PermissionTier a owl:Class ; rdfs:label "권한 등급"@ko , "Permission tier"@en .
scnu:Service a owl:Class ; rdfs:subClassOf schema:Service ; rdfs:label "업무(문의 창구)"@ko , "Service"@en ;
    rdfs:comment "등록금 문의·주차관리처럼 사람들이 부서 이름 대신 일로 찾는 것. 번호는 담당 부서 전화번호안내에 적힌 업무별 번호."@ko .
scnu:Service owl:disjointWith scnu:Place , scnu:OrganizationalUnit , scnu:Procedure .

#################### 객체 속성 ####################
scnu:locatedIn a owl:ObjectProperty , owl:FunctionalProperty ;
    rdfs:label "~에 있다"@ko ; rdfs:range scnu:Building ;
    rdfs:comment "시설·부서·학과 사무실이 있는 건물. 한 곳에 하나의 건물(함수형)."@ko .
scnu:contains a owl:ObjectProperty ; owl:inverseOf scnu:locatedIn ; rdfs:label "~을 포함한다"@ko ;
    rdfs:domain scnu:Building .
scnu:hasMember a owl:ObjectProperty ; rdfs:domain scnu:Area ; rdfs:range scnu:Building ; rdfs:label "구역의 건물"@ko .
scnu:memberOf a owl:ObjectProperty ; owl:inverseOf scnu:hasMember ; rdfs:label "~구역에 속한다"@ko .
scnu:mainBuilding a owl:ObjectProperty , owl:FunctionalProperty ; rdfs:subPropertyOf scnu:hasMember ;
    rdfs:domain scnu:Area ; rdfs:range scnu:Building ; rdfs:label "대표 건물"@ko .
scnu:hasOffice a owl:ObjectProperty ; rdfs:domain scnu:Area ; rdfs:range scnu:OrganizationalUnit ; rdfs:label "담당 사무실"@ko .
scnu:partOf a owl:ObjectProperty , owl:TransitiveProperty ;
    rdfs:domain scnu:OrganizationalUnit ; rdfs:range scnu:OrganizationalUnit ; rdfs:label "~에 속한다(조직)"@ko ;
    rdfs:comment "전공 -> 스쿨/단과대학, 팀 -> 과 -> 처. 이행적(transitive): 주차관리실 partOf 총무과, 총무과 partOf 사무국 => 주차관리실 partOf 사무국."@ko .
scnu:hasPart a owl:ObjectProperty ; owl:inverseOf scnu:partOf ; rdfs:label "~을 둔다(조직)"@ko .
scnu:handledBy a owl:ObjectProperty , owl:FunctionalProperty ;
    rdfs:domain scnu:Procedure ; rdfs:range scnu:OrganizationalUnit ; rdfs:label "담당 부서"@ko .
scnu:handles a owl:ObjectProperty ; owl:inverseOf scnu:handledBy ; rdfs:label "~을 담당한다"@ko .
scnu:provider a owl:ObjectProperty , owl:FunctionalProperty ; rdfs:subPropertyOf schema:provider ;
    rdfs:domain scnu:Service ; rdfs:range scnu:OrganizationalUnit ; rdfs:label "업무를 맡은 부서"@ko .
scnu:offers a owl:ObjectProperty ; owl:inverseOf scnu:provider ; rdfs:label "~ 업무를 맡는다"@ko .
scnu:hasPeriod a owl:ObjectProperty ; rdfs:domain scnu:Procedure ; rdfs:range scnu:CalendarEvent ; rdfs:label "신청 기간"@ko .
scnu:mentionsPlace a owl:ObjectProperty ; rdfs:domain scnu:Procedure ; rdfs:label "절차가 안내하는 장소"@ko .
scnu:hasStep a owl:ObjectProperty ; rdfs:domain scnu:Procedure ; rdfs:label "절차 단계(순서·내용)"@ko .
scnu:hasClosure a owl:ObjectProperty ; rdfs:range scnu:Closure ; rdfs:label "휴업 기간"@ko .
scnu:permissionTier a owl:ObjectProperty , owl:FunctionalProperty ; rdfs:domain scnu:Action ; rdfs:range scnu:PermissionTier ; rdfs:label "권한 등급"@ko .

scnu:about a owl:ObjectProperty ; rdfs:subPropertyOf schema:about ; rdfs:domain scnu:Document ; rdfs:label "문서의 주제"@ko .
scnu:subjectOf a owl:ObjectProperty ; owl:inverseOf scnu:about ; rdfs:label "~을 다룬 문서"@ko .
scnu:publishedBy a owl:ObjectProperty ; rdfs:domain scnu:Document ; rdfs:label "문서를 낸 곳(담당)"@ko .
scnu:publishes a owl:ObjectProperty ; owl:inverseOf scnu:publishedBy ; rdfs:label "~이 낸 문서"@ko .
scnu:relevantDocument a owl:ObjectProperty ; rdfs:label "찾아볼 문서(RAG 검색 범위)"@ko ;
    rdfs:comment "개체에 관한 문서(subjectOf) + 개체가 낸 문서(publishes) + 상위 조직의 문서(partOf 연쇄). RAG 는 이 범위에서만 찾는다."@ko .
scnu:subjectOf rdfs:subPropertyOf scnu:relevantDocument .
scnu:publishes rdfs:subPropertyOf scnu:relevantDocument .
scnu:inheritedDocument a owl:ObjectProperty ; rdfs:subPropertyOf scnu:relevantDocument ; rdfs:label "상위 조직의 문서"@ko ;
    owl:propertyChainAxiom ( scnu:partOf scnu:relevantDocument ) .

#################### 연쇄 속성(property chain): 키오스크가 실행 중 추론기로 만든다 ####################
scnu:areaContains a owl:ObjectProperty ; rdfs:label "구역 안에 있다"@ko ;
    owl:propertyChainAxiom ( scnu:hasMember scnu:contains ) ;
    rdfs:comment "구역의 건물(hasMember)이 포함하는(contains) 것 = 구역 안에 있는 것. 데이터에는 적지 않는다."@ko .
scnu:processedIn a owl:ObjectProperty ; rdfs:label "절차를 처리하는 건물"@ko ;
    owl:propertyChainAxiom ( scnu:handledBy scnu:locatedIn ) ;
    rdfs:comment "절차의 담당 부서(handledBy)가 있는 건물(locatedIn)."@ko .
scnu:usesBuilding a owl:ObjectProperty ; rdfs:label "소속 조직의 사무실이 있는 건물"@ko ;
    owl:propertyChainAxiom ( scnu:hasPart scnu:locatedIn ) ;
    rdfs:comment "스쿨·대학이 둔(hasPart, partOf 의 역관계) 학과·전공의 사무실 건물. 역관계 추론 위에 연쇄 추론을 한 번 더 한다."@ko .

#################### 조건으로 정의한 클래스(defined class): 추론기가 개체를 자동 분류한다 ####################
scnu:WeekendHours a owl:Class ; rdfs:label "주말 운영시간"@ko ;
    owl:equivalentClass [ a owl:Class ; owl:unionOf (
        [ a owl:Restriction ; owl:onProperty schema:dayOfWeek ; owl:hasValue schema:Saturday ]
        [ a owl:Restriction ; owl:onProperty schema:dayOfWeek ; owl:hasValue schema:Sunday ] ) ] ;
    rdfs:comment "토요일 또는 일요일이 든 운영시간 = 주말 운영시간."@ko .
scnu:WeekendOpenFacility a owl:Class ; rdfs:label "주말에 여는 시설"@ko ;
    owl:equivalentClass [ a owl:Class ; owl:intersectionOf ( scnu:Facility
        [ a owl:Restriction ; owl:onProperty schema:openingHoursSpecification ; owl:someValuesFrom scnu:WeekendHours ] ) ] ;
    rdfs:comment "주말 운영시간이 하나라도 있는 시설. 데이터에는 적지 않고 추론기가 분류한다."@ko .

#################### 데이터 속성 ####################
scnu:floor a owl:DatatypeProperty , owl:FunctionalProperty ; rdfs:range xsd:integer ; rdfs:label "층(지하는 음수)"@ko .
scnu:room a owl:DatatypeProperty ; rdfs:range xsd:string ; rdfs:label "호실"@ko .
scnu:mapCode a owl:DatatypeProperty , owl:FunctionalProperty ; rdfs:domain scnu:Building ; rdfs:range xsd:string ; rdfs:label "캠퍼스맵 번호"@ko .
scnu:zone a owl:DatatypeProperty ; rdfs:domain scnu:Building ; rdfs:range xsd:string ; rdfs:label "캠퍼스 구역 문자"@ko .
scnu:vrTour a owl:DatatypeProperty ; rdfs:range xsd:anyURI ; rdfs:label "360 VR 투어"@ko .
scnu:homepage a owl:DatatypeProperty ; rdfs:range xsd:anyURI ; rdfs:label "홈페이지"@ko .
scnu:detailUrl a owl:DatatypeProperty ; rdfs:range xsd:anyURI ; rdfs:label "자세한 안내 문서(RAG 대상)"@ko .
scnu:officialEnglishName a owl:DatatypeProperty ; rdfs:range xsd:boolean ; rdfs:label "영어 이름이 학교 공식인가"@ko .
scnu:officeMatch a owl:DatatypeProperty ; rdfs:range xsd:string ; rdfs:label "학과 사무실 위치 근거(exact/old/guess/confirmed)"@ko .
scnu:note a owl:DatatypeProperty ; rdfs:range xsd:string ; rdfs:label "안내 메모"@ko .
scnu:hoursNote a owl:DatatypeProperty ; rdfs:range xsd:string ; rdfs:label "요일 없이 공지된 운영시간"@ko .
scnu:price a owl:DatatypeProperty ; rdfs:range xsd:string ; rdfs:label "가격"@ko .
scnu:servedAt a owl:ObjectProperty , owl:FunctionalProperty ; rdfs:domain scnu:MealProgram ; rdfs:range scnu:Facility ;
    rdfs:label "~에서 제공된다"@ko ; rdfs:comment "프로그램(예: 천원의 아침밥)을 제공하는 시설."@ko .
scnu:step a owl:DatatypeProperty ; rdfs:domain scnu:Procedure ; rdfs:range xsd:string ; rdfs:label "절차 단계"@ko .
scnu:stepOrder a owl:DatatypeProperty ; rdfs:range xsd:integer ; rdfs:label "단계 순서"@ko .
scnu:requiredDocument a owl:DatatypeProperty ; rdfs:domain scnu:Procedure ; rdfs:range xsd:string ; rdfs:label "필요 서류"@ko .
scnu:startDate a owl:DatatypeProperty , owl:FunctionalProperty ; rdfs:range xsd:date ; rdfs:label "시작일"@ko .
scnu:endDate a owl:DatatypeProperty , owl:FunctionalProperty ; rdfs:range xsd:date ; rdfs:label "종료일"@ko .
scnu:scope a owl:DatatypeProperty ; rdfs:domain scnu:Action ; rdfs:range xsd:string ; rdfs:label "정보 범위(public/personal/admin)"@ko .

#################### 권한 등급 ####################
"""


def lit(s, lang: str | None = None) -> str:
    out = json.dumps(str(s), ensure_ascii=False)
    return f"{out}@{lang}" if lang else out


def typed(v, dtype: str) -> str:
    return f"{lit(v)}^^xsd:{dtype}"


def subject(eid: str, cls: str, props: list[str]) -> str:
    body = " ;\n    ".join([f"a {cls}", *props])
    return f"scnu:{eid} {body} .\n"


def common(e: dict) -> list[str]:
    p = [f"rdfs:label {lit(e['name'], 'ko')}"]
    if e.get("nameEn"):
        p.append(f"rdfs:label {lit(e['nameEn'], 'en')}")
        p.append(f"scnu:officialEnglishName {typed(str(e.get('nameEnOfficial', True)).lower(), 'boolean')}")
    p += [f"skos:altLabel {lit(a, 'ko')}" for a in e.get("aliases") or []]
    if e.get("source"):
        p.append(f"dct:source {lit(e['source'], 'ko')}")
    if e.get("note"):
        p.append(f"scnu:note {lit(e['note'], 'ko')}")
    if e.get("description"):  # 학과 홈페이지 소개 문장 (schema.org 의 description)
        p.append(f"schema:description {lit(e['description'], 'ko')}")
    if e.get("summary"):  # description 을 줄인 한 줄 소개
        p.append(f"schema:disambiguatingDescription {lit(e['summary'], 'ko')}")
    if e.get("phone"):
        p.append(f"schema:telephone {lit(e['phone'])}")
    if e.get("homepage"):
        p.append(f"scnu:homepage {typed(e['homepage'], 'anyURI')}")
    if e.get("hoursNote"):
        p.append(f"scnu:hoursNote {lit(e['hoursNote'], 'ko')}")
    if e.get("building"):
        p.append(f"scnu:locatedIn scnu:{e['building']}")
    if e.get("floor") is not None:
        p.append(f"scnu:floor {e['floor']}")
    if e.get("room"):
        p.append(f"scnu:room {lit(e['room'])}")
    return p


def hours_and_closures(eid: str, e: dict) -> tuple[list[str], list[str]]:
    props, extra = [], []
    for i, h in enumerate(e.get("hours") or [], 1):
        node = f"scnu:{eid}__hours{i}"
        props.append(f"schema:openingHoursSpecification {node}")
        days = " , ".join(f"schema:{DAY[d]}" for d in h["days"])
        extra.append(f"{node} a schema:OpeningHoursSpecification ;\n    schema:dayOfWeek {days} ;\n"
                     f"    schema:opens {typed(h['open'] + ':00', 'time')} ;\n    schema:closes {typed(h['close'] + ':00', 'time')} .\n")
    for i, c in enumerate(e.get("closures") or [], 1):
        node = f"scnu:{eid}__closure{i}"
        props.append(f"scnu:hasClosure {node}")
        p = [f"scnu:startDate {typed(c['start'], 'date')}"]
        if c.get("end"):
            p.append(f"scnu:endDate {typed(c['end'], 'date')}")
        if c.get("note"):
            p.append(f"scnu:note {lit(c['note'], 'ko')}")
        extra.append(subject(node.split(":", 1)[1], "scnu:Closure", p))
    return props, extra


def export(data: dict, actions: dict) -> str:
    out = ["@prefix scnu: <%s> ." % BASE,
           "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
           "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
           "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
           "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
           "@prefix skos: <http://www.w3.org/2004/02/skos/core#> .",
           "@prefix schema: <https://schema.org/> .",
           "@prefix geo: <http://www.w3.org/2003/01/geo/wgs84_pos#> .",
           "@prefix dct: <http://purl.org/dc/terms/> .", TBOX]
    for tier, desc in actions["tiers"].items():
        out.append(subject(f"tier_{tier}", "scnu:PermissionTier", [f"rdfs:label {lit(tier)}", f"rdfs:comment {lit(desc, 'ko')}"]))
    out.append("#################### 시설 종류 (schema.org 계층 재사용) ####################\n")
    for cls, (ko, parent) in FACILITY_TYPES.items():
        out.append(f"{cls} a owl:Class ; rdfs:label {lit(ko, 'ko')}" + (f" ; rdfs:subClassOf {parent}" if parent else "") + " .")
    out.append("")
    out.append("#################### 행동(권한) 온톨로지: action_ontology.yaml ####################\n")
    for name, a in actions["actions"].items():
        out.append(subject(f"action_{name}", "scnu:Action", [
            f"rdfs:label {lit(name)}", f"scnu:permissionTier scnu:tier_{a['tier']}",
            f"scnu:scope {lit(a.get('scope', ''))}", f"rdfs:comment {lit(a.get('description', ''), 'ko')}"]))

    out.append("#################### 건물 ####################\n")
    for e in data.get("buildings") or []:
        p = common(e)
        if e.get("mapCode"):
            p.append(f"scnu:mapCode {lit(e['mapCode'])}")
        if e.get("zone"):
            p.append(f"scnu:zone {lit(e['zone'])}")
        if e.get("lat") is not None:
            p += [f"geo:lat {typed(e['lat'], 'decimal')}", f"geo:long {typed(e['lng'], 'decimal')}"]
        if e.get("vrUrl"):
            p.append(f"scnu:vrTour {typed(e['vrUrl'], 'anyURI')}")
        out.append(subject(e["id"], "scnu:Building", p))

    out.append("#################### 구역 ####################\n")
    for e in data.get("areas") or []:
        p = [x for x in common(e) if not x.startswith("scnu:locatedIn")]
        p += [f"scnu:hasMember scnu:{m}" for m in e["members"]]
        p.append(f"scnu:mainBuilding scnu:{e['building']}")
        if e.get("office"):
            p.append(f"scnu:hasOffice scnu:{e['office']}")
        out.append(subject(e["id"], "scnu:Area", p))

    for sec, cls in (("facilities", "scnu:Facility"), ("rooms", "scnu:Room"), ("departments", "scnu:AdministrativeOffice")):
        out.append(f"#################### {sec} ####################\n")
        for e in data.get(sec) or []:
            hp, extra = hours_and_closures(e["id"], e)
            types = cls + (f" , {e['type']}" if e.get("type") else "")  # 시설 종류(가장 구체적인 것 하나)
            p = common(e) + hp
            if e.get("partOf"):
                p.append(f"scnu:partOf scnu:{e['partOf']}")
            if e.get("servedAt"):
                p.append(f"scnu:servedAt scnu:{e['servedAt']}")
            if e.get("price"):
                p.append(f"scnu:price {lit(e['price'], 'ko')}")
            out.append(subject(e["id"], types, p))
            out += extra

    out.append("#################### 학사조직 ####################\n")
    for e in data.get("academic_units") or []:
        p = common(e)
        if e.get("partOf"):
            p.append(f"scnu:partOf scnu:{e['partOf']}")
        if e.get("officeMatch"):
            p.append(f"scnu:officeMatch {lit(e['officeMatch'])}")
        out.append(subject(e["id"], "scnu:" + UNIT_CLASS.get(e.get("unitType"), "AcademicUnit"), p))

    out.append("#################### 학사일정 ####################\n")
    for e in data.get("calendar") or []:
        p = common(e) + [f"scnu:startDate {typed(e['start'], 'date')}", f"scnu:endDate {typed(e['end'], 'date')}"]
        out.append(subject(e["id"], "scnu:CalendarEvent", p))

    out.append("#################### 절차 ####################\n")
    for e in data.get("procedures") or []:
        p = common(e) + [f"scnu:handledBy scnu:{e['department']}"]
        if e.get("period"):
            p.append(f"scnu:hasPeriod scnu:{e['period']}")
        p += [f"scnu:mentionsPlace scnu:{x}" for x in e.get("places") or []]
        p += [f"scnu:requiredDocument {lit(d, 'ko')}" for d in e.get("documents") or []]
        if e.get("url"):
            p.append(f"scnu:detailUrl {typed(e['url'], 'anyURI')}")
        steps = []
        for i, s in enumerate(e["steps"], 1):
            steps.append(f"[ scnu:stepOrder {i} ; scnu:step {lit(s, 'ko')} ]")
        p.append("scnu:hasStep " + " ,\n        ".join(steps))
        out.append(subject(e["id"], "scnu:Procedure", p))

    out.append("#################### 업무(문의 창구) ####################\n")
    for e in data.get("services") or []:
        p = [f"rdfs:label {lit(e['name'], 'ko')}", f"scnu:provider scnu:{e['provider']}",
             f"schema:telephone {lit(e['phone'])}"] + [f"skos:altLabel {lit(w, 'ko')}" for w in e.get("words") or []]
        out.append(subject(e["id"], "scnu:Service", p))

    out.append("#################### 안내 문서(RAG): documents.yaml ####################\n")
    for d in data.get("documents") or []:
        p = [f"rdfs:label {lit(d['title'], 'ko')}", f"schema:url {typed(d['url'], 'anyURI')}"]
        p += [f"scnu:about scnu:{x}" for x in d.get("about") or []]
        p += [f"scnu:publishedBy scnu:{x}" for x in d.get("publishedBy") or []]
        if d.get("updated"):
            p.append(f"dct:modified {typed(d['updated'], 'date')}")
        if d.get("path"):
            p.append(f"dct:subject {lit(d['path'], 'ko')}")
        out.append(subject(d["id"], "scnu:Document", p))
    return "\n".join(out)
