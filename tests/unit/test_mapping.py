import pytest
from test_tree import message

from invoic_check.edifact.directory import load_directory
from invoic_check.edifact.tree import parse
from invoic_check.mapping.engine import map_message
from invoic_check.mapping.roles import CODES, GROUPS
from invoic_check.model import Status
from invoic_check.paths import vendor_dir

SAMPLES = sorted((vendor_dir() / "en16931" / "edifact" / "examples").glob("*.TXT"))
SELLER = "NAD+SE+4000001000005::9++Muster:GmbH+Weg 1+Ulm++89073+DE'RFF+VA:DE1'"
BUYER = "NAD+BY+4000002000004::9++Kunde AG+Allee 2+Bonn++53111+DE'"
LINE = ("LIN+1++4000001000005:EN'IMD+A++:::Schraube'QTY+47:2:PCE'MOA+203:20.00'PRI+AAA:10'"
        "TAX+7+VAT+++:::19+S'")
TOTALS = ("UNS+S'MOA+125:20.00'MOA+124:3.80'MOA+77:23.80'MOA+9:23.80'TAX+7+VAT+++:::19+S'MOA+125:20.00'"
          "MOA+124:3.80'")


def build(header="", parties=SELLER + BUYER, middle="CUX+2:EUR:4'", lines=LINE, totals=TOTALS, dates=True,
          kind="380", directory="D:01B"):
    head = f"BGM+{kind}+R1+9'" + ("DTM+137:20240105:102'DTM+35:20240103:102'" if dates else "")
    return map_message(message(head + header + parties + middle + lines + totals, directory))


def status(inv, path):
    found = inv.at(path)
    return found.status if found else None


def test_a_common_d01b_invoice():
    inv = build()
    expected = {"BT-1": "R1", "BT-2": "2024-01-05", "BT-3": "380", "BT-5": "EUR", "BG-4/BT-27": "Muster GmbH",
                "BG-4/BT-29[1]": "4000001000005", "BG-4/BT-31": "DE1", "BG-7/BG-8/BT-52": "Bonn",
                "BG-13/BT-72": "2024-01-03", "BG-22/BT-109": "20.00", "BG-22/BT-110": "3.80",
                "BG-22/BT-112": "23.80", "BG-22/BT-115": "23.80", "BG-23[1]/BT-116": "20.00",
                "BG-23[1]/BT-119": "19", "BG-25[1]/BG-31/BT-153": "Schraube", "BG-25[1]/BT-130": "PCE"}
    assert {p: inv.value(p) for p in expected} == expected
    assert inv.at("BG-4/BT-29[1]").attrs == {"scheme": "0088"}
    assert status(inv, "BG-4/BT-27") == Status.DIFFERENT_FORM
    assert status(inv, "BG-22/BT-112") == Status.ONE_TO_ONE  # ruling 39
    assert not [f for f in inv.findings if f.status == Status.MISSING] and inv.warnings == []


def test_d96a_uses_the_same_rules_with_other_groups():
    inv = build(directory="D:96A")
    assert inv.value("BT-1") == "R1" and inv.value("BG-22/BT-112") == "23.80"
    assert inv.value("BG-25[1]/BT-129") == "2" and inv.value("BG-23[1]/BT-117") == "3.80"
    assert inv.warnings == []


@pytest.mark.parametrize("directory", GROUPS)
def test_role_table_names_groups_that_exist_with_the_right_trigger(directory):
    triggers = {"reference": "RFF", "party": "NAD", "contact": "CTA", "currency": "CUX", "line": "LIN",
                "document": "EFI", "totals": "MOA", "allowance": "ALC", "terms": "PAT"}
    found = {}

    def walk(group):
        for child in getattr(group, "children", ()):
            if hasattr(child, "children"):
                found[child.name] = child.tag
                walk(child)
    walk(load_directory(directory).invoic)
    if directory == "D14B":
        triggers["terms"] = "PYT"
    for role, name in GROUPS[directory].items():
        last = role.split("_")[-1]
        assert found[name] == {"percent": "PCD", "amount": "MOA", "tax": "TAX", "price": "PRI",
                               "summary": "TAX"}.get(last, triggers.get(last)), role
    assert CODES[directory].keys() == CODES["D14B"].keys()


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.stem)
def test_invariants_on_the_official_samples(path):
    for msg in parse(path.read_bytes()):
        inv = map_message(msg)
        assert len({f.path for f in inv.findings}) == len(inv.findings)
        for f in inv.findings:
            if f.status == Status.ONE_TO_ONE:
                assert all(f.target == s.raw for s in f.sources) and f.sources
            else:
                assert f.note, f
            assert (f.target is None) == (f.status not in (Status.ONE_TO_ONE, Status.DIFFERENT_FORM)
                                          and not f.added_by_tool)
        seen = {(s.segment, s.raw) for f in inv.findings for s in f.sources}
        text = "\n".join(inv.warnings)
        for seg in msg.root.walk():  # every segment with content is used or reported
            if seg.tag not in ("UNH", "UNS", "UNT", "CTA", "PYT", "PAT"):
                # ALC and an object reference only say what the segments below them mean
                group = [s for s in msg.root.walk() if s.group.startswith(seg.group)] \
                    if seg.tag in ("ALC", "RFF") else [seg]
                used = any(s.index == at for s in group for at, _ in seen)
                assert used or f"segment {seg.index} " in text, seg


def test_nothing_found_is_said_for_each_vat_detail():
    inv = map_message(message("BGM+'DTM+137'NAD+SE'NAD+BY'UNS+S'"))
    missing = {f.path for f in inv.findings if f.status == Status.MISSING}
    assert missing >= {
        "BT-1", "BT-2", "BT-3", "BT-5", "BG-4/BT-27", "BG-4/BT-31", "BG-4/BT-32", "BG-4/BG-5/BT-35",
        "BG-4/BG-5/BT-37", "BG-4/BG-5/BT-38", "BG-4/BG-5/BT-40", "BG-7/BT-44", "BG-7/BG-8/BT-50",
        "BG-7/BG-8/BT-52", "BG-7/BG-8/BT-53", "BG-7/BG-8/BT-55", "BG-13/BT-72",
        "BG-22/BT-109", "BG-22/BT-110",
        "BG-23[1]/BT-116", "BG-23[1]/BT-117", "BG-23[1]/BT-118", "BG-23[1]/BT-119", "BG-25[1]/BT-129",
        "BG-25[1]/BT-130", "BG-25[1]/BG-31/BT-153"}


def test_unused_content_becomes_a_warning_with_its_meaning():
    inv = build(header="DTM+454:20240109:102'FTX+AAI+++Hallo'",
                middle="CUX+2:EUR:4'PAT+22'DTM+12:20240110:102'")
    text = "\n".join(inv.warnings)
    assert "DTM+454 (Accounting value date) not used: C507/2380 = '20240109'" in text
    assert "PAT+22 (Discount)" in text and "DTM+12 (Terms discount due date/time)" in text
    assert inv.value("BG-1[1]/BT-21") == "AAI" and inv.value("BG-1[1]/BT-22") == "Hallo"


def test_conflicting_and_equal_sources():
    inv = build(header="DTM+137:20240106:102'")
    found = inv.at("BT-2")
    assert found.status == Status.CONFLICTING and found.target is None and len(found.sources) == 2
    assert "20240105" in found.note and "20240106" in found.note
    inv = build(header="DTM+137:240105:101'")
    assert inv.value("BT-2") == "2024-01-05" and len(inv.at("BT-2").sources) == 2


def test_seller_and_supplier():
    supplier = "NAD+SU+++Andere AG+Weg 1+Ulm++89073+DE'"
    assert status(build(parties=SELLER + supplier + BUYER), "BG-4/BT-27") == Status.CONFLICTING
    alone = SELLER.replace("NAD+SE", "NAD+SU")
    assert build(parties=alone + BUYER).value("BG-4/BT-27") == "Muster GmbH"


def test_buyer_and_invoicee():
    other = "NAD+IV+4000003000003::9++Zentrale AG+Ring 3+Kiel++24103+DE'"
    inv = build(parties=SELLER + BUYER + other)
    assert status(inv, "BG-7/BT-44") == status(inv, "BG-7/BG-8/BT-50") == Status.AMBIGUOUS
    assert "Kunde AG" in inv.at("BG-7/BT-44").note and "Zentrale AG" in inv.at("BG-7/BT-44").note
    same = "NAD+IV+4000002000004::9'"
    inv = build(parties=SELLER + "NAD+BY+4000002000004::9'" + BUYER.replace("NAD+BY", "NAD+IV"))
    assert inv.value("BG-7/BT-44") == "Kunde AG"
    assert build(parties=SELLER + BUYER + same).value("BG-7/BT-44") == "Kunde AG"
    assert build(parties=SELLER + BUYER.replace("BY", "IV")).value("BG-7/BT-44") == "Kunde AG"


def test_a_party_known_only_by_number_or_free_text():
    inv = build(parties=SELLER + "NAD+BY+4000002000004::9'")
    found = inv.at("BG-7/BT-44")
    assert found.status == Status.MISSING and "only identified by number 4000002000004" in found.note
    inv = build(parties=SELLER + "NAD+BY++Kunde AG:Allee 2:53111 Bonn'")
    assert status(inv, "BG-7/BT-44") == status(inv, "BG-7/BG-8/BT-52") == Status.FREE_TEXT_ONLY


def test_second_name_part_depends_on_the_directory():
    inv = build(directory="D:14B")
    assert inv.value("BG-4/BT-27") == "Muster" and inv.value("BG-4/BT-28") == "GmbH"


@pytest.mark.parametrize("mark, total, target", [("77:23.80", None, "23.80"), ("77:20.00", None, "20.00"),
                                                 ("388:23.80", None, "23.80"), ("388:24", "77:23.80", None)])
def test_gross_total(mark, total, target):
    extra = f"MOA+{total}'" if total else ""
    inv = build(totals=TOTALS.replace("MOA+77:23.80'", f"MOA+{mark}'{extra}"))
    assert inv.value("BG-22/BT-112") == target
    if target is None:
        assert status(inv, "BG-22/BT-112") == Status.CONFLICTING


def test_supply_date():
    assert status(build(dates=False), "BG-13/BT-72") == Status.MISSING
    sent = build(header="DTM+11:20240103:102'", dates=False).at("BG-13/BT-72")
    assert sent.status == Status.AMBIGUOUS and sent.sources[0].raw == "20240103"
    inv = build(header="DTM+263:20240101-20240131:718'", dates=False)
    assert inv.at("BG-13/BT-72") is None and inv.value("BG-13/BG-14/BT-74") == "2024-01-31"
    period = LINE.replace("QTY", "DTM+167:20240101:102'DTM+168:20240131:102'QTY")
    assert build(lines=period, dates=False).at("BG-13/BT-72") is None \
        or "out of order" in "".join(build(lines=period, dates=False).warnings)
    assert build(dates=False, kind="386").at("BG-13/BT-72") is None


def test_numbers_that_cannot_be_read_stay_visible():
    inv = build(lines=LINE.replace("47:2:PCE", "47:1.000,5:PCE"))
    assert status(inv, "BG-25[1]/BT-129") == Status.AMBIGUOUS
    assert inv.at("BG-25[1]/BT-129").sources[0].raw == "1.000,5"
    text = ("UNA:+,? 'UNB+UNOC:3+S+R+240101:1200+I'UNH+M+INVOIC:D:01B:UN'BGM+380+1'DTM+137:20240105:102'"
            "UNS+S'MOA+9:20,00'UNT+6+M'UNZ+1+I'")
    due = map_message(parse(text.encode())[0]).at("BG-22/BT-115")
    assert due.target == "20.00" and due.status == Status.DIFFERENT_FORM and "comma" in due.note


def test_quantity_without_unit_and_line_without_text():
    inv = build(lines=LINE.replace(":PCE", "").replace("IMD+A++:::Schraube'", ""))
    assert status(inv, "BG-25[1]/BT-130") == Status.AMBIGUOUS
    name = inv.at("BG-25[1]/BG-31/BT-153")
    assert name.status == Status.MISSING and "number 4000001000005" in name.note


def test_undecodable_byte_is_ambiguous():
    text = ("UNB+UNOA:3+S+R+240101:1200+I'UNH+M+INVOIC:D:01B:UN'BGM+380+1'DTM+137:20240105:102'"
            "NAD+SE+++M\u00fcller'UNS+S'UNT+6+M'UNZ+1+I'")
    found = map_message(parse(text.encode("latin-1"))[0]).at("BG-4/BT-27")
    assert found.status == Status.AMBIGUOUS and found.target is None and "'ü'" in found.note


def test_tax_categories_of_older_directories():
    inv = build(totals=TOTALS.replace(":::19+S", ":::7+AA"))
    assert inv.value("BG-23[1]/BT-118") == "S" and "lower rate" in inv.at("BG-23[1]/BT-118").note
    inv = build(header="FTX+AGM+++Steuerschuldnerschaft'", totals=TOTALS.replace(":::19+S", ":::0+AE"))
    assert status(inv, "BG-23[1]/BT-118") == Status.DIFFERENT_FORM
    assert "AE is not in the code list" in inv.warnings[0]
    assert inv.value("BG-23[1]/BT-120") == "Steuerschuldnerschaft"
    assert status(build(totals=TOTALS.replace("+S'", "+A'")), "BG-23[1]/BT-118") == Status.AMBIGUOUS


def test_exemption_note_for_several_exempt_parts_is_ambiguous():
    second = "TAX+7+VAT+++:::0+E'MOA+125:5'"
    exempt = TOTALS.replace(":::19+S", ":::0+Z") + second
    inv = build(header="FTX+AGM+++frei'", totals=exempt)
    assert status(inv, "BG-23[1]/BT-120") == status(inv, "BG-23[2]/BT-120") == Status.AMBIGUOUS
    assert status(build(totals=exempt), "BG-23[2]/BT-120") == Status.MISSING


def test_an_amount_in_another_currency_is_not_taken():
    inv = build(totals=TOTALS.replace("MOA+9:23.80", "MOA+9:23.80:USD"))
    assert inv.at("BG-22/BT-115") is None and any("MOA+9" in w and "'USD'" in w for w in inv.warnings)
    inv = build(middle="CUX+2:EUR:4'CUX+6:USD'", totals=TOTALS.replace("MOA+77", "MOA+176:4.10:USD'MOA+77"))
    assert inv.value("BT-6") == "USD" and inv.value("BG-22/BT-111") == "4.10"
    assert inv.value("BG-22/BT-110") == "3.80"
    inv = build(middle="CUX+2:EUR:4'CUX+6:USD'")
    assert inv.at("BT-6") is None and any("CUX+6" in w for w in inv.warnings)


def test_allowance_in_older_directories():
    inv = build(middle="CUX+2:EUR:4'ALC+A++++DI:::Rabatt'PCD+3:10'MOA+8:2.00'")
    assert inv.value("BG-20[1]/BT-92") == "2.00" and inv.value("BG-20[1]/BT-94") == "10"
    both = build(middle="CUX+2:EUR:4'ALC+A+17:64+++:::Rabatt'MOA+204:2.00'").at("BG-20[1]/BT-97")
    assert both.target == "17 Rabatt" and both.status == Status.DIFFERENT_FORM and len(both.sources) == 2
    assert inv.value("BG-20[1]/BT-97") == "Rabatt" and any("7161 = 'DI'" in w for w in inv.warnings)


def test_preceding_invoice_only_counts_iv_for_corrections():
    reference = "RFF+IV:R0'DTM+171:20231201:102'"
    assert build(header=reference, kind="381").value("BG-3[1]/BT-26") == "2023-12-01"
    inv = build(header=reference)
    assert inv.indexes("BG-3") == [] and any("RFF+IV" in w for w in inv.warnings)


def test_unplaced_segments_are_reported_and_never_used():
    inv = build(dates=False, totals=TOTALS + "DTM+35:20240103:102'")
    assert status(inv, "BG-13/BT-72") == Status.MISSING
    assert any("UNPLACED" in w and "'20240103'" in w for w in inv.warnings)


def test_a_second_bgm_is_a_conflict():
    second = map_message(message("BGM+380+R1'BGM+380+R2'DTM+137:20240105:102'"))
    assert status(second, "BT-1") == Status.CONFLICTING  # one too many, but in its place (ruling 45)
    assert status(build(lines=LINE + "BGM+380+R2'"), "BT-1") == Status.CONFLICTING


def test_delivery_note_stands_in_for_the_despatch_advice():
    inv = build(header="RFF+DQ:L1'")
    assert inv.value("BT-16") == "L1" and status(inv, "BT-16") == Status.DIFFERENT_FORM
    inv = build(header="RFF+DQ:L1'RFF+AAK:A1'")
    assert inv.value("BT-16") == "A1" and any("RFF+DQ" in w and "'L1'" in w for w in inv.warnings)


def test_specification_added_by_the_tool_is_labelled():
    found = build().at("BG-2/BT-24")
    assert found.added_by_tool and found.status == Status.NOT_APPLICABLE and found.target


def test_every_warning_names_its_segment():
    inv = build(header="RFF+ZZZ:1'DTM+454:1:102'", middle="CUX+2:EUR:4'CUX+6:USD'",
                totals=TOTALS + "ALC+A'MOA+131:1'")
    assert len(inv.warnings) >= 5 and all("segment " in w for w in inv.warnings)


def test_other_messages_are_not_mapped():
    inv = map_message(message("BGM+380+1'", "D:07A"))
    assert inv.findings == [] and inv.warnings
