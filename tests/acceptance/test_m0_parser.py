"""Acceptance tests for unit M0-2: lexer, directory and tree.

The outside answer key is the ISO 20625 XML that ships beside the official D.14B samples 1-9. The rest
is written by hand from ISO 9735 (service characters, UNT count) and the UN/EDIFACT directories in vendor/.
"""
import importlib
import os
import re
import time
from collections import Counter
from functools import cache
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree

ROOT = Path(__file__).resolve().parents[2]
VENDOR = Path(os.environ.get("INVOIC_VENDOR", ROOT / "vendor"))
SAMPLES = VENDOR / "en16931/edifact/examples"
MAPPING = VENDOR / "edifact-mapping/src/Mapping"


def parse(data):
    return importlib.import_module("invoic_check.edifact.tree").parse(data)


def txt(name):
    return (SAMPLES / f"EDIFACT_EXAMPLE{name}.TXT").read_bytes()


def walk(group):
    """Every segment with the names of the groups around it, in file order."""
    found = []

    def visit(node, names):
        found.extend((names, s) for s in node.segments)
        for sub in node.groups:
            visit(sub, (*names, sub.name))

    visit(group, ())
    return sorted(found, key=lambda pair: pair[1].index)


def tags(message):
    return [s.tag for _, s in walk(message.root)]


# --- samples 1-9 against the official XML -----------------------------------------------------------------

@cache
def layout(tag):
    """All element addresses of a segment and how often each occurs in it, read from the directory."""
    for source in ("D14B", "Service_V4"):
        for seg in etree.parse(str(MAPPING / source / "segments.xml")).getroot().iter("segment"):
            if seg.get("id") == tag:
                found = Counter()
                for e in seg:
                    if e.tag == "data_element":
                        found[e.get("id")] += 1
                    else:
                        found.update(f"{e.get('id')}/{d.get('id')}" for d in e)
                return found
    raise AssertionError(f"{tag} is in no directory")


def official(i):
    """[(group names, tag, {(address, occurrence): value})] from the official XML, in document order."""
    result = []

    def split(name):
        base, _, n = name[2:].partition("_")
        return base, int(n or 1)

    def visit(node, names):
        for child in node.iterchildren("*"):
            if child.tag.startswith("G_"):
                visit(child, (*names, child.tag[2:]))
                continue
            assert child.tag.startswith("S_")
            values = {}
            for e in child.iterchildren("*"):
                base, n = split(e.tag)
                if e.tag.startswith("D_"):
                    values[base, n] = e.text
                else:
                    for d in e.iterchildren("*"):
                        inner, m = split(d.tag)
                        assert n == 1 or m == 1, "both levels repeat: numbering would need a decision"
                        values[f"{base}/{inner}", max(n, m)] = d.text
            result.append((names, child.tag[2:], values))

    visit(etree.parse(str(SAMPLES / f"EDIFACT_EXAMPLE{i}.xml")).getroot(), ())
    return result


NOTE = ("C108/4440", 1)
AMOUNT = ("C516/5004", 1)
PRICE = ("C509/5118", 1)
# Every place where the official XML does not say what the TXT says, found by comparing the two files with a
# separate script: (sample, segment number in the message with UNH = 1): (address, XML value, TXT value).
# The parser must give the TXT value. Grouping, segment order and element addresses never deviate.
DEVIATIONS = {
    # The XML leaves out UNH S009/0110, "16B" (code list directory version), in all nine samples.
    **{(i, 1): (("S009/0110", 1), None, "16B") for i in range(1, 10)},
    # The XML drops the line breaks inside free text and so glues words together.
    (2, 8): (NOTE, "2 % discount if paid within 2 daysPenalty percentage 10% from due date",
             "2 % discount if paid within 2 days\nPenalty percentage 10% from due date"),
    (8, 6): (NOTE, "Enexis brengt wettelijke rente in rekening over te laat betaaldefacturen. Kijk voor "
                   "informatie op www.enexis.nl/rentenota",
             "Enexis brengt wettelijke rente in rekening over te laat betaalde\nfacturen. Kijk voor "
             "informatie op www.enexis.nl/rentenota"),
    (8, 7): (NOTE, "Periodieke afrekeningU vindt een toelichting op uw factuur via "
                   "www.enexis.nl/factuur_grootzakelijkOp alle diensten en overeenkomsten zijn de algemene "
                   "voorwaarden aansluiting entransport grootverbruik elektriciteit, respectievelijk gas van "
                   "toepassingwww.enexis.nl",
             "Periodieke afrekening\nU vindt een toelichting op uw factuur via "
             "www.enexis.nl/factuur_grootzakelijk\nOp alle diensten en overeenkomsten zijn de algemene "
             "voorwaarden aansluiting en\ntransport grootverbruik elektriciteit, respectievelijk gas van "
             "toepassing\nwww.enexis.nl"),
    (9, 4): (NOTE, "Vriendelijk verzoeken wij u ervoor te zorgen dat het bedrag voor de vervaldatum op onze "
                   "rekening staat onder vermelding vanhet factuurnummer. Het bankrekeningnummer is "
                   "37.78.15.500, Rabobank, t.n.v. Bluem te Amersfoort. Reclames gaarne binnen10 dagen. "
                   "Gelieve bij navraag en correspondentie uw firma naam en factuurnummer vermelden. ",
             "Vriendelijk verzoeken wij u ervoor te zorgen dat het bedrag voor de vervaldatum op onze "
             "rekening staat onder vermelding van\nhet factuurnummer. Het bankrekeningnummer is "
             "37.78.15.500, Rabobank, t.n.v. Bluem te Amersfoort. Reclames gaarne binnen\n10 dagen. "
             "Gelieve bij navraag en correspondentie uw firma naam en factuurnummer vermelden. \n"),
    # The XML cuts trailing zeros.
    (5, 122): (AMOUNT, "4000", "4000.00"),
    (5, 126): (AMOUNT, "675", "675.00"),
    (8, 33): (AMOUNT, "140.8", "140.80"),
    (8, 34): (PRICE, "0.0088", "0.00880"),
    (8, 54): (PRICE, "15.24", "15.24000"),
    (8, 64): (PRICE, "1.53", "1.530000"),
    (8, 83): (AMOUNT, "56.5", "56.50"),
    (8, 90): (PRICE, "83.34", "83.340000"),
    (8, 96): (PRICE, "190.31", "190.310000"),
    (8, 102): (PRICE, "64.21", "64.210000"),
    (8, 108): (PRICE, "64.46", "64.46000"),
}
# Sample 8, IMD of line 1: the TXT has the single byte 0x92 at offset 1148, not valid in the declared UNOW
# (UTF-8). The XML has U+0092; Windows-1252 would read U+2019. The byte must be reported (see below); here any
# one non-ASCII character in its place is accepted, but not its loss.
BAD_BYTE = (8, 27, ("C273/7008", 1), "Getransporteerde kWh\x92s")


def expected(i):
    result = official(i)
    for (sample, number), (address, xml_value, txt_value) in DEVIATIONS.items():
        if sample == i:
            values = result[number - 1][2]
            assert values.get(address) == xml_value, "deviation list is out of date"
            values[address] = txt_value
    return result


@pytest.mark.parametrize("i", range(1, 10))
def test_deviation_list_describes_the_files(i):
    """Checks the test data, not our code: each TXT value above really stands in the TXT file."""
    data = txt(i)
    for (sample, _), (_, _, value) in DEVIATIONS.items():
        assert sample != i or value.encode() in data
    assert len(expected(i)) == len(re.split(rb"(?<!\?)'", data[data.index(b"UNH+"):data.index(b"UNT+")]))


@pytest.mark.parametrize("i", range(1, 10))
def test_grouping_equals_official_xml(i):
    """Catches a segment in the wrong group, a group split or merged, and a lost or doubled segment."""
    (message,) = parse(txt(i))

    def shape(node):
        return [s.tag for s in node.segments], [(g.name, shape(g)) for g in node.groups]

    def official_shape(node):
        kids = list(node.iterchildren("*"))
        return ([k.tag[2:] for k in kids if k.tag.startswith("S_")],
                [(k.tag[2:], official_shape(k)) for k in kids if k.tag.startswith("G_")])

    xml = etree.parse(str(SAMPLES / f"EDIFACT_EXAMPLE{i}.xml")).getroot()
    assert shape(message.root) == official_shape(xml)
    assert [(n, s.tag) for n, s in walk(message.root)] == [(n, t) for n, t, _ in official(i)]


@pytest.mark.parametrize("i", range(1, 10))
def test_values_equal_official_xml(i):
    """Asks every address the directory knows for each segment. Catches shifted, lost and invented values."""
    (message,) = parse(txt(i))
    wrong = []
    for number, ((_, tag, want), (_, segment)) in enumerate(
            zip(expected(i), walk(message.root), strict=True), 1):
        assert set(a for a, _ in want) <= set(layout(tag)), f"{tag}: address not in the directory"
        got = {}
        for address, count in layout(tag).items():
            for n in range(1, count + 2):   # one past the end must be empty as well
                value = segment.get(address, n)
                if value:
                    got[address, n] = value
        if (i, number) == BAD_BYTE[:2]:
            assert want[BAD_BYTE[2]] == BAD_BYTE[3]
            assert re.fullmatch(r"Getransporteerde kWh[^\x00-\x7f]s", got.pop(BAD_BYTE[2]))
            want.pop(BAD_BYTE[2])
        if got != want:
            wrong.append((number, tag, want, got))
    assert wrong == []


@pytest.mark.parametrize("i", range(1, 10))
def test_positions_point_into_the_file(i):
    """Catches wrong evidence: index counts from UNB = 1, offset is the byte where the segment starts."""
    data = txt(i)
    (message,) = parse(data)
    segments = [s for _, s in walk(message.root)]
    assert [s.index for s in segments] == list(range(2, len(segments) + 2))
    assert all(data[s.offset:s.offset + 3].decode() == s.tag for s in segments)
    assert [s.offset for s in segments] == sorted({s.offset for s in segments})


def test_group_paths():
    """Sample 4, line 2: the path names the occurrence at each level (docs/ARCHITECTURE.md)."""
    (message,) = parse(txt(4))
    assert message.root.path == ""
    line = [g for g in message.root.groups if g.name == "SG27"][1]
    assert (line.path, line.index) == ("SG27[2]", 2)
    (price,) = [g for g in line.groups if g.name == "SG30"]
    assert (price.path, price.index) == ("SG27[2]/SG30[1]", 1)
    assert price.segments[0].get("C509/5118") == "5"


@pytest.mark.parametrize(("name", "count", "price"), [("0", 37, "10"), ("0a", 34, "9.95")])
def test_samples_without_xml(name, count, price):
    """One-line files. Segments counted by hand-split from UNH to UNT; the files' own UNT says 171."""
    (message,) = parse(txt(name))
    assert (message.ref, message.directory) == ("1", "D14B")
    assert len(tags(message)) == count
    (bgm,) = [s for _, s in walk(message.root) if s.tag == "BGM"]
    assert bgm.get("C106/1004") == "12115118"
    (pri,) = [s for _, s in walk(message.root) if s.tag == "PRI"]
    assert pri.get("C509/5118") == price
    ftx = [s for _, s in walk(message.root) if s.tag == "FTX"][0].get("C108/4440")
    assert "Betalingstermijn: 14 dagen" in ftx and ftx.endswith("25-04-'85.")
    assert any("171" in str(p) for p in message.problems)


# --- hand-made messages -----------------------------------------------------------------------------------

HEAD = ["DTM+137:20280115:102", "NAD+SU+++Muster GmbH", "NAD+BY+++Beispiel AG"]
LINE = ["LIN+1", "IMD+F++:::Schrauben", "QTY+47:2", "MOA+203:20", "PRI+AAA:10"]
TOTALS = ["UNS+S", "MOA+77:23.8", "TAX+7+VAT+++:::19+S", "MOA+125:20", "MOA+124:3.8"]


def message(*body, release="01B", ref="M1", count=None, association=""):
    """UNH to UNT with the right count, unless another is asked for."""
    head = f"UNH+{ref}+INVOIC:D:{release}:UN{association}"
    return [head, *body, f"UNT+{len(body) + 2 if count is None else count}+{ref}"]


def interchange(*messages, una=""):
    segments = ["UNB+UNOC:3+A+B+280115:1200+I1", *sum(messages, []), f"UNZ+{len(messages)}+I1"]
    return (una + "".join(s + "'" for s in segments)).encode("latin-1")


def invoice(release="01B", bgm="BGM+380+R1+9", head=HEAD, line=LINE, **more):
    return message(bgm, *head, *line, *TOTALS, release=release, **more)


def new_problems(good, bad):
    """Problems in the changed file that the unchanged file does not have, so a noisy parser cannot pass."""
    before = {str(p) for m in parse(good) for p in m.problems}
    return [str(p) for m in parse(bad) for p in m.problems if str(p) not in before]


def one(message_, tag):
    (found,) = [s for _, s in walk(message_.root) if s.tag == tag]
    return found


def test_message_header():
    (m,) = parse(interchange(invoice(ref="4711", association=":EAN010")))
    assert (m.ref, m.directory, m.association) == ("4711", "D01B", "EAN010")


def test_custom_separators():
    """UNA order (ISO 9735): component, element, decimal mark, release, reserved, terminator.
    Catches hard-coded separators: the default ones are plain data here."""
    text = "".join(s.translate(str.maketrans(":+'", "|~#")) + "#" for s in [
        "UNB+UNOC:3+A+B+280115:1200+I1",
        *message("BGM+380+R1+9", "FTX+AAI+++PLACEHOLDER", "NAD+SU+++Muster GmbH"), "UNZ+1+I1"])
    text = text.replace("PLACEHOLDER", "a+b:c'd?e !| !~ !# !!|zwei")
    (m,) = parse(("UNA|~,! #" + text).encode())
    ftx = one(m, "FTX")
    assert ftx.get("C108/4440") == "a+b:c'd?e | ~ # !"
    assert ftx.get("C108/4440", 2) == "zwei"
    assert one(m, "NAD").get("C080/3036") == "Muster GmbH"


@pytest.mark.parametrize("una", ["", "UNA:+.? '"], ids=["no-una", "default-una"])
def test_release_character_before_every_separator(una):
    """Catches splitting at a released separator, and '??' followed by a real separator."""
    body = message("BGM+380+R1+9", "FTX+AAI+++a?+b?:c?'d??e:f??:g", "NAD+SU+++H??", "NAD+BY+++Beispiel AG")
    (m,) = parse(interchange(body, una=una))
    ftx = one(m, "FTX")
    assert [ftx.get("C108/4440", n) for n in (1, 2, 3)] == ["a+b:c'd?e", "f?", "g"]
    assert [s.get("C080/3036") for _, s in walk(m.root) if s.tag == "NAD"] == ["H?", "Beispiel AG"]


@given(st.lists(st.text(st.characters(min_codepoint=0x21, max_codepoint=0x7E), min_size=1, max_size=30),
                min_size=1, max_size=5))
def test_any_text_survives_escaping(lines):
    """Property: escape, write, parse, and the same text comes back, with its neighbours untouched."""
    escaped = ":".join(re.sub(r"([?+:'])", r"?\1", line) for line in lines)
    (m,) = parse(interchange(message("BGM+380+R1+9", f"FTX+AAI+++{escaped}+DE", "NAD+SU+++Muster GmbH")))
    ftx = one(m, "FTX")
    assert [ftx.get("C108/4440", n) for n in range(1, len(lines) + 1)] == lines
    assert ftx.get("3453") == "DE"
    assert tags(m) == ["UNH", "BGM", "FTX", "NAD", "UNT"]


# --- damage is reported -----------------------------------------------------------------------------------

def test_invalid_byte_is_reported():
    """Catches silent replacement of a byte that the declared character set does not allow."""
    data = txt(8)
    assert data[1148] == 0x92
    assert new_problems(data.replace(b"\x92", b"x"), data)


@pytest.mark.parametrize("count", [15, 17])
def test_wrong_unt_count_is_reported(count):
    """The message has 16 segments: UNH, BGM, 3 head, 5 line, 5 totals, UNT."""
    good = invoice()
    assert len(good) == 16
    assert any(str(count) in p for p in new_problems(interchange(good), interchange(invoice(count=count))))


@pytest.mark.parametrize("cut", ["MOA+77", "8'TAX+7", "UNT+", "UNZ+"],
                         ids=["between-segments", "inside-a-segment", "before-unt", "before-unz"])
def test_truncated_file_is_reported(cut):
    """Catches an incomplete transfer read as a complete invoice. An EdifactError is a report as well."""
    data = interchange(invoice())
    short = data[:data.index(cut.encode())]
    error = importlib.import_module("invoic_check.edifact.lexer").EdifactError
    try:
        assert new_problems(data, short)
    except error:
        pass


@pytest.mark.parametrize("extra", ["XYZ+a:b+c", "BGM+381+R2"], ids=["unknown-tag", "known-tag-wrong-place"])
def test_misplaced_segment_is_a_problem_and_not_dropped(extra):
    """Catches silent loss, and a parser that loses its place and files what follows wrongly."""
    changed = [*LINE[:2], extra, *LINE[2:]]
    good, bad = interchange(invoice()), interchange(invoice(line=changed))
    tag = extra[:3]
    assert any(tag in p for p in new_problems(good, bad))
    (before,), (after,) = parse(good), parse(bad)
    assert len(tags(after)) == len(tags(before)) + 1
    assert Counter(tags(after))[tag] == Counter(tags(before))[tag] + 1
    # UNB, UNH, BGM, three head segments, LIN, IMD: the extra segment is number 9
    rest = [(names, s.tag) for names, s in walk(after.root) if s.index != 9]
    assert rest == [(names, s.tag) for names, s in walk(before.root)]


# --- several messages and packages ------------------------------------------------------------------------

def test_two_messages():
    data = interchange(invoice(ref="A"), invoice(ref="B", bgm="BGM+381+R2+9"))
    first, second = parse(data)
    assert (first.ref, second.ref) == ("A", "B")
    assert (one(first, "BGM").get("C106/1004"), one(second, "BGM").get("C106/1004")) == ("R1", "R2")
    assert len(tags(first)) == len(tags(second)) == 16
    assert one(second, "UNH").index == 18   # UNB is 1, the first message 2 to 17


def test_package_content_is_not_read_as_segments():
    """UNO S022/0810 gives the length of the object in octets, as in samples 2 and 5 (104). The object is
    binary and may hold separators. Catches a lexer that looks for the next quote instead."""
    blob = b"%PDF'UNH+FAKE+INVOIC:D:01B:UN'BGM+380+EVIL'?\x00\xff"
    data = interchange(invoice(ref="A"), invoice(ref="B"))
    package = b"UNO+P1+1:A+13:application/pdf+%d'%sUNP+%d+P1'" % (len(blob), blob, len(blob))
    at = data.index(b"UNH+B")
    assert [m.ref for m in parse(data[:at] + package + data[at:])] == ["A", "B"]


@pytest.mark.parametrize("where", ["package", "free-text"])
def test_five_megabytes_in_under_five_seconds(where):
    """Catches quadratic scanning. 5,000,000 bytes of Base64 letters, once as UNO object, once as FTX."""
    size = 5_000_000
    if where == "package":
        data = interchange(invoice())
        at = data.index(b"UNZ+")
        package = b"UNO+P1+1:M1+13+%d'%sUNP+%d+P1'" % (size, b"QUJD" * (size // 4), size)
        data = data[:at] + package + data[at:]
    else:
        data = interchange(invoice(head=[HEAD[0], "FTX+AAI+++" + "QUJD" * (size // 4), *HEAD[1:]]))
    start = time.perf_counter()
    (m,) = parse(data)
    assert time.perf_counter() - start < 5
    if where == "free-text":
        assert len(one(m, "FTX").get("C108/4440")) == size
    assert one(m, "BGM").get("C106/1004") == "R1"


# --- directories -----------------------------------------------------------------------------------------

def test_invoice_number_in_d96a():
    """In D.96A element 1004 stands alone in BGM; C106 does not exist yet."""
    (m,) = parse(interchange(invoice("96A")))
    bgm = one(m, "BGM")
    assert m.directory == "D96A"
    assert (bgm.get("1004"), bgm.get("1225"), bgm.get("C002/1001")) == ("R1", "9", "380")
    assert bgm.get("C106/1004") is None


def test_invoice_number_in_d01b():
    (m,) = parse(interchange(invoice("01B")))
    bgm = one(m, "BGM")
    assert m.directory == "D01B"
    assert (bgm.get("C106/1004"), bgm.get("1225"), bgm.get("C002/1001")) == ("R1", "9", "380")


@pytest.mark.parametrize(("release", "line", "amounts", "taxes"), [
    ("96A", "SG25", "SG48", "SG50"),   # vendor/edifact-mapping/src/Mapping/D96A/messages/invoic.xml
    ("01B", "SG26", "SG50", "SG52"),   # vendor/edifact-mapping/src/Mapping/D01B/messages/invoic.xml
])
def test_totals_after_uns_are_in_the_summary(release, line, amounts, taxes):
    """MOA and TAX occur in the header, the lines and the summary. Catches totals read as line amounts."""
    (m,) = parse(interchange(invoice(release)))
    after = [(g.path, [s.tag for s in g.segments]) for g in m.root.groups][-2:]
    assert after == [(f"{amounts}[1]", ["MOA"]), (f"{taxes}[1]", ["TAX", "MOA", "MOA"])]
    (first_line,) = [g for g in m.root.groups if g.name == line]
    inside = [s.get("C516/5025") for _, s in walk(first_line) if s.tag == "MOA"]
    assert inside == ["203"]
    assert [s.tag for s in m.root.segments][-2:] == ["UNS", "UNT"]


def test_known_faults_of_the_directory_source_are_corrected():
    """DECISIONS.md ruling 4. D.01B lists only 3055 in NAD C819 and only 1082 in LIN C829. In the directories
    beside it C819 is 3229, 1131, 3055, 3228 (D.14B) and C829 is 5495, 1082 (D.96A)."""
    head = [HEAD[0], "NAD+SU+++Muster GmbH+Weg 1+Berlin+:::Mitte+10115+DE", HEAD[2]]
    (m,) = parse(interchange(invoice(head=head, line=["LIN+2++4000001000005:SRV+1:1", *LINE[1:]])))
    seller = [s for _, s in walk(m.root) if s.tag == "NAD"][0]
    assert (seller.get("C819/3228"), seller.get("3251"), seller.get("3207")) == ("Mitte", "10115", "DE")
    lin = one(m, "LIN")
    assert (lin.get("1082"), lin.get("C829/5495"), lin.get("C829/1082")) == ("2", "1", "1")


# --- several interchanges in one file (ruling 21) -------------------------------------------------------

def test_every_interchange_in_a_file_is_read():
    """Catches invoices that vanish because reading stops at the first UNZ."""
    def one(ref, una="", sep="+", end="'"):
        body = ["UNB+UNOC:3+A+B+280101:1200+I" + ref, f"UNH+{ref}+INVOIC:D:01B:UN", f"BGM+380+N{ref}+9",
                "DTM+137:20280103:102",
                "UNS+S", "MOA+9:1", "UNT+6+" + ref, "UNZ+1+I" + ref]
        return (una + "".join(s.replace("+", sep) + end for s in body)).encode()
    first, second = one("1"), one("2", una="UNA:|.? ~", sep="|", end="~")
    for gap in (b"", b"\r\n"):
        data = first + gap + second
        messages = parse(data)
        assert [m.ref for m in messages] == ["1", "2"]
        numbers = [s for m in messages for s in m.root.segments if s.tag == "BGM"]
        assert [s.get("C106/1004") for s in numbers] == ["N1", "N2"]
        for s in numbers:  # positions refer to the whole file
            assert data[s.offset:s.offset + 3] == b"BGM"
        assert [s.index for s in numbers] == [3, 11]
        assert not [p for m in messages for p in m.problems]


# --- faults found by the reviewer -----------------------------------------------------------------------

def _message(ref, *lines, summary=("UNS+S", "MOA+9:1")):
    body = [f"UNH+{ref}+INVOIC:D:01B:UN", f"BGM+380+N{ref}+9", "DTM+137:20280103:102", *lines, *summary]
    return [*body, f"UNT+{len(body) + 1}+{ref}"]


def _file(*segments):
    return ("UNB+UNOC:3+A+B+280101:1200+I1'" + "".join(s + "'" for s in segments)).encode("latin-1")


def _segment(message, tag, element, value):
    return next(s for s in message.root.walk() if s.tag == tag and s.get(element) == value)


def test_a_false_object_length_does_not_swallow_an_invoice():
    """The first object claims 105 bytes, which end inside the second object; UNP says 3."""
    second = "'".join(_message("2")) + "'"
    lie = "abcUNP+3+1'" + second + "UNO+2+R+AA+3'xyz"
    data = ("UNB+UNOC:3+A+B+280101:1200+I1'" + "'".join(_message("1")) + "'"
            + f"UNO+1+R+AA+{len(lie)}'" + lie + "UNP+3+2'UNZ+2+I1'").encode()
    messages = parse(data)
    assert [m.ref for m in messages] == ["1", "2"] or any(
        p.code == "object_length" for m in messages for p in m.problems)
    assert any("UNP" in p for m in messages for p in m.problems)  # 3 against the declared length


def _with_object(length, trailer):
    """Invoice 1, an object of 'abc' plus the whole invoice 2, then the UNP segment."""
    first, second = ("'".join(_message(ref)) + "'" for ref in "12")
    n = len("abc" + second) if length is None else length
    return (f"UNB+UNOC:4+A+B+20280101:1200+I1'{first}UNO+1+R+AA+{n}'abc{second}"
            f"UNP+{trailer or n}+1'UNZ+2+I1'").encode()


def test_an_invoice_before_the_first_unp_is_read_if_the_length_is_wrong():
    """UNO says 7, UNP says 1: nothing confirms that invoice 2 belongs to the object."""
    messages = parse(_with_object(7, 1))
    assert [m.ref for m in messages] == ["1", "2"]
    assert any(p.code == "object_length" for m in messages for p in m.problems)


def test_an_invoice_inside_a_confirmed_object_is_reported():
    """UNO and UNP agree, so the object stays closed, but the user learns that a message sits in it."""
    m, = parse(_with_object(None, None))
    found = [p for p in m.problems if p.code == "message_in_object"]
    assert len(found) == 1 and "UNH" in found[0]


def test_trailer_problems_reach_every_message():
    """25 stray segments must not push the wrong UNZ count out of the first messages."""
    stray = ["FTX+AAI"] * 25
    messages = parse(_file(*_message("1"), *stray, *_message("2"), *_message("3"), "UNZ+9+I1"))
    assert [m.ref for m in messages] == ["1", "2", "3"]
    for m in messages:
        assert any("UNZ" in p for p in m.problems), m.ref


def test_segments_after_a_misplaced_one_are_flagged():
    """QTY after the tax group is out of order; MOA 203 lands in the tax group and must not look sound."""
    m, = parse(_file(*_message("1", "LIN+1", "TAX+7+VAT+++:::19+S", "MOA+124:3.80", "QTY+47:2:H87",
                               "MOA+203:20"), "UNZ+1+I1"))
    assert _segment(m, "QTY", "C186/6063", "47").problem
    assert _segment(m, "MOA", "C516/5025", "203").problem
    assert not _segment(m, "MOA", "C516/5025", "124").problem


def test_segments_after_an_unplaced_line_are_flagged():
    """A LIN after UNS fits nowhere; its amounts must not pass as invoice totals or VAT breakdown."""
    m, = parse(_file(*_message("1", "LIN+1", "MOA+203:1", summary=(
        "UNS+S", "MOA+77:1", "LIN+2", "MOA+203:7", "TAX+7+VAT+++:::19+S", "MOA+124:7.6")), "UNZ+1+I1"))
    assert not _segment(m, "MOA", "C516/5025", "77").problem
    for tag, element, value in (("LIN", "1082", "2"), ("TAX", "5283", "7"), ("MOA", "C516/5025", "124")):
        assert _segment(m, tag, element, value).problem, tag
    assert [s for s in m.root.walk() if s.tag == "MOA" and s.get("C516/5004") == "7"][0].problem


def test_a_line_break_inside_a_value_is_reported():
    """Files wrapped at a fixed width: '2028010\\r\\n3' is not a date and 'Selle\\r\\nr' is not a name."""
    m, = parse(_file(*_message("1", "NAD+SE+++Selle\r\nr GmbH"), "UNZ+1+I1"))
    assert any(p.code == "line_break" and "NAD" in p for p in m.problems)


@pytest.mark.parametrize("kind", ["objects", "junk", "strays"])
def test_hostile_files_take_linear_time(kind):
    """Double the size may take about double the time; quadratic code takes four times as long."""
    def build(n):
        if kind == "objects":
            return _file(*_message("1"), *["UNO+1+R+AA+999999"] * n, "UNZ+1+I1")
        if kind == "junk":
            return b"".join(_file(*_message("1"), "UNZ+1+I1") + b"junk" for _ in range(n // 8))
        return _file(*(s for i in range(n // 8) for s in (*_message(str(i)), "XXX+1")), "UNZ+1+I1")
    def seconds(n):
        data = build(n)
        start = time.perf_counter()
        parse(data)
        return time.perf_counter() - start
    small, large = seconds(8_000), seconds(32_000)
    assert large < 3 and large < max(small, 0.02) * 9, (small, large)


# --- third review
FRAGMENTS = ["'", "''", "+", ":", "?", "\n", " ", "UNA:+.? '", "UNB+UNOC:3+A+B+280101:1200+I1'",
             "UNG+INVOIC+A+B'",
             "UNH+1+INVOIC:D:01B:UN'", "UNH+2+ORDERS:D:96A:UN'", "BGM+380+N1+9'", "DTM+137:20280103:102'",
             "LIN+1'",
             "MOA+203:1'", "TAX+7+VAT+++:::19+S'", "T4X+7'", "UNS+S'", "UNT+3+1'", "UNE+1+1'", "UNZ+1+I1'",
             "UNO+1+R+AA+3'", "abc", "UNP+3+1'", "\x00", "ü"]


SOME = st.lists(st.sampled_from(FRAGMENTS), max_size=6).map("".join)


@settings(max_examples=400, deadline=None)
@given(st.sampled_from(["", "UNB+UNOC:3+A+B+280101:1200+I1'"]), SOME, SOME, SOME, SOME, st.integers(0, 6))
def test_a_damaged_message_is_read_or_refused(head, before, inside, after, end, cut):
    """Every message read has its problems listed; nothing but EdifactError may come out."""
    from invoic_check.edifact.lexer import EdifactError

    whole = [s + "'" for s in _message("1", "LIN+1", "MOA+203:1")]
    text = head + before + "".join(whole[:cut]) + inside + "".join(whole[cut:]) + after + end
    try:
        messages = parse(text.encode("latin-1"))
    except EdifactError:
        return
    assert all(isinstance(p, str) for m in messages for p in m.problems)


def test_a_doubled_terminator_at_the_end_is_reported():
    m, = parse("".join(s + "'" for s in _message("1")).encode() + b"'")
    assert m.ref == "1" and any(p.code == "empty_segment" for p in m.problems)


def test_a_surplus_segment_after_a_lost_one_stays_in_doubt():
    """Nine MOA fill the 19 % group, the trigger of the 7 % group is broken: MOA 124 may belong to either."""
    m, = parse(_file(*_message("1", "LIN+1", summary=("UNS+S", "MOA+77:1", "TAX+7+VAT+++:::19+S",
                                                    *["MOA+125:949.62"] * 9, "T4X+7+VAT+++:::7+S",
                                                    "MOA+124:25.55")), "UNZ+1+I1"))
    doubtful = _segment(m, "MOA", "C516/5025", "124")
    assert doubtful.problem and doubtful.problem.segment != doubtful.index
    assert any(p.segment == doubtful.index and p.code == "too_many" for p in m.problems)
