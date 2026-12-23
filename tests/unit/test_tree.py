import re

import pytest
from hypothesis import given
from hypothesis import strategies as st
from iso20625 import differences, from_tree, from_xml
from lxml import etree

from invoic_check.edifact.directory import CORRECTIONS, Element, GroupDef, load_directory
from invoic_check.edifact.tree import parse
from invoic_check.model import Source
from invoic_check.paths import vendor_dir

EDIFACT = vendor_dir() / "en16931" / "edifact"


def message(body: str, directory: str = "D:01B"):
    count = len(re.findall(r"(?<!\?)'", body)) + 2
    text = f"UNB+UNOC:3+S+R+240101:1200+I'UNH+M+INVOIC:{directory}:UN:EAN010'{body}UNT+{count}+M'UNZ+1+I'"
    return parse(text.encode("latin-1"))[0]


def places(msg) -> list[str]:
    return [f"{s.group}:{s.tag}" for s in msg.root.walk()]


def codes(msg) -> list[str]:
    return [p.code for p in msg.problems]


HEAD = "BGM+380+1'DTM+137:20240101:102'"
TAIL = "UNS+S'MOA+77:1'"

# --- the official ISO 20625 twins of the samples -----------------------------------------------------------

COMMON = "UNH S009[1]/0110#1: TXT '16B' XML None"  # the XSD has no place for element 0110
OTHER = {5: ["SG52[1] MOA C516[1]/5004#1: TXT '4000.00' XML '4000'",
             "SG52[5] MOA C516[1]/5004#1: TXT '675.00' XML '675'"],
         8: ["SG27[1] IMD C273[1]/7008#1: TXT 'Getransporteerde kWh\ufffds' XML 'Getransporteerde kWh\\x92s'",
             "SG27[1]/SG28[1] MOA C516[1]/5004#1: TXT '140.80' XML '140.8'",
             "SG27[1]/SG30[1] PRI C509[1]/5118#1: TXT '0.00880' XML '0.0088'",
             "SG27[3]/SG30[1] PRI C509[1]/5118#1: TXT '15.24000' XML '15.24'",
             "SG27[4]/SG30[1] PRI C509[1]/5118#1: TXT '1.530000' XML '1.53'",
             "SG27[6]/SG28[1] MOA C516[1]/5004#1: TXT '56.50' XML '56.5'",
             "SG27[7]/SG30[1] PRI C509[1]/5118#1: TXT '83.340000' XML '83.34'",
             "SG27[8]/SG30[1] PRI C509[1]/5118#1: TXT '190.310000' XML '190.31'",
             "SG27[9]/SG30[1] PRI C509[1]/5118#1: TXT '64.210000' XML '64.21'",
             "SG27[10]/SG30[1] PRI C509[1]/5118#1: TXT '64.46000' XML '64.46'"]}
LINE_BREAKS = {2: 1, 8: 2, 9: 1}  # FTX texts whose line breaks the XML dropped


@pytest.mark.parametrize("n", range(1, 10))
def test_tree_agrees_with_official_xml(n):
    msg, = parse((EDIFACT / "examples" / f"EDIFACT_EXAMPLE{n}.TXT").read_bytes())
    ours = from_tree(msg.root)
    theirs = from_xml((EDIFACT / "examples" / f"EDIFACT_EXAMPLE{n}.xml").read_bytes())
    assert len(ours) > 35
    found = differences(ours, theirs)
    breaks = [d for d in found if "\\n" in d]
    assert [d for d in found if d not in breaks] == [COMMON, *OTHER.get(n, [])]
    assert len(breaks) == LINE_BREAKS.get(n, 0)
    for line in breaks:
        txt, xml = line.removeprefix("FTX C108[1]/4440#1: TXT ").split(" XML ")
        assert txt.replace("\\n", "") == xml
    allowed = {"reference"} | ({"count"} if n in (2, 5) else set()) | ({"undecodable"} if n == 8 else set())
    allowed |= {"line_break"} if n in LINE_BREAKS else set()
    assert set(codes(msg)) == allowed
    assert [(o.reference, o.length) for o in msg.objects] == ([("P1", 104)] if n in (2, 5) else [])


@pytest.mark.parametrize("name, count", [("0", 37), ("0a", 34)])
def test_samples_with_a_wrong_segment_count(name, count):
    msg, = parse((EDIFACT / "examples" / f"EDIFACT_EXAMPLE{name}.TXT").read_bytes())
    assert codes(msg) == ["count"] and f"UNT says 171 but there are {count} segments" in msg.problems[0]


# --- directories --------------------------------------------------------------------------------------------

def _xsd():
    ns = "{http://www.w3.org/2001/XMLSchema}"
    root = etree.parse(EDIFACT / "schema" / "INVOIC_D14B_ISO20625.xsd").getroot()
    return {e.get("name"): [(c.get("ref") or c.get("name"), c.get("maxOccurs", "1"), c.get("minOccurs", "1"))
                            for c in e.iterfind(f"{ns}complexType/{ns}sequence/{ns}element")]
            for e in root.iter(f"{ns}element") if e.get("name")}


def _bare(name: str) -> str:
    return re.sub(r"_\d+$", "", name[2:])


def test_corrected_d14b_layouts_equal_the_official_schema():
    xsd, directory, compared = _xsd(), load_directory("D14B"), 0
    for name, children in xsd.items():
        tag = name[2:]
        if not re.fullmatch(r"S_[A-Z]{3}", name) or tag in ("UNA", "UNB", "UNH"):
            continue
        layout = [Element(_bare(c), tuple(_bare(p) for p, m, _ in xsd[c] for _ in range(int(m)))
                          if c.startswith("C_") else ())
                  for c, limit, _ in children for _ in range(int(limit))]
        assert tuple(layout) == directory.layouts[tag], tag
        compared += 1
    assert compared > 35


def test_d14b_structure_equals_the_official_schema():
    xsd = _xsd()

    def compare(name: str, rule: GroupDef) -> int:
        groups = {c.name: c for c in rule.children if isinstance(c, GroupDef)}
        theirs = [(_bare(c), limit, least != "0") for c, limit, least in xsd[name] if _bare(c) != "OBJECT"]
        ours = [(getattr(c, "name", c.tag), str(c.max), c.required) for c in rule.children]
        # the only difference: the source allows 99999 line groups, the schema (and D96A) 9999999
        assert [("SG27", "9999999", False) if o[0] == "SG27" else o for o in ours] == theirs
        return 1 + sum(compare(c, groups[_bare(c)]) for c, _, _ in xsd[name] if c.startswith("G_SG"))

    assert compare("M_INVOIC", load_directory("D14B").invoic) == 56


def test_corrections_and_codes():
    for fix in CORRECTIONS:
        layout = load_directory(fix.directory).layouts[fix.tag]
        assert [e for e in layout if e.id == fix.faulty.id] == list(fix.correct) and fix.reason
    d01b = load_directory("D01B")
    assert d01b is load_directory("D01B")
    assert d01b.code("5025", "203")[0] == "Line item amount"
    assert d01b.code("5025", "nope") is None and d01b.code("5305", "AE") is None
    assert d01b.has_codes("5025") and not d01b.has_codes("6345")
    with pytest.raises(LookupError):
        load_directory("D77X")


# --- grouping ----------------------------------------------------------------------------------------------

def test_groups_of_a_d01b_invoice():
    msg = message(HEAD + "RFF+ON:1'NAD+SU'RFF+VA:X'NAD+BY'CTA+IC'COM+1:TE'CUX+2:EUR:4'"
                  "ALC+A'MOA+8:1'TAX+7+VAT'LIN+1'QTY+47:1'MOA+203:1'PRI+AAA:1'RFF+ON::1'TAX+7+VAT'MOA+125:1'ALC+C'MOA+23:1'"
                  "LIN+2'IMD+A'UNS+S'MOA+77:1'TAX+7+VAT'MOA+124:1'MOA+125:1'TAX+7+VAT'MOA+124:1'ALC+A'MOA+8:1'")
    assert msg.problems == []
    assert places(msg) == """
        :UNH :BGM :DTM SG1[1]:RFF SG2[1]:NAD SG2[1]/SG3[1]:RFF SG2[2]:NAD SG2[2]/SG5[1]:CTA
        SG2[2]/SG5[1]:COM SG7[1]:CUX SG16[1]:ALC SG16[1]/SG20[1]:MOA SG16[1]/SG22[1]:TAX SG26[1]:LIN
        SG26[1]:QTY SG26[1]/SG27[1]:MOA SG26[1]/SG29[1]:PRI SG26[1]/SG30[1]:RFF SG26[1]/SG34[1]:TAX
        SG26[1]/SG34[1]:MOA SG26[1]/SG39[1]:ALC SG26[1]/SG39[1]/SG42[1]:MOA SG26[2]:LIN SG26[2]:IMD :UNS
        SG50[1]:MOA SG52[1]:TAX SG52[1]:MOA SG52[1]:MOA SG52[2]:TAX SG52[2]:MOA
        SG53[1]:ALC SG53[1]:MOA :UNT""".split()
    assert (msg.ref, msg.directory, msg.association, msg.decimal_mark) == ("M", "D01B", "EAN010", ".")
    assert [g.name for g in msg.root.subs("TAX", "summary")] == ["SG52", "SG52"]
    assert msg.root.subs("LIN") == msg.root.subs("SG26") == msg.root.subs("LIN", "detail")
    assert msg.root.subs("ALC", "header")[0].index == 1
    assert msg.root.subs("NAD")[1].subs("SG5")[0].segs("COM")[0].get("C076/3148") == "1"


def test_same_invoice_in_d96a_uses_other_numbers():
    msg = message(HEAD + "NAD+SU'LIN+1'MOA+203:1'UNS+S'MOA+77:1'TAX+7+VAT'MOA+124:1'", "D:96A")
    assert msg.problems == []
    assert [g.name for g in msg.root.groups] == ["SG2", "SG25", "SG48", "SG50"]


@pytest.mark.parametrize("body, code, where", [
    (HEAD + "LIN+1'QTY+47:1'IMD+A'" + TAIL, "out_of_order", "SG26[1]:IMD"),
    (HEAD + "PAI+::30'PAI+::42'" + TAIL, "too_many", ":PAI"),
    (HEAD + "CUX+2:EUR'RFF+ON:1'NAD+BY'" + TAIL, "out_of_order", "SG1[1]:RFF"),
    (HEAD + "ZZZ+1'" + TAIL, "unplaced", "UNPLACED[1]:ZZZ"),
    (HEAD + "PIA+5'" + TAIL, "unplaced", "UNPLACED[1]:PIA"),
    (HEAD + "UNS+S'MOA+77:1'NAD+SU'", "unplaced", "UNPLACED[1]:NAD"),
    (HEAD + "UNS+S'MOA+77:1'TAX+7'MOA+1:1'PAI+::30'", "unplaced", "UNPLACED[1]:PAI")])
def test_misplaced_segments_are_kept_and_reported(body, code, where):
    msg = message(body)
    assert codes(msg) == [code] and where in places(msg)
    assert msg.problems[0].segment in [s.index for s in msg.root.walk() if f"{s.group}:{s.tag}" == where]


def test_after_a_step_back_children_follow_their_group():
    msg = message(HEAD + "NAD+SU'CUX+2:EUR'NAD+BY'RFF+VA:X'CTA+IC'" + TAIL)
    assert places(msg)[3:6] == ["SG2[1]:NAD", "SG7[1]:CUX", "SG2[2]:NAD"]
    assert places(msg)[6:8] == ["SG2[2]/SG3[1]:RFF", "SG2[2]/SG5[1]:CTA"]
    assert codes(msg) == ["out_of_order"]


def test_tax_after_uns_is_summary_even_without_totals():
    msg = message(HEAD + "LIN+1'TAX+7+VAT'UNS+S'TAX+7+VAT'MOA+124:1'")
    assert places(msg)[3:-1] == ["SG26[1]:LIN", "SG26[1]/SG34[1]:TAX", ":UNS", "SG52[1]:TAX", "SG52[1]:MOA"]
    assert codes(msg) == ["required_missing"]  # SG50 MOA


def test_missing_uns_and_other_messages():
    assert set(codes(message(HEAD + "LIN+1'MOA+77:1'"))) == {"required_missing"}
    other = parse(b"UNH+1+ORDERS:D:96A:UN'BGM+220'UNT+3+1'")[0]
    assert "message_type" in codes(other)
    assert [s.tag for s in other.root.subs("UNPLACED")[0].segments] == ["BGM", "UNT"]
    assert "unknown_directory" in codes(message(HEAD, "D:77X"))
    assert codes(message(HEAD + TAIL, "D:97A")) == ["unchecked_directory"]


def test_problems_go_to_their_own_message():
    good = "UNH+{}+INVOIC:D:01B:UN'" + HEAD + TAIL
    text = "UNB+UNOC:3+S+R+240101:1200+I'" + good.format("A") + "UNT+6+A'"
    text += good.format("B") + "UNT+7+B'UNZ+3+I'"
    first, second = parse(text.encode())
    assert [p.segment for p in first.problems] == [14]  # UNZ count, shared by all
    assert [p.segment for p in second.problems] == [13, 14]


def test_several_interchanges_with_mandatory_segments_have_no_problems():
    def one(ref, una="", sep="+", end="'"):
        body = f"UNB+UNOC:3+A+B+280101:1200+I{ref}'UNH+{ref}+INVOIC:D:01B:UN'"
        body += f"{HEAD}{TAIL}UNT+6+{ref}'UNZ+1+I{ref}'"
        return una + body.replace("+", sep).replace("'", end)
    for gap in ("", "\r\n"):
        data = (one("1") + gap + one("2", una="UNA:|.? ~", sep="|", end="~")).encode()
        messages = parse(data)
        found = [m.root.segs("BGM")[0] for m in messages]
        assert [m.ref for m in messages] == ["1", "2"] and [s.index for s in found] == [3, 11]
        assert all(data[s.offset:s.offset + 3] == b"BGM" for s in found)
        assert [p for m in messages for p in m.problems] == []


def flagged(msg) -> list[str]:
    return [f"{s.tag}{s.index}" for s in msg.root.walk() if s.problem]


@pytest.mark.parametrize("body, expected", [
    # a mistyped NAD: the VAT ID after it belongs to the buyer, not to the seller; the next NAD is sound again
    ("NAD+SE'NDA+BY'RFF+VA:X'CTA+IC'NAD+DP'RFF+VA:Y'", "NDA6 RFF7 CTA8"),
    ("RFF+ON:1'NDA+BY'RFF+VA:X'CUX+2:EUR'LIN+1'QTY+47:1'", "NDA6 RFF7 CUX8"),
    # a mistyped LIN: everything up to the next LIN is in doubt
    ("LIN+1'QTY+47:1'LNI+2'QTY+47:2'MOA+203:1'TAX+7'LIN+3'QTY+47:1'", "LNI7 QTY8 MOA9 TAX10"),
    # known but too late: NAD and what follows until the point already reached
    ("NAD+SE'CUX+2:EUR'NAD+BY'RFF+VA:X'NAD+DP'CUX+2:USD'", "NAD7 RFF8 NAD9"),
    ("NAD+SE'FTX+AAI'RFF+VA:X'CUX+2:EUR'LIN+1'", "FTX6 RFF7"),
    ("NAD+SE'RFF+VA:X'CUX+2:EUR'LIN+1'QTY+47:1'", "")])
def test_doubt_spreads_to_what_may_belong_to_a_misplaced_segment(body, expected):
    msg = message(HEAD + body + TAIL)
    assert flagged(msg) == expected.split()
    assert {s.problem for s in msg.root.walk() if s.problem} <= set(msg.problems)


def test_a_later_fault_keeps_the_older_doubt():
    msg = message(HEAD + "LIN+1'TAX+7'LNI+2'PAI+::30'MOA+1:1'MOA+2:1'MOA+3:1'QTY+47:1'LIN+3'" + TAIL)
    lost = next(p for p in msg.problems if "LNI" in p)
    assert flagged(msg) == ["LNI7", "PAI8", "MOA9", "MOA10", "MOA11", "QTY12"]
    assert {s.problem for s in msg.root.walk() if s.problem} == {lost}
    assert codes(msg) == ["unplaced", "out_of_order", "too_many", "out_of_order"]


def test_surplus_total_without_uns_is_in_doubt():
    msg = message(HEAD + "LIN+1'TAX+7'MOA+1:1'MOA+2:1'MOA+3:1'")
    assert "too_many" in codes(msg)
    assert {s.problem.code for s in msg.root.walk() if s.problem} == {"required_missing"}


@pytest.mark.parametrize("before, after", [
    ("", "'"), ("", "''\n'"), ("", "UNZ+1+I'junk"), ("", "UNZ+1+I'UNB+UNOC:3+S'UNZ+0+I'junk"),
    ("UNB+UNOC:3+S'UNZ+0+I'junk ", "'"), ("UNB+UNOC:3+S'UNZ+0+I'UNA::::::", "UNZ+1+I'UNA::::::")])
def test_every_problem_has_the_number_of_a_segment(before, after):
    text = before + "UNB+UNOC:3+S+R+240101:1200+I'UNH+M+INVOIC:D:01B:UN'" + HEAD + TAIL + "UNT+6+M'" + after
    msg, = parse(text.encode())
    segments = {s.index for s in msg.interchange.segments}
    assert msg.problems and {p.segment for p in msg.interchange.problems + msg.problems} <= segments


def test_unread_messages_are_in_doubt_as_a_whole():
    assert flagged(message("BGM+380+1'", "D:77X")) == ["BGM3", "UNT4"]


def test_decimal_mark_that_is_not_in_force_is_reported_once():
    msg = message(HEAD + "LIN+1'QTY+47:1,5'PRI+AAA:1.234,50'FTX+AAI+++1,50'UNS+S'MOA+77:1,50'")
    hint, = [p for p in msg.problems if p.code == "decimal_mark"]
    assert "QTY C186/6060 '1,5'" in hint and "no UNA" in hint and "2 more" in hint and hint.segment == 6
    assert msg.root.subs("MOA", "summary")[0].segments[0].get("C516/5004") == "1,50"
    assert codes(message(HEAD + "UNS+S'MOA+77:1.50'")) == []
    assert codes(message(HEAD + "UNS+S'MOA+77:1,234.56'")) == ["decimal_mark"]


def test_totals_without_uns_are_in_doubt():
    msg = message(HEAD + "LIN+1'MOA+203:1'LIN+2'QTY+47:1'MOA+203:1'TAX+7'MOA+77:2'MOA+124:1'")
    assert flagged(msg) == ["MOA9", "TAX10", "MOA11", "MOA12"]


def test_interchange_problems_reach_every_message():
    one = "UNH+{0}+INVOIC:D:01B:UN'" + HEAD + TAIL + "UNT+6+{0}'"
    unb = "UNB+UNOC:3+S+R+240101:1200+I'"
    for stray in (0, 30):  # with and without the cut to those nearby
        for end, code in (("UNZ+9+I'", "count"), ("", "no_unz"), ("UNZ+3+I'junk", "text_after_unz")):
            body = one.format(1) + "XXX'" * stray + one.format(2) + one.format(3)
            messages = parse((unb + body + end).encode())
            assert len(messages) == 3 and all(codes(m).count(code) == 1 for m in messages), (stray, code)
    groups = "".join(f"UNG+INVOIC+S+R+240101:1200+G{i}+UN+D:01B'" + one.format(1) + one.format(2)
                     + f"UNE+7+G{i}'" for i in range(30))
    for i, msg in enumerate(parse((unb + groups + "UNZ+30+I'").encode())):
        last = msg.root.segments[-1].index
        own = next(s.index for s in msg.interchange.segments if s.tag == "UNE" and s.index > last)
        assert [p.segment for p in msg.problems].count(own) == 1, i


def test_many_problems_outside_messages_stay_near_their_message():
    one = "UNH+{0}+INVOIC:D:01B:UN'" + HEAD + TAIL + "UNT+6+{0}'XXX+{0}'"
    text = "UNB+UNOX:3+S+R+240101:1200+I'" + "".join(one.format(i) for i in range(50)) + "UNZ+50+I'"
    messages = parse(text.encode())
    assert codes(messages[0]) == ["charset", "more_problems", "outside_message"]
    assert codes(messages[20]) == ["charset", "outside_message", "more_problems", "outside_message"]
    assert "48 more problems" in next(p for p in messages[20].problems if p.code == "more_problems")
    assert len(messages[0].interchange.problems) == 51


# --- element access ----------------------------------------------------------------------------------------

def test_occurrences_and_directory_differences():
    msg = message(HEAD + "NAD+SU+++One::Three+Street+Town+BY:::Bavaria+80331+DE'CUX+2:EUR:4+3:USD:11+1.1'"
                  "LIN+1+++1:7'PIA+5+A:SA+B:IN'" + TAIL)
    nad, cux = msg.root.subs("NAD")[0].segments[0], msg.root.subs("CUX")[0].segments[0]
    lin, pia = msg.root.subs("LIN")[0].segments
    assert [nad.get("C080/3036", n) for n in (1, 2, 3, 9)] == ["One", None, "Three", None]
    assert nad.all("C080/3036") == [(1, "One"), (3, "Three")]
    assert (nad.get("C819/3228"), nad.get("3251"), nad.get("3207")) == ("Bavaria", "80331", "DE")
    assert (lin.get("1082"), lin.get("C829/5495"), lin.get("C829/1082")) == ("1", "1", "7")
    assert pia.get("C212/7140", 2) == pia.get("C212[2]/7140") == "B" and pia.get("C212[1]/7143") == "SA"
    assert pia.get("C212[2]/7140", 2) is None
    assert (cux.get("C504[2]/6345"), cux.get("5402")) == ("USD", "1.1")
    bgm = msg.root.segs("BGM")[0]
    assert bgm.get("1004") is None and bgm.get("C106/1004") == "1" == bgm.first("C106/1004", "1004")
    old = message(HEAD + TAIL, "D:96A").root.segs("BGM")[0]
    assert old.get("C106/1004") is None and old.get("1004") == "1" == old.first("C106/1004", "1004")
    assert old.which("C106/1004", "1004") == "1004" and old.first("1225") is None
    assert nad.source("C080/3036", 3) == Source(nad.index, "NAD", "SG2[1]", "C080/3036#3", "Three",
                                                  nad.offset)
    assert old.source("1004").element == "1004" and nad.source("C080/3036", 2).raw == ""
    with pytest.raises(ValueError):
        nad.get("C080-3036")


def test_data_the_directory_does_not_define_is_reported():
    msg = message("BGM+380+1:2:3:4'DTM+137:20240101:102+x'" + TAIL)
    assert codes(msg) == ["unknown_element", "unknown_element"]
    assert "'4'" in msg.problems[0] and "element 2, component 1 holds 'x'" in msg.problems[1]


TAGS = "BGM DTM FTX RFF NAD CTA COM TAX MOA CUX PAT ALC PCD LIN PIA IMD QTY PRI UNS LOC ZZZ".split()


@given(st.lists(st.sampled_from(TAGS), max_size=40), st.sampled_from(["D:96A", "D:01B", "D:14B"]))
def test_no_segment_is_ever_dropped_or_moved(sequence, directory):
    msg = message("".join(f"{t}+1'" for t in sequence), directory)
    assert [s.tag for s in msg.root.walk()] == ["UNH", *sequence, "UNT"]
    for group in msg.root.subs("UNPLACED"):
        assert {s.index for s in group.segments} <= {p.segment for p in msg.problems}
    if "UNS" in sequence:
        uns = sequence.index("UNS") + 3  # UNB and UNH come first
        sections = {g.path: g.section for g in msg.root.groups}
        for s in msg.root.walk():
            if s.group and not s.group.startswith("UNPLACED"):
                assert (sections[s.group.split("/")[0]] == "summary") == (s.index > uns)
