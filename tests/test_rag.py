"""온톨로지-RAG 경계 시험. LM Studio 없이 돈다(LLM 은 ScriptedLLM, 임베딩 서버가 없으면 BM25 만).

확인하는 것
  - 문서가 온톨로지 개체(scnu:Document)로 들어가고, 검색 범위(relevantDocument)를 추론기가 만든다.
  - RAG 답은 문서에 그대로 있는 근거 문장과 문서에 있는 숫자만 쓴다. 아니면 답하지 않는다.
  - 온톨로지가 아는 질문은 RAG 로 가지 않는다(경계).
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology"))

from campus.answer import Assistant  # noqa: E402
from campus.data import load_yaml, validate  # noqa: E402
from campus.llm import ScriptedLLM  # noqa: E402
from campus.ontology import Campus  # noqa: E402
from campus.rag import RAG  # noqa: E402


def reply(answer, quote, chunk=0):
    return json.dumps({"answer": answer, "chunk": chunk, "quote": quote}, ensure_ascii=False)


# 학교 원문(ontology/docs)은 공개 저장소에 없다. tools/crawl_docs 로 받은 뒤에만 RAG 시험을 돈다
HAS_DOCS = any(p.name != "README.md" for p in (ROOT / "ontology" / "docs").glob("*.md"))


@unittest.skipUnless(HAS_DOCS, "ontology/docs 가 비어 있음: python -m tools.crawl_docs 로 받은 뒤 시험")
class RagBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = load_yaml(str(ROOT / "ontology" / "campus.yaml"))
        assert validate(data).ok
        cls.campus = Campus(data)
        cls.R = cls.campus.reasoner

    def rag(self, *answers):
        r = RAG(self.campus, ScriptedLLM(list(answers)))
        r.search.embedder = None
        r.search.vecs = None  # 시험은 BM25 만(임베딩 서버에 기대지 않음)
        return r

    def test_documents_are_ontology_individuals(self):
        self.assertGreaterEqual(len(self.campus.data["documents"]), 40)
        self.assertEqual(self.R.inconsistencies, [])

    def test_scope_is_inferred(self):
        # 자료: 문서 about 휴학 신청 → 추론: 휴학 신청 relevantDocument 문서 (역관계 + 하위속성)
        self.assertIn("doc_haksa_1311", self.R.objects("proc_leave", "relevantDocument"))
        self.assertTrue(self.R.is_inferred("proc_leave", "relevantDocument", "doc_haksa_1311"))
        # 자료: 주차관리실 partOf 총무과, 통학버스 문서 publishedBy 총무과 → 추론(연쇄): 주차관리실의 검색 범위에 통학버스
        self.assertIn("doc_haksa_1353", self.R.objects("parking_office", "relevantDocument"))

    def test_grounded_answer_is_accepted(self):
        quote = "휴학기간은 통산 8학기(편입학생은 4학기), 1회 휴학기간은 2학기(1년) 이내로 한다."
        r = self.rag(reply("휴학은 통산 8학기까지 할 수 있어요.", quote))
        a = r.answer("휴학 최대 몇 학기까지 돼?", ["proc_leave"])
        self.assertIsNotNone(a, r.last)
        self.assertEqual(a.doc, "doc_haksa_1311")
        self.assertIn("[역관계]", " ".join(a.reasoning))

    def test_number_not_in_document_is_rejected(self):
        quote = "휴학기간은 통산 8학기(편입학생은 4학기), 1회 휴학기간은 2학기(1년) 이내로 한다."
        r = self.rag(reply("휴학은 통산 10학기까지 할 수 있어요.", quote))
        self.assertIsNone(r.answer("휴학 최대 몇 학기까지 돼?", ["proc_leave"]))
        self.assertIn("숫자", r.last["rejected"])

    def test_quote_not_in_document_is_rejected(self):
        r = self.rag(reply("휴학은 언제든 할 수 있어요.", "휴학은 언제든지 신청할 수 있다."))
        self.assertIsNone(r.answer("휴학 언제든 돼?", ["proc_leave"]))

    def test_no_answer_when_llm_says_null(self):
        r = self.rag(json.dumps({"answer": None, "chunk": None, "quote": None}))
        self.assertIsNone(r.answer("휴학 신청 시 학자금 대출은 어떻게 돼?", ["proc_leave"]))

    def test_assistant_uses_rag_only_for_what_ontology_lacks(self):
        quote = "학생증을 반드시 제시하여야 승차가 가능합니다."
        r = self.rag(reply("학생증을 반드시 제시해야 승차가 가능해요.", quote))
        a = Assistant(self.campus, kiosk="e1_student_union", rag=r)
        # 온톨로지가 아는 것: RAG 를 부르지 않는다(ScriptedLLM 답을 쓰지 않음)
        loc = a.answer("도서관 어디야?")
        self.assertEqual(loc.intent, "LOCATION")
        self.assertEqual(len(r.llm.prompts), 0)
        # 온톨로지에 없는 설명: 문서에서 답하고, 문의처는 온톨로지 값
        doc = a.answer("통학버스 탈 때 뭐 필요해?")
        self.assertEqual((doc.status, doc.intent), ("ok", "DOCUMENT"), doc.text)
        self.assertIn("학생증", doc.text)
        self.assertIn("061-750-", doc.text)
        self.assertEqual(doc.extra["doc"]["title"], "통학버스")

    def test_answer_about_other_topic_is_rejected(self):
        # 근거 문장은 문서에 그대로 있지만 질문의 핵심 낱말('이의신청')이 그 문서에 없다: 관련 문서로 대신 답하지 않는다
        quote = "재이수는 기 이수 성적이 C+ 이하인 교과목에 한해 가능하며"
        r = self.rag(reply("성적이 C+ 이하인 교과목은 재이수할 수 있어요.", quote))
        self.assertIsNone(r.answer("성적 이의신청 할 수 있어?", []))
        self.assertIn("핵심 낱말", r.last.get("rejected", ""), r.last)

    def test_question_back_is_rejected(self):
        # "등록금반환신청서가 있나요?": 되묻는 말은 답이 아니다
        quote = "재이수는 기 이수 성적이 C+ 이하인 교과목에 한해 가능하며"
        r = self.rag(reply("재이수 신청서가 있나요?", quote))
        self.assertIsNone(r.answer("재이수 할 수 있어?", []))
        self.assertIn("되묻는", r.last.get("rejected", ""), r.last)

    def test_school_name_not_in_quote_is_rejected(self):
        # 근거 문장에 없는 전공 이름을 답에 덧붙이면 화면의 근거로 확인할 수 없다
        quote = "재이수는 기 이수 성적이 C+ 이하인 교과목에 한해 가능하며"
        r = self.rag(reply("스마트농업전공은 성적이 C+ 이하인 교과목을 재이수할 수 있어요.", quote))
        self.assertIsNone(r.answer("재이수 할 수 있어?", []))
        self.assertIn("학교 이름", r.last.get("rejected", ""), r.last)

    def test_key_words(self):
        from campus.rag import key_words, word_in
        self.assertEqual(key_words("성적 이의신청 할 수 있어?"), [["성적"], ["이의신청"]])
        self.assertTrue(word_in("와이파이", "[SCNU WiFi]를 선택"))  # 표기 차이


class ParserAndAnswerFixes(unittest.TestCase):
    """전체 점검(83문항)에서 나온 문제의 회귀 시험. LLM 없이 규칙 파서/LLM 파서 후처리만 본다."""

    @classmethod
    def setUpClass(cls):
        data = load_yaml(str(ROOT / "ontology" / "campus.yaml"))
        cls.campus = Campus(data)
        cls.A = Assistant(cls.campus, kiosk="e1_student_union")

    def llm_parse(self, q, **data):
        from campus.nlu import LLMParser
        p = LLMParser(ScriptedLLM([json.dumps(data, ensure_ascii=False)]))
        return p.parse(q, self.A.linker, self.campus)

    def test_school_word_is_not_personal(self):
        from campus.nlu import PERSONAL_RE
        self.assertIsNone(PERSONAL_RE.search("교내장학금 종류"))
        self.assertIsNotNone(PERSONAL_RE.search("내 성적 알려줘"))

    def test_building_nickname(self):
        p = self.llm_parse("공대 3호관 어디 있어?", intent="LOCATION", mentions=["공대 3호관"])
        self.assertEqual(p.entities[:1], ["d4_eng3"])

    def test_calendar_by_partial_name(self):
        from campus.nlu import calendar_by_word
        import datetime as dt
        self.assertEqual(calendar_by_word(self.campus, ["등록금"], dt.date(2026, 12, 21)), "cal_2027_1_reg")

    def test_where_to_ask_goes_to_contact(self):
        p = self.llm_parse("장학금 문의 어디로 해?", intent="PROCEDURE_WHERE", mentions=["학생지원과"])
        self.assertEqual((p.intent, p.entities[:1]), ("CONTACT", ["student_support"]))

    def test_greeting(self):
        a = self.A.answer("안녕")
        self.assertEqual((a.status, a.intent), ("ok", "GREETING"))

    def test_nearest_with_hours_question(self):
        import datetime as dt
        a = self.A.answer("가까운 도서관 열람실 몇 시까지 해?", now=dt.datetime(2026, 12, 14, 10, 0))
        if a.intent == "NEAREST":
            self.assertIn("운영시간", a.text)


if __name__ == "__main__":
    unittest.main()
