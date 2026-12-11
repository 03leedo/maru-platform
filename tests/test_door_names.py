"""LLM 문 0단계 (가) Task 4: 한국어 이름 가명과 가리기 (설계 6장).

받침 갈래(없음·ㄹ·그 밖)가 같은 가명으로 바꾸면 조사(이/가, 은/는, 을/를, 으로/로)가 그대로 맞다.
강원대 2팀 childCode의 규칙을 따른다: 성을 뗀 이름과 부르는 이름에 같은 꼴, 겹치면 보내지 않는다.
"""

import json

import pytest

from noticedelta.door.mask import Masker, StreamUnmasker, mask_messages, unmask_value
from noticedelta.door.names import MaskBlocked, Person, Pseudonyms, batchim, parse_people

P = [Person("김민준", ("민준이",)), Person("이지수")]


def test_batchim_classes():
    assert (batchim("수"), batchim("준"), batchim("율")) == ("none", "other", "rieul")


def test_pseudonym_keeps_length_and_batchim():
    ps = Pseudonyms(P, seed=b"s")
    f = ps.forward["김민준"]
    g = ps.forward["민준"]
    assert len(f) == 3 and f[1:] == g and batchim(g[-1]) == "other"
    assert batchim(ps.forward["지수"][-1]) == "none"
    assert ps.forward["민준이"] == g + "이"


def test_particles_stay_correct_roundtrip():
    ps = Pseudonyms(P, seed=b"s")
    text = "민준이가 지수를 불렀다. 김민준은 웃었다."
    masked, n = ps.mask(text)
    assert "민준" not in masked and "지수" not in masked and n == 3
    assert ps.unmask(masked) == text


def test_same_session_same_pseudonym():
    assert Pseudonyms(P, seed=b"s").forward == Pseudonyms(P, seed=b"s").forward
    assert Pseudonyms(P, seed=b"s").forward != Pseudonyms(P, seed=b"t").forward


def test_pseudonym_avoids_text_already_present():
    ps = Pseudonyms(P, seed=b"s")
    taken = ps.forward["김민준"]
    assert Pseudonyms(P, seed=b"s", avoid=f"{taken} 씨").forward["김민준"] != taken


def test_pseudonym_never_contains_a_real_name():
    for i in range(40):
        ps = Pseudonyms(P, seed=f"x{i}".encode())
        for fake in ps.forward.values():
            assert not any(
                real in fake or fake in real for real in ("김민준", "민준", "이지수", "지수")
            )


def test_unrelated_alias_gets_same_shape():
    ps = Pseudonyms([Person("박서윤", ("꼬마",))], seed=b"s")
    fake = ps.forward["꼬마"]
    assert len(fake) == 2 and batchim(fake[-1]) == "none" and fake != "꼬마"


def test_shared_given_name_blocks_when_left_alone():
    two = [Person("김민준"), Person("박민준")]
    ps = Pseudonyms(two, seed=b"s")
    assert "민준" in ps.ambiguous
    masked, n = ps.mask("김민준과 박민준")
    assert "김민준" not in masked and "박민준" not in masked and n == 2
    with pytest.raises(MaskBlocked):
        ps.mask("민준이가 왔다")


def test_parse_people_limits():
    assert parse_people([{"full": "김민준", "aliases": ["민준이"]}]) == [
        Person("김민준", ("민준이",))
    ]
    with pytest.raises(ValueError):
        parse_people([{"full": "A"}])
    with pytest.raises(ValueError):
        parse_people([{"full": "김민준"}] * 51)
    with pytest.raises(ValueError):
        parse_people([{"full": "김민준", "aliases": ["가"] * 6}])
    with pytest.raises(ValueError):
        parse_people([{"full": "김민준", "extra": 1}])
    with pytest.raises(ValueError):
        parse_people("김민준")


def test_masker_names_and_patterns_unmask_tool_args():
    m = Masker(Pseudonyms(P, seed=b"s"), ["PHONE"])
    msgs = mask_messages(
        m,
        [
            {"role": "user", "content": "김민준 010-1234-5678"},
            {"role": "assistant", "tool_calls": [{"function": {"arguments": '{"to":"김민준"}'}}]},
        ],
    )
    dumped = json.dumps(msgs, ensure_ascii=False)
    assert "김민준" not in dumped and "010-1234-5678" not in dumped
    assert m.counts == {"names": 2, "PHONE": 1}
    assert m.unmask_text(msgs[0]["content"]) == "김민준 010-1234-5678"
    assert unmask_value(m, msgs[1])["tool_calls"][0]["function"]["arguments"] == '{"to":"김민준"}'


def test_masker_handles_content_parts_and_leaves_input_untouched():
    m = Masker(Pseudonyms(P, seed=b"s"), [])
    original = [
        {"role": "user", "content": [{"type": "text", "text": "이지수"}, {"type": "image_url"}]}
    ]
    out = mask_messages(m, original)
    assert original[0]["content"][0]["text"] == "이지수"
    assert "이지수" not in out[0]["content"][0]["text"] and out[0]["content"][1] == {
        "type": "image_url"
    }


def test_masker_without_names_or_patterns_is_inactive():
    assert not Masker(None, []).active
    assert Masker(None, ["EMAIL"]).active


def test_stream_unmasker_handles_split_pseudonym():
    m = Masker(Pseudonyms(P, seed=b"s"), ["PHONE"])
    masked = m.mask_text("민준이가 왔다 010-1234-5678")
    su = StreamUnmasker(m)
    out = "".join(su.feed(c) for c in masked) + su.flush()
    assert out == "민준이가 왔다 010-1234-5678"


def test_unmask_only_names_sent_this_call():
    ps = Pseudonyms(P, seed=b"s")
    fake_jisu = ps.forward["지수"]
    masked, _ = ps.mask("김민준이 왔다")  # 지수는 이번 요청에 없다
    assert ps.unmask(f"{masked} {fake_jisu}") == f"김민준이 왔다 {fake_jisu}"
