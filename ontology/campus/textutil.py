"""한글 텍스트 도구: 정규화, 자모 분해, 조사 붙이기."""
from __future__ import annotations

import re

CHO = list("ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ")
JUNG = list("ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ")
JONG = [""] + list("ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ")


def normalize(s: str) -> str:
    """공백·기호를 지우고 소문자로. '학생 식당' -> '학생식당'."""
    return re.sub(r"[\W_]+", "", (s or "").lower())


ENDING_RE = re.compile(r"(이에요|예요|에요|이야|은요|는요|은|는|이|가|을|를|에|의|도|요|야)$")


def other_words(words: list[str], vocab: re.Pattern) -> list[str]:
    """어절 목록에서 vocab 에 통째로 맞는 어절(끝 조사·어미 하나는 떼고 봄)을 지우고 남은 어절.

    글자 단위로 지우면 '가격'의 '가'처럼 단어 속 글자까지 지워지므로 어절 단위로 비교한다.
    """
    out = []
    for w in words:
        base = ENDING_RE.sub("", w)
        if w and not (vocab.fullmatch(w) or not base or vocab.fullmatch(base)):
            out.append(w)
    return out


def to_jamo(text: str) -> tuple[str, list[int]]:
    """음절을 자모로 분해한다. 반환: (자모 문자열, 각 자모가 속한 원래 글자 위치).

    음성 인식 오류는 글자 전체가 아니라 자모 한두 개만 틀리는 경우가 많아서(식당->싯당)
    자모 단위로 비교하면 오인식을 더 잘 알아본다.
    """
    out: list[str] = []
    idx: list[int] = []
    for i, ch in enumerate(text):
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            parts = [CHO[code // 588], JUNG[(code % 588) // 28]]
            if code % 28:
                parts.append(JONG[code % 28])
            for p in parts:
                out.append(p)
                idx.append(i)
        else:
            out.append(ch)
            idx.append(i)
    return "".join(out), idx


def _last_jong(word: str) -> int | None:
    """마지막 글자의 받침 번호(0=없음). 한글/숫자가 아니면 None.
    끝의 괄호 설명은 건너뛴다: '허브센터(정주지원팀 소속)' 의 조사는 '허브센터' 에 맞춘다."""
    w = word.rstrip()
    if w.endswith(")") and "(" in w:
        w = w[:w.rindex("(")]
    for ch in reversed(w):
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            return code % 28
        if ch.isdigit():
            return 1 if ch in "013678" else 0  # 영·일·삼·육·칠·팔 은 받침 있음
    return None


def josa(word: str, pair: str) -> str:
    """word 뒤에 알맞은 조사를 붙인다. pair 예: '은/는', '이/가', '을/를', '과/와', '으로/로'."""
    a, b = pair.split("/")
    jong = _last_jong(word)
    if jong is None:
        return word + b
    if a == "으로":  # 받침 없거나 ㄹ 받침이면 '로'
        return word + ("로" if jong in (0, 8) else "으로")
    return word + (a if jong else b)
