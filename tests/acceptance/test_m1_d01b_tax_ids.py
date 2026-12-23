"""M1-04: tax and register numbers, tax representative in D.01B (BT-30 to BT-32, BT-47, BT-48, BG-11, BG-12).

RFF: segments.xml:1775; VA, AHP, FC, XA, GN: codes.xml:1593, 1053, 1485, 1609, 1499; NAD+LC: codes.xml:3220
(all below vendor/edifact-mapping/src/Mapping/D01B). Catches: a number of another party or of another kind
taken
for the VAT ID, and a contradiction that passes.
"""

import pytest
from tests.acceptance.test_m0_d01b import check, checks_by_key
from tests.acceptance.test_verdict_unsafe import exempt, ftx
from tests.support.d01b_cases import (
    AAK,
    AMB,
    BUYER_VA,
    BY,
    CONF,
    DIFF,
    FREE,
    MISS,
    NAME,
    NE,
    NOTE,
    NP,
    OK,
    ONE,
    SELLER_VA,
    SELLER_XA,
    STREET,
    Case,
    absent,
    after,
    at,
    edit,
    params,
    run,
)

REF, TEXT = "C506/1154#1", "C108/4440#1"
VAT, TAX, REG = "BG-4/BT-31", "BG-4/BT-32", "BG-4/BT-30"
DP = "NAD+DP+2099999000038::9++Beispielhaus Lager Süd+Am Nirgendwo 99+Lagerstädt++00712+DE'\n"
FOREIGN = "RFF+VA:ATU00001234'\n"


def own(*numbers: str) -> bytes:
    """The seller's RFF+VA (segment 13) replaced by these."""
    return edit((SELLER_VA, "".join(f"RFF+{n}'\n" for n in numbers)))


def seller(id, data, expect, result, **kw):
    return Case(id, data, expect, {"seller_tax_id": result}, result, **kw)


# --- BT-31, BT-32 (LEGAL.md, seller_tax_id: one of the two is enough)
@params([
    seller("VAT ID", edit(), {VAT: at("DE000012342", ONE, (13, REF)), TAX: absent()}, OK),
    *(seller(f"tax number {code}", own(f"{code}:12/345/67890"),
             {VAT: absent(), TAX: at("12/345/67890", ONE, (13, REF))}, OK) for code in ("AHP", "FC")),
    seller("both", own("VA:DE000012342", "AHP:12/345/67890"),
           {VAT: at("DE000012342", ONE, (13, REF)), TAX: at("12/345/67890", ONE, (14, REF))}, OK),
    seller("two VAT IDs", own("VA:DE000012342", "VA:DE000012343"),
           {VAT: at(None, CONF, (13, REF, "DE000012342"), (14, REF, "DE000012343"))}, NE),
    seller("same VAT ID twice", own("VA:DE000012342", "VA:DE000012342"),
           {VAT: at("DE000012342", ONE, (13, REF), (14, REF))}, OK),
    seller("two tax numbers", own("AHP:12/345/67890", "FC:12/345/67891"),
           {TAX: at(None, CONF, (13, REF, "12/345/67890"), (14, REF, "12/345/67891"))}, NE),
    seller("line break", own("VA:DE0000\n12342"), {VAT: at(None, AMB, (13, REF, "DE0000\n12342"))}, NP),
    # LEGAL.md: the company register number (now segment 13) does not count
    seller("only the register", own(),
           {VAT: absent(MISS), REG: at("HRB 00000 Musterstädt", ONE, (13, REF))}, NE),
    # ruling 78: CAX (codes.xml:1439) is not read and is reported
    seller("only CAX", own("CAX:DE000012342"), {VAT: absent(MISS)}, NE, warned=(13,)),
    # LEGAL.md: a number the text calls the customer's does not count
    seller("the customer's in a text",
           edit((SELLER_VA, ""), after(NOTE, ftx("USt-IdNr. des Kunden: DE000056787"))),
           {VAT: absent(MISS)}, NE),
    seller("empty", own("VA"), {VAT: absent(MISS)}, NE),
    # ruling 53; the note is segment 7, the new one 8
    seller("VAT ID in a text", edit((SELLER_VA, ""), after(NOTE, ftx("USt-IdNr. DE000012342"))),
           {VAT: at(None, FREE, (8, TEXT, "USt-IdNr. DE000012342"))}, NP),
    seller("tax number in a text", edit((SELLER_VA, ""), after(NOTE, ftx("Steuernummer 12/345/67890"))),
           {TAX: at(None, FREE, (8, TEXT, "Steuernummer 12/345/67890"))}, NP),
    # backlog M1-04: a number of another party or in the header group stays unread and is reported
    seller("another party's beside it", edit(after(DP, FOREIGN)), {VAT: at("DE000012342", ONE, (13, REF))},
           OK,
           warned=(21,)),
    seller("only another party's", edit((SELLER_VA, ""), after(DP, FOREIGN)), {VAT: absent(MISS)}, NE,
           warned=(20,)),
    seller("only in the header", edit((SELLER_VA, ""), after(AAK, FOREIGN)), {VAT: absent(MISS)}, NE,
           warned=(11,)),
    seller("only the buyer's", own(), {VAT: absent(MISS), "BG-7/BT-48": at("DE000056787", ONE, (18, REF))},
           NE),
])
def test_seller_tax_numbers(case):
    run(case)


@pytest.mark.parametrize("code", ["ZZZ", ""])  # codes.xml:1612, and no qualifier at all
def test_a_number_of_unknown_kind_needs_a_person(code):
    """LEGAL.md: a number whose kind is not coded. It may be either term, so one of the two must show it."""
    result = check(own(f"{code}:12/345/67890"))
    found = [result.invoice.at(p) for p in (VAT, TAX)]
    assert all(f.target is None for f in found)
    assert any(f.status is AMB and (13,
                                    "12/345/67890") in {(s.segment, s.raw) for s in f.sources} for f in found)
    assert checks_by_key(result)["seller_tax_id"].result is NP and result.verdict is NP


# --- BT-30, BT-47. GN has its meaning only from the D.14B binding: different_form with a warning (ruling 60)
def register(path, line, number):
    """line: the last line before the number; number: its segment."""
    def case(id, new, expect, **kw):
        changes = [(SELLER_XA, new)] if line is None else [after(line, new)]
        return Case(f"{path} {id}", edit(*changes), {path: expect}, verdict=OK, **kw)

    return [
        case("none", "", absent()),
        case("XA", "RFF+XA:HRB 1 Musterort'\n", at("HRB 1 Musterort", ONE, (number, REF))),
        case("GN", "RFF+GN:HRB 1'\n", at("HRB 1", DIFF, (number, REF)), warned=(number,)),
        case("two", "RFF+XA:HRB 1'\nRFF+XA:HRB 2'\n",
             at(None, CONF, (number, REF, "HRB 1"), (number + 1, REF, "HRB 2"))),
        case("line break", "RFF+XA:HRB\n1'\n", at(None, AMB, (number, REF, "HRB\n1"))),
    ]


@params([
    *register(REG, None, 14), *register("BG-7/BT-47", BUYER_VA, 20),
    # ruling 79: XA wins in either order, a different GN is a warning
    Case("XA, GN", edit((SELLER_XA, "RFF+XA:HRB 1'\nRFF+GN:G 2'\n")), {REG: at("HRB 1", ONE, (14, REF))},
         verdict=OK, warned=(15,)),
    Case("GN, XA", edit((SELLER_XA, "RFF+GN:G 2'\nRFF+XA:HRB 1'\n")), {REG: at("HRB 1", ONE, (15, REF))},
         verdict=OK, warned=(14,)),
])
def test_register_numbers(case):
    run(case)


# --- BT-48: no VAT detail for a domestic taxed supply (LEGAL.md), so the verdict stays
B = "BG-7/BT-48"


@params([
    Case("given", edit(), {B: at("DE000056787", ONE, (19, REF))}, {"intra_eu_supply": (False, OK)}, OK),
    Case("none", edit((BUYER_VA, "")), {B: absent()}, {"intra_eu_supply": (False, OK)}, OK),
    Case("two", edit(after(BUYER_VA, FOREIGN)),
         {B: at(None, CONF, (19, REF, "DE000056787"), (20, REF, "ATU00001234"))}, verdict=OK),
    Case("line break", edit((BUYER_VA, "RFF+VA:DE\n1'\n")), {B: at(None, AMB, (19, REF, "DE\n1"))},
         verdict=OK),
])
def test_buyer_vat_id(case):
    run(case)


INTRA = ftx("Steuerfreie innergemeinschaftliche Lieferung")
ID_TEXT = "USt-IdNr. des Kunden: FR00000056787"
ID_NOTE = ftx(ID_TEXT)
FRENCH = BY.nad(country="FR")


@params([
    # § 14a(3) UStG, LEGAL.md intra_eu_supply: the note and both VAT IDs. One note more: the buyer's RFF is 20
    Case("with the ID", exempt(INTRA, buyer=FRENCH), {B: at("DE000056787", ONE, (20, REF)),
                                                    VAT: at("DE000012342", ONE, (14, REF))},
         {"intra_eu_supply": (True, OK)}, OK),
    # required here, so it is missing and not just "not applicable"; ruling 52: at least a person
    Case("without the ID", exempt(INTRA, buyer=FRENCH, buyer_id=False), {B: absent(MISS)}, verdict={NE, NP}),
    # ruling 53
    Case("ID in a text", exempt(INTRA, ID_NOTE, buyer=FRENCH, buyer_id=False),
         {B: at(None, FREE, (9, TEXT, ID_TEXT))}, verdict=NP),
])
def test_buyer_vat_id_in_an_intra_eu_supply(case):
    run(case)


# --- BG-11, BG-12: NAD+LC as in official samples 2 and 5 (ruling 68); it stands after the buyer, segment 20
def rep(*lines: str) -> bytes:
    return edit(after(BUYER_VA, *(f"{x}'\n" for x in lines)))


G, A = "BG-11/", "BG-11/BG-12/"
LC = "NAD+LC+++Fiskalvertretung Muster AG+Weg 1:Haus 2:Zimmer 3+Steuerstadt+:::Nordland+00999+AT"


@params([
    Case("complete", rep(LC, "RFF+VA:ATU00001234"), {
        G + "BT-62": at("Fiskalvertretung Muster AG", ONE, (20, NAME + "1")),
        G + "BT-63": at("ATU00001234", ONE, (21, REF)),
        A + "BT-64": at("Weg 1", ONE, (20, STREET + "1")),
        A + "BT-65": at("Haus 2", ONE, (20, STREET + "2")),
        A + "BT-164": at("Zimmer 3", ONE, (20, STREET + "3")),
        A + "BT-66": at("Steuerstadt", ONE, (20, "3164")),
        A + "BT-67": at("00999", ONE, (20, "3251")),
        A + "BT-68": at("Nordland", ONE, (20, "C819/3228#1")),  # rulings 4 and 67
        A + "BT-69": at("AT", ONE, (20, "3207")),
        VAT: at("DE000012342", ONE, (13, REF)), B: at("DE000056787", ONE, (19, REF))}, verdict=OK),
    Case("none", edit(), {p: absent() for p in (
        G + "BT-62", G + "BT-63", *(A + t for t in "BT-64 BT-65 BT-164 BT-66 BT-67 BT-68 BT-69".split()))},
        verdict=OK),
    # ruling 79: NAD+AE is another party in D.01B
    Case("AE", rep(LC.replace("+LC+", "+AE+"), "RFF+VA:ATU00001234"),
         {G + "BT-62": absent(), G + "BT-63": absent(), VAT: at("DE000012342", ONE, (13, REF))}, verdict=OK,
         warned=(20, 21)),
    Case("two VAT IDs", rep(LC, "RFF+VA:ATU00001234", "RFF+VA:ATU00001235"),
         {G + "BT-63": at(None, CONF, (21, REF, "ATU00001234"), (22, REF, "ATU00001235"))}, verdict=OK),
    Case("line breaks", rep("NAD+LC+++Muster\nAG+Weg\n1+Steuerstadt++00999+AT", "RFF+VA:ATU\n1"),
         {G + "BT-62": at(None, AMB, (20, NAME + "1", "Muster\nAG")),
          A + "BT-64": at(None, AMB, (20, STREET + "1", "Weg\n1")),
          G + "BT-63": at(None, AMB, (21, REF, "ATU\n1"))}, verdict=OK),
    # LEGAL.md, seller_tax_id: BT-31 or BT-32, not BT-63. Without the seller's RFF the group starts at 19
    Case("not the seller's", edit((SELLER_VA, ""), after(BUYER_VA, LC + "'\n", FOREIGN)),
         {VAT: absent(MISS), G + "BT-63": at("ATU00001234", ONE, (20, REF))}, {"seller_tax_id": NE}, NE),
])
def test_tax_representative(case):
    run(case)

