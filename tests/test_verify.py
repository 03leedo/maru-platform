"""근거 대조(설계 1단계 4장): 모델이 쓴 글이 근거에 실제로 있는지 규칙으로 본다."""

from __future__ import annotations

from noticedelta.door.verify import Evidence, Sentence, quantities, split_sentences, verify

POLICY = Evidence(
    "e1",
    "단순 변심 반품은 상품 수령 후 7일 이내에 신청할 수 있습니다. 왕복 배송비 6,000원은 고객이 냅니다.",
)
PAY = Evidence(
    "e2", "결제 오류는 고객센터로 문의합니다. 카드 승인 취소는 영업일 기준 3일이 걸립니다."
)


def _one(text: str, evidence=(POLICY, PAY), **kw) -> dict:
    out = verify(text, list(evidence), **kw)
    assert len(out["sentences"]) == 1, out
    return out["sentences"][0]


def test_split_sentences_keeps_decimals_and_reads_cite_marks():
    got = split_sentences(
        "수수료는 3.5%입니다 [e2]. 반품은 7일 안에 합니다.\n문의는 고객센터로. [e1][e2]"
    )
    assert [s.text for s in got] == [
        "수수료는 3.5%입니다.",
        "반품은 7일 안에 합니다.",
        "문의는 고객센터로.",
    ]
    assert [s.cites for s in got] == [["e2"], [], ["e1", "e2"]]


def test_sentence_found_in_its_cited_evidence_is_supported():
    s = _one("반품은 상품 수령 후 7일 이내에 신청할 수 있습니다 [e1].")
    assert s["status"] == "supported"
    assert s["cite"]["id"] == "e1"
    start, end = s["cite"]["start"], s["cite"]["end"]
    assert "수령" in POLICY.text[start:end]


def test_cite_is_searched_only_in_the_evidence_it_points_to():
    # e2의 내용을 쓰고 e1을 가리켰다. 아무 근거에서나 찾으면 통과시킨다
    s = _one("카드 승인 취소는 영업일 기준 3일이 걸립니다 [e1].")
    assert s["status"] == "unsupported"


def test_without_cite_all_evidence_is_searched_and_noted():
    s = _one("카드 승인 취소는 영업일 기준 3일이 걸립니다.")
    assert s["status"] == "supported"
    assert s["cite"]["id"] == "e2"
    assert any("인용 없음" in r for r in s["reasons"])


def test_unknown_cite_id_is_unsupported():
    s = _one("반품은 7일 이내에 신청합니다 [e9].")
    assert s["status"] == "unsupported"
    assert any("e9" in r for r in s["reasons"])


def test_number_missing_from_evidence_makes_it_unsupported():
    s = _one("단순 변심 반품은 상품 수령 후 14일 이내에 신청할 수 있습니다 [e1].")
    assert s["status"] == "unsupported"
    assert any("14" in r for r in s["reasons"])


def test_amount_is_compared_by_value():
    ok = _one("왕복 배송비 6천 원은 고객이 냅니다 [e1].")
    assert ok["status"] == "supported"
    bad = _one("왕복 배송비 5,000원은 고객이 냅니다 [e1].")
    assert bad["status"] == "unsupported"


def test_counts_read_korean_numerals_with_unit():
    ev = [Evidence("a", "교육은 세 번 들어야 수료합니다.")]
    assert _one("교육은 3회 들어야 수료합니다 [a].", ev)["status"] == "supported"
    assert _one("교육은 두 번 들어야 수료합니다 [a].", ev)["status"] == "unsupported"


def test_date_parts_are_not_checked_as_numbers():
    ev = [Evidence("a", "신청은 2026년 3월 2일부터 받습니다.")]
    s = _one("신청은 2026년 3월 2일부터 받습니다 [a].", ev)
    assert s["status"] == "supported"


def test_proper_noun_missing_from_evidence_is_unsupported():
    ev = [Evidence("a", "지원금은 창업진흥원에서 지급합니다.")]
    assert _one("지원금은 창업진흥원에서 지급합니다 [a].", ev)["status"] == "supported"
    assert _one("지원금은 신용보증재단에서 지급합니다 [a].", ev)["status"] == "unsupported"
    assert _one("지원금은 AWS에서 지급합니다 [a].", ev)["status"] == "unsupported"


def test_names_from_the_app_are_checked():
    ev = [Evidence("a", "상담은 김민이 선생님이 맡습니다.")]
    s = _one("상담은 박도윤 선생님이 맡습니다 [a].", ev, names=["김민이", "박도윤"])
    assert s["status"] == "unsupported"
    assert any("박도윤" in r for r in s["reasons"])


def test_partial_overlap_is_partial_and_no_overlap_unsupported():
    assert (
        _one(
            "반품은 7일 이내에 신청할 수 있고 사은품도 함께 보내야 하며 포장 박스도 필요합니다 [e1]."
        )["status"]
        == "partial"
    )
    assert _one("회원 등급은 매달 초에 새로 매겨집니다 [e1].")["status"] == "unsupported"


def test_sentence_without_content_is_skipped_and_left_out_of_rate():
    out = verify(
        "네. 반품은 7일 이내에 신청할 수 있습니다 [e1]. 회원 등급은 매달 바뀝니다 [e1].", [POLICY]
    )
    assert [s["status"] for s in out["sentences"]] == ["skipped", "supported", "unsupported"]
    assert out["unsupported_rate"] == 0.5
    assert out["counts"] == {"supported": 1, "partial": 0, "unsupported": 1, "skipped": 1}


def test_given_sentences_override_splitting():
    out = verify(
        None,
        [POLICY, PAY],
        sentences=[Sentence("카드 승인 취소는 3일이 걸립니다", ["e2"])],
    )
    assert out["sentences"][0]["status"] == "supported"


def test_short_sentence_with_an_unknown_word_is_not_supported():
    # 한글 상호는 규칙으로 고유명사인지 모른다. 짧은 문장에서 낱말 하나가 근거에 없으면 통과시키지 않는다
    s = _one("쿠팡에서 산 상품도 반품됩니다 [e1].")
    assert s["status"] == "partial"
    assert any("쿠팡" in r for r in s["reasons"])


def test_words_with_digits_are_left_to_the_number_check():
    s = _one("왕복 배송비 6천 원은 고객이 냅니다 [e1].")
    assert s["overlap"] == 1.0


def test_mcp_verify_tool_is_read_only_and_in_the_gateway(tmp_path):
    from sqlalchemy.orm import sessionmaker

    from noticedelta.agent import build_gateway
    from noticedelta.db import make_engine, models

    engine = make_engine(f"sqlite:///{tmp_path / 'v.db'}")
    models.Base.metadata.create_all(engine)
    gate = build_gateway(sessionmaker(engine), preview=lambda d, o: {})
    tool = gate.tools["verify"]
    assert tool.read_only and not tool.capabilities
    got = tool.handler(
        text="반품은 7일 이내에 신청할 수 있습니다 [e1].",
        evidence=[{"id": "e1", "text": POLICY.text}],
    )
    assert got["sentences"][0]["status"] == "supported"
    assert "error" in tool.handler(text="글", evidence=[])


def test_changed_date_is_unsupported():
    ev = [Evidence("a", "신청은 2027년 3월 2일부터 3월 20일 오후 6시까지 받습니다.")]
    assert _one("신청은 3월 20일 오후 6시까지 받습니다 [a].", ev)["status"] == "supported"
    s = _one("신청은 3월 31일까지 받습니다 [a].", ev)
    assert s["status"] == "unsupported"
    assert any("3월 31일" in r for r in s["reasons"])


def test_korean_numeral_followed_by_copula_is_read():
    ev = [Evidence("a", "지난달 결석은 두 번이었고 모두 병원 진료 때문이었습니다.")]
    assert _one("지난달 결석은 세 번이었습니다 [a].", ev)["status"] == "unsupported"
    assert _one("지난달 결석은 두 번이었습니다 [a].", ev)["status"] == "supported"
    assert quantities("한 개인이 두 배송지를") == []  # 단위 글자로 시작하는 낱말은 수가 아니다


def test_flipped_negation_is_not_supported():
    s = _one(
        "사용한 흔적이 있는 상품도 반품할 수 있습니다 [e1].",
        [Evidence("e1", "사용한 흔적이 있거나 포장을 훼손한 상품은 반품할 수 없습니다.")],
    )
    assert s["status"] != "supported"
    assert any("부정" in r for r in s["reasons"])
    ok = _one(
        "포장을 훼손한 상품은 반품할 수 없습니다 [e1].",
        [Evidence("e1", "사용한 흔적이 있거나 포장을 훼손한 상품은 반품할 수 없습니다.")],
    )
    assert ok["status"] == "supported"


def test_more_counting_units():
    got = quantities("책 다섯 권과 5권, 강아지 두 마리, 세 살")
    assert sorted(got) == sorted([(5.0, "권"), (5.0, "권"), (2.0, "마리"), (3.0, "살")])


def test_same_value_with_another_unit_is_not_found():
    # 경북대 2팀이 멘토 리뷰에서 고친 자리: "7번"인데 근거에 "7층"이 있으면 통과시켰다
    ev = [Evidence("a", "상담실은 7층에 있습니다.")]
    s = _one("상담실에 7번 들렀습니다 [a].", ev)
    assert s["status"] == "unsupported"


def test_one_by_one_and_never_are_not_count_claims():
    assert quantities("한 명씩 들어갑니다") == []
    assert quantities("한 번도 지각하지 않았습니다") == []
    assert quantities("열두 번 연습했습니다") == [(12.0, "회")]
