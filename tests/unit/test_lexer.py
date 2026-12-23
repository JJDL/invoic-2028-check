import copy
import time

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from invoic_check.edifact.lexer import DEFAULT_UNA, EdifactError, escape
from invoic_check.edifact.lexer import lex as lex_all

UNB = "UNB+UNOW:4+S+R+240101:1200+I1'"


def lex(data: bytes):
    ic, = lex_all(data)
    return ic


def wrap(body: str, una: str = "", unb: str = UNB) -> str:
    """One message with one body segment, or none."""
    return f"{una}{unb}UNH+M1+INVOIC:D:01B:UN'{body}UNT+{3 if body else 2}+M1'UNZ+1+I1'"


def codes(ic) -> list[str]:
    return [p.code for p in ic.problems]


def test_positions_and_clean_envelope():
    data = b"UNA:+.? '\r\nUNB+UNOC:3+S+R+240101:1200+I1'\r\nUNH+M1+INVOIC:D:01B:UN'\nUNT+2+M1'\nUNZ+1+I1'\n"
    ic = lex(data)
    assert [(s.index, s.offset, s.tag) for s in ic.segments] == [
        (n, data.index(t), t.decode()) for n, t in enumerate((b"UNB", b"UNH", b"UNT", b"UNZ"), 1)]
    assert ic.problems == [] and ic.messages == [(1, 3)] and ic.charset == "iso8859-1"


def test_custom_una_and_decimal_mark():
    text = "UNA|#,\\ ~UNB#UNOA|3#S#R#240101|1200#I1~UNH#M1#INVOIC|D|96A|UN~"
    text += "FTX#AAI###a\\#b+c?~UNT#3#M1~UNZ#1#I1~"
    ic = lex(text.encode())
    assert ic.decimal_mark == ","
    assert ic.segments[2].elements == [["AAI"], [""], [""], ["a#b+c?"]]
    assert ic.problems == []


def test_newline_as_terminator():
    ic = lex(b"UNA:+.? \nUNB+UNOA:3+S+R+240101:1200+I1\r\nUNH+M1+INVOIC:D:96A:UN\n\nUNT+2+M1\nUNZ+1+I1\n")
    assert [s.tag for s in ic.segments] == ["UNB", "UNH", "UNT", "UNZ"]


def test_release_at_every_place_and_line_break_in_data():
    ic = lex(wrap("FTX+AAI+++a???'b?+?:c\nd  '").encode())
    assert ic.segments[2].elements[3] == ["a?'b+:c\nd  "]
    assert ic.segments[2].raw == "FTX+AAI+++a???'b?+?:c\nd  "


@pytest.mark.parametrize("name, codec, text", [
    ("UNOC", "iso8859-1", "Müller"), ("UNOD", "iso8859-2", "Łódź"), ("UNOE", "iso8859-5", "Иван"),
    ("UNOF", "iso8859-7", "Αθήνα"), ("UNOW", "utf-8", "Müller Ł €"), ("UNOY", "utf-8", "日本")])
def test_charsets(name, codec, text):
    ic = lex(wrap(f"FTX+AAI+++{text}'", unb=UNB.replace("UNOW", name)).encode(codec))
    assert ic.segments[2].elements[3] == [text] and ic.problems == []


def test_byte_outside_declared_charset_is_reported_at_its_offset():
    data = wrap("FTX+AAI+++M?+ü.ller'", unb=UNB.replace("UNOW", "UNOA")).encode("latin-1")
    ic = lex(data)
    assert ic.segments[2].elements[3] == ["M+\ufffd.ller"]
    assert codes(ic) == ["undecodable"] and "0xFC" in ic.problems[0]
    assert (ic.problems[0].segment, ic.problems[0].offset) == (3, data.index(b"\xfc"))
    data = wrap("FTX+AAI+++ää.'").encode().replace(b".", b"\xff")
    assert lex(data).problems[0].offset == data.index(b"\xff")


def test_unsupported_charset_control_characters_and_repetition_are_reported():
    assert codes(lex(wrap("", unb=UNB.replace("UNOW", "UNOX")).encode())) == ["charset"]
    ic = lex(wrap("FTX+AAI+++5 \x80'", unb=UNB.replace("UNOW", "UNOC")).encode("latin-1"))
    assert codes(ic) == ["control_character"] and ic.segments[2].elements[3] == ["5 \x80"]
    assert codes(lex(wrap("FTX+AAI+++a\0'").encode())) == ["control_character"]
    ic = lex(wrap("FTX+AAI+++a?*b:c*d'", una="UNA:+.?*'").encode())
    assert codes(ic) == ["repetition"] and ic.segments[2].elements[3] == ["a*b", "c*d"]


@pytest.mark.parametrize("old, new, code, segment", [
    ("UNT+2+M1'", "UNT+9+M1'", "count", 3),
    ("UNT+2+M1'", "UNT+2+M2'", "reference", 3),
    ("UNT+2+M1'", "", "no_unt", 2),
    ("UNZ+1+I1'", "", "no_unz", 3),
    ("UNZ+1+I1'", "UNZ+2+I1'", "count", 4),
    ("UNZ+1+I1'", "UNZ+1+I2'", "reference", 4),
    ("UNZ+1+I1'", "UNZ+1+I1'xx", "text_after_unz", 4),
    ("UNZ+1+I1'", "UNZ+1+I1", "truncated", 4),
    ("UNT+2+M1'", "UNT+2+M1''", "empty_segment", 3),
    ("UNT+2+M1'", "UNT+2+M1'DTM+1'", "outside_message", 4),
    ("UNT+2+M1'", "s-Hertogenbosch+x'UNT+3+M1'", "bad_tag", 3)])
def test_damage_is_listed_with_position(old, new, code, segment):
    ic = lex(wrap("").replace(old, new).encode())
    assert [(p.code, p.segment) for p in ic.problems] == [(code, segment)]
    assert str(ic.problems[0]).startswith(f"segment {segment}, byte ")
    twin = copy.copy(ic.problems[0])
    assert twin == ic.problems[0] and twin.code == code


def test_truncated_in_the_middle_keeps_the_rest():
    ic = lex((UNB + "UNH+M1+INVOIC:D:01B:UN'MOA+77:1").encode())
    assert codes(ic) == ["truncated", "no_unt", "no_unz"]
    assert ic.segments[-1].elements == [["77", "1"]]


@pytest.mark.parametrize("data", [b"", b"  \n", b"%PDF-1.7", b"<xml/>", UNB.encode(), b"UNA:+.",
                                  b"UNA::.? 'UNB+UNOA:3'"])
def test_unusable_files_raise(data):
    with pytest.raises(EdifactError):
        lex(data)


def test_several_messages_groups_and_no_unb():
    message = "UNH+{0}+INVOIC:D:01B:UN'UNT+2+{0}'"
    two = message.format("A") + message.format("B")
    assert lex((UNB + two + "UNZ+2+I1'").encode()).messages == [(1, 3), (3, 5)]
    grouped = f"UNG+INVOIC+S+R+240101:1200+G1+UN+D:01B'{two}UNE+2+G1'"
    assert lex((UNB + grouped + "UNZ+1+I1'").encode()).problems == []
    assert codes(lex((UNB + grouped.replace("UNE+2+G1'", "") + "UNZ+1+I1'").encode())) == ["no_une"]
    ic = lex(two.encode())
    assert codes(ic) == ["no_unb"] and len(ic.messages) == 2


@pytest.mark.parametrize("length, problems", [(21, []), (4, ["object_length"]), ("", ["object_length"])])
def test_binary_object_is_skipped_by_its_length(length, problems):
    content = b"a'UNZ+'b?'UNT+X'\xff\x00 'c"
    head = (UNB + f"UNH+M1+INVOIC:D:14B:UN'UNT+2+M1'UNO+P1+1:Doc+13:application/pdf+{length}'").encode()
    ic = lex(head + content + b"UNP+21+P1'UNZ+2+I1'")
    assert len(content) == 21 and codes(ic) == problems
    found, = ic.objects
    assert (found.data, found.offset, found.length) == (content, len(head), 21)
    assert (found.reference, found.relates_to, found.segment) == ("P1", "Doc", 4)
    assert [s.tag for s in ic.segments[3:]] == ["UNO", "UNP", "UNZ"]


def test_object_that_contains_its_own_trailer():
    content = "xUNP+1+P1'y"
    body = f"UNH+M1+INVOIC:D:14B:UN'UNT+2+M1'UNO+P1+1:D+13+11'{content}UNP+11+P1'UNZ+2+I1'"
    ic = lex((UNB + body).encode())
    assert ic.objects[0].data == content.encode() and ic.problems == []


@pytest.mark.parametrize("trailer, code", [
    ("UNP+11+P1'", None), ("UNP+011+P1'", None), ("UNP+12+P1'", "object_length"),
    ("UNP+11+P2'", "object_length"), ("UNP++P1'", "object_length")])
def test_trailer_must_confirm_length_and_reference(trailer, code):
    data = UNB + "UNH+M1+INVOIC:D:14B:UN'UNT+2+M1'UNO+P1+1:D+13+11'some object" + trailer + "UNZ+2+I1'"
    ic = lex(data.encode())
    assert codes(ic) == ([code] if code else []) and ic.objects[0].data == b"some object"


INNER = "UNH+M2+INVOIC:D:14B:UN'UNT+2+M2'"


@pytest.mark.parametrize("before", ["", "x'", "x'\r\n", "%PDF"])
def test_unconfirmed_object_does_not_hide_a_message(before):
    head = UNB + f"UNH+M1+INVOIC:D:14B:UN'UNT+2+M1'UNO+P1+1:D+13+999'{before}"
    ic = lex((head + INNER + "UNP+3+P1'UNZ+3+I1'").encode())
    assert codes(ic) == ["object_length", "stray_unp"] and len(ic.messages) == 2
    assert ic.segments[ic.messages[1][0]].offset == len(head)
    assert ic.objects[0].data == before.encode()


@pytest.mark.parametrize("content, expected", [
    ("x'" + INNER, 2), (INNER, 0), (INNER.replace("+", "|").replace("'", "~"), 0), ("base64UNH+x", None)])
def test_message_in_a_confirmed_object_is_reported(content, expected):
    size = len(content)
    head = UNB + f"UNH+M1+INVOIC:D:14B:UN'UNT+2+M1'UNO+P1+1:D+13+{size}'"
    ic = lex(f"{head}{content}UNP+{size}+P1'UNZ+2+I1'".encode())
    assert [(p.code, p.offset) for p in ic.problems] == (
        [] if expected is None else [("message_in_object", len(head) + expected)])
    assert len(ic.messages) == 1 and ic.objects[0].data == content.encode()


def test_trailer_without_header_is_reported():
    assert codes(lex(wrap("").replace("UNZ+1", "UNP+1+1'UNZ+1").encode())) == ["stray_unp"]


@pytest.mark.parametrize("head, unit, tail", [
    ("", "UNO+1+R+AA+999999999'", ""),                          # wrong length, no UNP
    ("", "UNO+1+R+AA+3'xUNP+1+1'", ""),                         # wrong length, UNP nearby
    ("", "UNO+1+R+AA+3'UNH+1+", ""),                            # headers that never end
    ("", "UNO+1+R+AA+4'UNH+UNP+4+1'", ""),
    ("", "UNO+1+R+AA+3'", " " * 300_000),                       # long run of blanks behind
    ("UNZ+1+I1'", " ", ""),
    ("UNZ+1+I1'x", "\r\n ", "x"),
    ("UNZ+1+I1'", "UNG+1'", ""),                                # beginnings without a message
    ("UNZ+1+I1'", "UNB+1+", ""),
    ("UNZ+1+I1'", "UNB+1'", ""),
    ("UNZ+1+I1'", "UNA::::::", ""),
    ("UNZ+1+I1'", "UNA:+.? 'UNB+1+", ""),
    ("", "FTX+a\nb'", "")])
def test_hostile_files_stay_linear(head, unit, tail):
    def seconds(n):
        data = (UNB + "UNH+M1+INVOIC:D:01B:UN'UNT+2+M1'" + head + unit * n + tail).encode()
        begin = time.perf_counter()
        lex_all(data)
        return time.perf_counter() - begin
    small, large = seconds(4_000), min(seconds(32_000) for _ in range(2))  # the better of two: less noise
    assert large < max(small, 0.03) * 32, (small, large)  # 8 times the size; quadratic would be 64 times


def test_long_segments_are_linear():
    data = wrap("FTX+AAI+++" + "ab?+c?'dé" * 400_000 + "'").encode()
    begin = time.perf_counter()
    ic = lex(data)
    assert time.perf_counter() - begin < 10  # 4 MB; anything quadratic would take minutes
    assert len(ic.segments[2].elements[3][0]) == 7 * 400_000


def codes_of_each(data: str) -> list[list[str]]:
    return [codes(ic) for ic in lex_all(data.encode())]


def test_second_interchange_has_its_own_charset_and_numbers():
    one = wrap("FTX+AAI+++ü'", unb=UNB.replace("UNOW", "UNOC")).encode("latin-1")
    two = wrap("FTX+AAI+++ü'").encode()
    first, second = lex_all(one + b"\r\n\xef\xbb\xbf" + two)
    assert first.segments[2].elements == second.segments[2].elements
    assert [s.index for s in second.segments] == [6, 7, 8, 9, 10]
    assert codes(first) == [] and codes(second) == ["byte_order_mark"] and second.problems[0].segment == 6


def test_missing_unz_does_not_hide_the_next_interchange():
    cut = wrap("").replace("UNZ+1+I1'", "")
    assert codes_of_each(cut + "UNA:+.? '" + wrap("")) == [["no_unz"], []]
    assert codes_of_each(cut + "\n" + wrap("")) == [["no_unz"], []]


def test_junk_and_unreadable_parts_are_reported_and_the_rest_is_read():
    good, empty = wrap(""), UNB + "UNZ+0+I1'"
    assert codes_of_each(good + "junk " + good) == [["text_after_unz"], []]
    assert codes_of_each(good + "UNA::::::" + good) == [["unreadable_interchange"], []]
    assert codes_of_each(good + "UNA:+.? '" + empty + good) == [["unreadable_interchange"], []]
    assert codes_of_each(empty + good) == [["unreadable_interchange"]]
    assert lex_all((good + empty + good).encode())[1].segments[0].index == 7
    assert codes_of_each(good + "UNH+9+INVOIC:D:01B:UN'UNT+2+9'") == [[], ["no_unb"]]


@pytest.mark.parametrize("content, length, expected", [
    ("'UNB+a'UNZ+'", 12, [[], []]), ("abcdef", 3, [["object_length"], []])])
def test_object_with_unb_inside_starts_nothing(content, length, expected):
    body = f"UNH+M1+INVOIC:D:14B:UN'UNT+2+M1'UNO+P1+1:D+13+{length}'{content}UNP+{length}+P1'UNZ+2+I1'"
    data = UNB + body + wrap("")
    assert codes_of_each(data) == expected
    assert lex_all(data.encode())[0].objects[0].data == content.encode()


def test_many_interchanges_are_linear():
    begin = time.perf_counter()
    assert len(lex_all(wrap("FTX+AAI+++text'").encode() * 20_000)) == 20_000
    assert time.perf_counter() - begin < 15


values = st.text(st.one_of(st.sampled_from(":+?'*. \n"), st.characters(exclude_categories=["Cs", "Cc"])))


@given(st.lists(st.lists(values, min_size=1, max_size=4), min_size=1, max_size=5),
       st.sampled_from([DEFAULT_UNA, ":+.?*'", "|#,\\ ~"]))
@example([["\\n"]], DEFAULT_UNA)  # a backslash and the letter n, no line break
@example([["\\\n"]], DEFAULT_UNA)  # a backslash and a line break
def test_escape_then_lex_gives_it_back(elements, una):
    c, e, t = una[0], una[1], una[5]
    unb = UNB.replace(":", c).replace("+", e).replace("'", t)
    segment = "FTX" + "".join(e + c.join(escape(v, una) for v in parts) for parts in elements) + t
    ic = lex(f"UNA{una}{unb}UNH{e}1{t}{segment}UNT{e}3{e}1{t}UNZ{e}1{e}I1{t}".encode())
    assert ic.segments[2].elements == elements
    assert set(codes(ic)) <= {"line_break"}
    assert bool(ic.problems) == any("\n" in v for parts in elements for v in parts)


@given(st.binary(max_size=200))
def test_any_bytes_give_segments_or_edifact_error(junk):
    data = UNB.encode() + b"UNH+1+INVOIC:D:01B:UN'" + junk
    segments = [s for ic in lex_all(data) for s in ic.segments]
    assert [s.index for s in segments] == sorted({s.index for s in segments})
    assert [s.offset for s in segments] == sorted({s.offset for s in segments})
    try:
        lex_all(junk)
    except EdifactError:
        pass
