"""근거 대조: 모델이 쓴 글의 문장마다 근거에 실제로 있는지 규칙으로 본다(설계 1단계 4장).

경북대 2팀 방식을 기본으로 한다. LLM을 부르지 않는다.
1. 문장이 근거 id를 가리키면 그 근거 안에서만 찾는다. 가리키지 않으면 모든 근거에서 찾고 이유에 남긴다.
2. 날짜·시각 자리를 뺀 수는 근거에 같은 값이 있어야 한다. 횟수는 (값, 단위)로 보고 한글 수사까지 읽는다.
3. 고유명사 후보(따옴표 안 글, 영문 낱말, 기관 꼬리가 붙은 낱말, 앱의 이름 명단)는 근거에 있어야 한다.
4. 조사를 뗀 내용어가 근거 한 곳에 든 비율로 supported·partial·unsupported를 가른다.
2·3을 어기면 겹침과 상관없이 unsupported다.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from noticedelta.values import amount_spans, date_spans, find_datetimes

SUPPORTED, PARTIAL, UNSUPPORTED, SKIPPED = "supported", "partial", "unsupported", "skipped"
FULL, SOME = 0.6, 0.3  # 낱말 겹침 비율의 문턱

MAX_TEXT = 20_000
MAX_EVIDENCE = 50
MAX_TOTAL = 200_000


@dataclass(frozen=True)
class Evidence:
    id: str
    text: str


@dataclass
class Sentence:
    text: str
    cites: list[str] = field(default_factory=list)


# --- 문장 나누기 ---

_CITE = re.compile(r"\[([A-Za-z0-9_\-:.가-힣]{1,40})\]")
_BREAK = re.compile(r"(?<=[.!?。])\s+|\n+")


def split_sentences(text: str) -> list[Sentence]:
    """문장 끝(. ! ? 。 뒤 빈칸)과 줄바꿈에서 나눈다. [id] 표시는 인용으로 읽고 글에서 뺀다.

    인용 표시만 있는 조각("... 입니다. [e1]")은 앞 문장의 인용이다."""
    out: list[Sentence] = []
    for piece in _BREAK.split(text):
        cites = _CITE.findall(piece)
        body = _CITE.sub("", piece)
        body = re.sub(r"\s+([.!?。])", r"\1", body).strip()
        body = re.sub(r"\s{2,}", " ", body)
        if not body.strip(".!?。 "):
            if cites and out:
                out[-1].cites += [c for c in cites if c not in out[-1].cites]
            continue
        out.append(Sentence(body, list(dict.fromkeys(cites))))
    return out


# --- 수 ---

_NATIVE_TENS = {"열": 10, "스물": 20, "스무": 20, "서른": 30, "마흔": 40, "쉰": 50,
                "예순": 60, "일흔": 70, "여든": 80, "아흔": 90}  # fmt: skip
_NATIVE_ONES = {"한": 1, "하나": 1, "두": 2, "둘": 2, "세": 3, "셋": 3, "석": 3, "네": 4, "넷": 4,
                "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9}  # fmt: skip
_DAYS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6, "이레": 7, "열흘": 10}
_SINO = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
_SINO_POW = {"십": 10, "백": 100, "천": 1000}
_UNIT_NAMES = {"번": "회", "회": "회", "차례": "회", "명": "명", "개": "개", "곳": "곳", "건": "건",
               "일": "일", "개월": "개월", "달": "개월", "년": "년", "해": "년", "시간": "시간",
               "분": "분", "배": "배", "%": "%", "퍼센트": "%", "주": "주", "권": "권", "장": "장",
               "대": "대", "마리": "마리", "살": "살"}  # fmt: skip
_UNIT = "개월|퍼센트|차례|시간|마리|번|회|명|개|곳|건|일|달|년|해|분|배|주|권|장|대|살|%"
# 목록에 없는 글자가 바로 붙으면("7층") 그 글자를 단위로 둔다: 값이 같아도 단위가 다르면 다른 수다
_DIGIT_Q = re.compile(rf"(?<![\d.])(\d[\d,]*(?:\.\d+)?)(?:\s*({_UNIT})|([가-힣]))?")
_NATIVE_Q = re.compile(
    rf"(?<![가-힣])({'|'.join(_NATIVE_TENS)})?\s?({'|'.join(sorted(_NATIVE_ONES, key=len, reverse=True))})?"
    rf"\s?(번|명|개|곳|건|차례|시간|달|해|배|권|장|대|마리|살)"
    r"(?=$|[^가-힣]|이었|이에|입니|이고|이며|이다|이나|이라|씩|째|은|는|을|를|에|의|도|만|까지|부터|이|과|와|로)"
)
_DAY_Q = re.compile(rf"(?<![가-힣])({'|'.join(_DAYS)})")
_SINO_Q = re.compile(
    r"(?<![가-힣])([일이삼사오육칠팔구십백천]{2,6})\s?(회|명|개월|년|일|시간|분|건|배)"
)

Quantity = tuple[float, str | None]


def _sino(word: str) -> int | None:
    if not any(c in _SINO_POW for c in word):
        return None  # "이일"·"오일"처럼 흔한 낱말을 수로 읽지 않는다
    total, digit = 0, None
    for c in word:
        if c in _SINO:
            if digit is not None:
                return None
            digit = _SINO[c]
        else:
            total += (digit or 1) * _SINO_POW[c]
            digit = None
    return total + (digit or 0)


def quantities(text: str) -> list[Quantity]:
    """날짜·시각 자리를 뺀 수. 금액은 (원 값, '원'), 나머지는 (값, 단위 또는 None)."""
    holes = date_spans(text)
    out: list[Quantity] = []
    for start, end, value in amount_spans(text):
        if any(a <= start < b for a, b in holes):
            continue
        out.append((float(value), "원"))
        holes.append((start, end))
    for m in _DIGIT_Q.finditer(text):
        if any(a <= m.start() < b for a, b in holes):
            continue
        unit = _UNIT_NAMES.get(m.group(2) or "") or (f"~{m.group(3)}" if m.group(3) else None)
        out.append((float(m.group(1).replace(",", "")), unit))
    for m in _NATIVE_Q.finditer(text):
        tens, ones = _NATIVE_TENS.get(m.group(1) or "", 0), _NATIVE_ONES.get(m.group(2) or "", 0)
        after = text[m.end() : m.end() + 1]
        if tens + ones == 1 and after == "씩":
            continue  # "한 명씩"은 차례로라는 뜻이지 1명이라는 주장이 아니다
        if after == "도" and _NEG.search(text[m.end() : m.end() + 20].split(".")[0]):
            continue  # "한 번도 ~않았다"는 횟수 주장이 아니다(경북대 2팀)
        if tens + ones:
            out.append((float(tens + ones), _UNIT_NAMES[m.group(3)]))
    for m in _DAY_Q.finditer(text):
        out.append((float(_DAYS[m.group(1)]), "일"))
    for m in _SINO_Q.finditer(text):
        if (v := _sino(m.group(1))) is not None:
            out.append((float(v), _UNIT_NAMES[m.group(2)]))
    return out


def _quantity_found(q: Quantity, pool: Collection[Quantity]) -> bool:
    value, unit = q
    return any(v == value and (unit is None or u is None or u == unit) for v, u in pool)


def _show(q: Quantity) -> str:
    value, unit = q
    n = int(value) if value == int(value) else value
    return f"{n:,}{unit or ''}" if unit == "원" else f"{n}{unit or ''}"


# --- 날짜 ---

_NO_YEAR = 1900  # 연도 없이 쓴 날짜


def dates(text: str) -> list[tuple[int | None, int, int, tuple[int, int] | None]]:
    """(연도 또는 None, 월, 일, (시, 분) 또는 None). 시각을 안 쓰면 23:59로 읽히므로 None으로 둔다."""
    out = []
    for d in find_datetimes(text, default_year=_NO_YEAR):
        year = None if d.year == _NO_YEAR else d.year
        clock = None if (d.hour, d.minute) == (23, 59) else (d.hour, d.minute)
        out.append((year, d.month, d.day, clock))
    return out


def _date_found(d, pool) -> bool:
    year, month, day, clock = d
    return any(
        (m, dd) == (month, day)
        and (year is None or y is None or y == year)
        and (clock is None or c is None or c == clock)
        for y, m, dd, c in pool
    )


def _show_date(d) -> str:
    year, month, day, clock = d
    head = f"{year}년 " if year else ""
    tail = f" {clock[0]}:{clock[1]:02d}" if clock else ""
    return f"{head}{month}월 {day}일{tail}"


# --- 부정 ---

_NEG = re.compile(r"없|않|못하|못\s|불가|금지|아니|말아|마세요|마십시오")


def _negative(text: str) -> bool:
    return bool(_NEG.search(text))


# --- 고유명사 ---

_QUOTED = re.compile(r"[\"“『「'‘]([^\"”』」'’]{2,30})[\"”』」'’]")
_LATIN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9.\-]*[A-Za-z0-9](?![A-Za-z0-9])")
_ORG_LONG = re.compile(
    r"[가-힣]{2,}(?:공단|재단|센터|협회|대학교|대학|은행|위원회|진흥원|연구원|공사|주식회사)"
)
_ORG_SHORT = re.compile(
    r"(?<![가-힣])[가-힣]{2,}(?:부|처|청)(?=[은는이가을를에의와과도로만]|에서|으로|$|\s|[.,!?])"
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def proper_nouns(text: str, names: Collection[str] = ()) -> list[str]:
    found = [m.group(1).strip() for m in _QUOTED.finditer(text)]
    found += [m.group(0) for m in _LATIN.finditer(text)]
    found += [m.group(0) for m in _ORG_LONG.finditer(text)]
    found += [m.group(0) for m in _ORG_SHORT.finditer(text)]
    found += [n for n in names if len(n) >= 2 and n in text]
    return list(dict.fromkeys(f for f in found if f))


# --- 낱말 겹침 ---

_WORD = re.compile(r"[가-힣A-Za-z0-9]+")
_PARTICLES = sorted(
    [
        "은",
        "는",
        "이",
        "가",
        "을",
        "를",
        "에",
        "에서",
        "에게",
        "께서",
        "의",
        "와",
        "과",
        "로",
        "으로",
        "도",
        "만",
        "까지",
        "부터",
        "이나",
        "나",
        "랑",
        "이랑",
        "보다",
        "처럼",
        "마다",
        "에는",
        "에도",
        "으로는",
        "로는",
        "이다",
        "입니다",
        "였다",
        "이며",
    ],  # fmt: skip
    key=len,
    reverse=True,
)
_STOP = {"있습니다", "있다", "합니다", "한다", "됩니다", "된다", "수", "것", "등", "및", "그", "이",
         "저", "또는", "그리고", "하지만", "때", "더", "안", "네", "예", "아니요", "아니오",
         "있고", "있으며", "있어", "있어요", "하고", "하며", "하여", "해야", "되고", "되며", "함께",
         "모두", "다시", "또한", "경우", "때문"}  # fmt: skip


def _strip_particle(word: str) -> str:
    for p in _PARTICLES:
        if word.endswith(p) and len(word) - len(p) >= 2:
            return word[: -len(p)]
    return word


def content_words(text: str) -> list[str]:
    words = (_strip_particle(w) for w in _WORD.findall(_CITE.sub("", text)))
    # 수가 든 낱말("6천", "7일")은 수 검사가 본다
    return list(
        dict.fromkeys(
            w for w in words if len(w) >= 2 and w not in _STOP and not any(c.isdigit() for c in w)
        )
    )


def _locate(word: str, text: str) -> tuple[int, int] | None:
    """낱말(또는 끝을 조금 뗀 줄기)이 근거의 어디에 있는가. 활용형("가능합니다"↔"가능하다")을 위해
    두 글자가 남을 때까지 끝을 뗀다."""
    low = text.lower()
    w = word.lower()
    while len(w) >= 2:
        i = low.find(w)
        if i >= 0:
            return (i, i + len(w))
        if len(word) - len(w) >= 3:
            break
        w = w[:-1]
    return None


# --- 문장 하나 ---


def _check(s: Sentence, evidence: dict[str, Evidence], names: Collection[str]) -> dict:
    words = content_words(s.text)
    if not words:
        return {"text": s.text, "status": SKIPPED, "reasons": ["확인할 내용이 없다"], "cite": None}
    reasons: list[str] = []
    if s.cites:
        unknown = [c for c in s.cites if c not in evidence]
        if unknown:
            reasons.append("없는 근거 id: " + ", ".join(unknown))
        pool = [evidence[c] for c in s.cites if c in evidence]
    else:
        reasons.append("인용 없음: 모든 근거에서 찾았다")
        pool = list(evidence.values())
    if not pool:
        return {"text": s.text, "status": UNSUPPORTED, "reasons": reasons, "cite": None}

    best, best_hits, best_missing = pool[0], [], words
    for ev in pool:
        found = {w: h for w in words if (h := _locate(w, ev.text))}
        if len(found) > len(best_hits):
            best, best_hits = ev, list(found.values())
            best_missing = [w for w in words if w not in found]
    ratio = len(best_hits) / len(words)

    hard = []
    pool_q = [q for ev in pool for q in quantities(ev.text)]
    missing_q = [q for q in quantities(s.text) if not _quantity_found(q, pool_q)]
    if missing_q:
        hard.append("근거에 없는 수: " + ", ".join(_show(q) for q in missing_q))
    pool_d = [d for ev in pool for d in dates(ev.text)]
    missing_d = [d for d in dates(s.text) if not _date_found(d, pool_d)]
    if missing_d:
        hard.append("근거에 없는 날짜: " + ", ".join(_show_date(d) for d in missing_d))
    joined = _norm(" ".join(ev.text for ev in pool))
    missing_n = [n for n in proper_nouns(s.text, names) if _norm(n) not in joined]
    if missing_n:
        hard.append("근거에 없는 이름: " + ", ".join(missing_n))

    soft = []
    if best_hits and not hard:
        found = [w for w in words if w not in best_missing]
        near = max(split_sentences(best.text) or [Sentence(best.text)],
                   key=lambda e: sum(_locate(w, e.text) is not None for w in found))  # fmt: skip
        if _negative(near.text) != _negative(s.text):
            which = (
                "근거는 부정인데 문장은 긍정이다"
                if _negative(near.text)
                else "문장은 부정인데 근거는 긍정이다"
            )
            soft.append(which)

    if hard:
        status = UNSUPPORTED
    elif soft and ratio >= SOME:
        status = PARTIAL
    elif ratio >= FULL and len(best_missing) <= len(words) // 4:
        status = SUPPORTED  # 짧은 문장은 낱말 하나만 빠져도 통과시키지 않는다(한글 상호 같은 것)
    elif ratio >= SOME:
        status = PARTIAL
    else:
        status = UNSUPPORTED
    reasons = hard + soft + reasons
    if status != SUPPORTED and not hard and not soft:
        reasons.append(
            f"낱말 {len(best_hits)}/{len(words)}개만 근거에 있다(없는 낱말: {', '.join(best_missing[:8])})"
        )
    cite = None
    if best_hits:
        cite = {
            "id": best.id,
            "start": min(a for a, _ in best_hits),
            "end": max(b for _, b in best_hits),
        }
    return {
        "text": s.text,
        "status": status,
        "reasons": reasons,
        "cite": cite,
        "overlap": round(ratio, 3),
    }


def verify(
    text: str | None,
    evidence: Sequence[Evidence],
    *,
    sentences: Sequence[Sentence] | None = None,
    names: Collection[str] = (),
) -> dict:
    """문장마다 상태와 이유, 찾은 근거 위치, 그리고 뒷받침 없는 문장의 비율(건너뛴 문장 제외)."""
    by_id = {e.id: e for e in evidence}
    parts = list(sentences) if sentences is not None else split_sentences(text or "")
    rows = [_check(s, by_id, names) for s in parts]
    counts = {
        k: sum(r["status"] == k for r in rows) for k in (SUPPORTED, PARTIAL, UNSUPPORTED, SKIPPED)
    }
    checked = len(rows) - counts[SKIPPED]
    return {
        "sentences": rows,
        "counts": counts,
        "unsupported_rate": round(counts[UNSUPPORTED] / checked, 4) if checked else 0.0,
    }


class BadInput(ValueError):
    pass


def parse_request(body: object) -> tuple[str | None, list[Evidence], list[Sentence] | None]:
    """REST·MCP가 같이 쓰는 입력 검사. 틀리면 BadInput(이유)."""
    if not isinstance(body, dict):
        raise BadInput('{"text": 글, "evidence": [{"id", "text"}]}를 준다')
    raw_ev = body.get("evidence")
    if not isinstance(raw_ev, list) or not raw_ev:
        raise BadInput("evidence는 {id, text}의 목록이다")
    if len(raw_ev) > MAX_EVIDENCE:
        raise BadInput(f"근거는 {MAX_EVIDENCE}개까지다")
    evidence = []
    for e in raw_ev:
        if (
            not isinstance(e, dict)
            or not isinstance(e.get("text"), str)
            or e.get("id") in (None, "")
        ):
            raise BadInput("근거마다 id와 text(글)가 있어야 한다")
        evidence.append(Evidence(str(e["id"])[:100], e["text"]))
    if len({e.id for e in evidence}) != len(evidence):
        raise BadInput("근거 id가 겹친다")
    text = body.get("text")
    raw_s = body.get("sentences")
    sentences = None
    if raw_s is not None:
        if not isinstance(raw_s, list) or not all(
            isinstance(x, dict) and isinstance(x.get("text"), str) for x in raw_s
        ):
            raise BadInput("sentences는 {text, cites?}의 목록이다")
        sentences = [Sentence(x["text"], [str(c) for c in x.get("cites") or []]) for x in raw_s]
    elif not isinstance(text, str) or not text.strip():
        raise BadInput("text(글) 또는 sentences를 준다")
    size = len(text or "") + sum(len(s.text) for s in sentences or [])
    if size > MAX_TEXT:
        raise BadInput(f"글은 {MAX_TEXT:,}자까지다")
    if size + sum(len(e.text) for e in evidence) > MAX_TOTAL:
        raise BadInput(f"글과 근거를 합쳐 {MAX_TOTAL:,}자까지다")
    return (text if isinstance(text, str) else None), evidence, sentences


def verify_tool():
    """MCP `verify`: REST /v1/maru/verify와 같은 함수. DB를 열지 않고 기록도 남기지 않는다."""
    from noticedelta.tooling import Tool

    def verify_text(text: str = "", evidence: list[dict] | None = None,
                    sentences: list[dict] | None = None) -> dict:  # fmt: skip
        """모델이 쓴 글이 근거에 있는지 문장마다 규칙으로 본다(LLM을 부르지 않는다).
        evidence는 [{id, text}], 문장 끝의 [id]는 그 근거만 가리킨다. 문장마다 supported·partial·
        unsupported와 이유, 찾은 근거 위치(id, start, end), 그리고 unsupported_rate를 준다."""
        body = {"text": text or None, "evidence": evidence, "sentences": sentences}
        try:
            t, ev, ss = parse_request(body)
        except BadInput as e:
            return {"error": str(e)}
        return verify(t, ev, sentences=ss)

    return Tool("verify", verify_text.__doc__ or "", verify_text, count="sentences")
