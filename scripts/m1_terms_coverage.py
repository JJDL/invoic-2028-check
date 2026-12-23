# ruff: noqa: E501  (long evidence texts and tables)
"""Planning aid for M1, not product code: writes docs/TERMS_COVERAGE.csv.

For every EN 16931 term it states the D.14B carrier with its proof, checks the same carrier against the D.01B and
D.96A directory files (group, segment, element, code, each with file and line), runs the mapping engine and the
independent UBL reader over the official samples, and scans the tests.
Everything that is not looked up in a file is written by hand in the tables below and marked as a judgement.

Run:  .venv/bin/python -I scripts/m1_terms_coverage.py      (vendor files are data: -I)
With --titles the code titles of the directory are added and the file goes to out/ (ignored by git): the
directory files are LGPL, so the committed table gives file and line and describes a code in its own words.
"""
from __future__ import annotations

import collections
import csv
import os
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE / "src"), str(HERE)]

import yaml  # noqa: E402
from lxml import etree  # noqa: E402

VENDOR = Path(os.environ.setdefault("INVOIC_VENDOR", "/home/user/invoic-2028-check/vendor"))
MAPPING = VENDOR / "edifact-mapping/src/Mapping"
SCH = "en16931/edifact/schematron"
MODEL, SYNTAX = f"{SCH}/EDIFACT/EN16931-EDIFACT-model.sch", f"{SCH}/EDIFACT/EN16931-EDIFACT-syntax.sch"
SYNTAX_TEXT, CODES_SCH = f"{SCH}/abstract/EN16931-EDIFACT-syntax.sch", f"{SCH}/codelist/EN16931-EDIFACT-codes.sch"
EXAMPLES, TWINS = "en16931/edifact/examples", "en16931/ubl/examples"
PARSER = etree.XMLParser(resolve_entities=False, no_network=True)
DIRS = ("D14B", "D01B", "D96A")
TITLES = "--titles" in sys.argv  # print the directory's own code titles; never for the committed file

class Dir:
    """One directory of vendor/edifact-mapping: INVOIC structure, segment layouts and code lists."""

    def __init__(self, name: str):
        self.name = name
        d = MAPPING / name
        self.msg = etree.parse(str(d / "messages/invoic.xml"), PARSER).getroot()
        self.segdef = {e.get("id"): e for e in etree.parse(str(d / "segments.xml"), PARSER).getroot().iter("segment")}
        codes = etree.parse(str(d / "codes.xml"), PARSER).getroot()
        self.codel = {e.get("id"): e for e in codes.iter("data_element")}
        self.groups = []  # (chain of trigger segments, group id, node, stands after UNS)
        after = False

        def walk(node, chain):
            nonlocal after
            for child in node:
                if child.tag == "segment" and child.get("id") == "UNS" and node is self.msg:
                    after = True
                if child.tag == "group":
                    here = chain + (child[0].get("id"),)
                    self.groups.append((here, child.get("id"), child, after))
                    walk(child, here)

        walk(self.msg, ())

    def group(self, chain: str, after: bool = False):
        """The group whose triggers are e.g. 'NAD/RFF' ('PYT|PAT': either); '' is the message level."""
        if chain == "":
            return "", self.msg
        want = [set(part.split("|")) for part in chain.split("/")]
        top_after = {id(g[2]): g[3] for g in self.groups if len(g[0]) == 1}
        for found, gid, node, _ in self.groups:
            if len(found) != len(want) or not all(x in w for x, w in zip(found, want, strict=True)):
                continue
            top = node
            while top.getparent() is not self.msg:
                top = top.getparent()
            if top_after[id(top)] == after:
                return gid, node
        return None

    @staticmethod
    def seg_in(node, tag: str):
        return next((c for c in node if c.tag == "segment" and c.get("id") == tag), None)

    def element(self, tag: str, path: str):
        """The definition of 'C506/1154' or '3035' or 'C080/3036#2' in a segment, or None."""
        nodes = [self.segdef[tag]] if tag in self.segdef else []
        parts, occurrence = path.split("/"), 1
        if "#" in parts[-1]:
            parts[-1], number = parts[-1].split("#")
            occurrence = int(number)
        for part in parts:
            nodes = [c for n in nodes for c in n if c.get("id") == part]
        return nodes[occurrence - 1] if len(nodes) >= occurrence else None

    def code(self, element: str, value: str):
        found = self.codel.get(element)
        return None if found is None else next((c for c in found if c.get("id") == value), None)


# ---- D.14B carriers: term -> (group as chain of trigger segments, after UNS, segment, [(element, code)], value).
# "@SEG" after an element: the code stands in that other segment of the same group.
VAT = [("5283", "7"), ("C241/5153", "VAT")]


def party(who: str, *terms: tuple[str, str]) -> dict:
    return {term: ("NAD", False, "NAD", [("3035", who)], element) for term, element in terms}


def address(who: str, *terms: str) -> dict:
    elements = ("C059/3042#1", "C059/3042#2", "C059/3042#3", "3164", "3251", "C819/3228|C819/3229|3229", "3207")
    return party(who, *zip(terms, elements, strict=True))


def ref(code: str, chain: str = "RFF") -> tuple:
    return chain, False, "RFF", [("C506/1153", code)], "C506/1154"


def dtm(code: str, chain: str = "") -> tuple:
    return chain, False, "DTM", [("C507/2005", code)], "C507/2380"


def ftx(code: str | None, element: str = "C108/4440#1", chain: str = "") -> tuple:
    return chain, False, "FTX", [("4451", code)] if code else [], element


def moa(code: str, chain: str, after: bool = False) -> tuple:
    return chain, after, "MOA", [("C516/5025", code)], "C516/5004"


def com(code: str, contact: str | None = None, chain: str = "NAD/CTA") -> tuple:
    codes = ([("3139@CTA", contact)] if contact else []) + [("C076/3155", code)]
    return chain, False, "COM", codes, "C076/3148"


def fii(code: str, element: str) -> tuple:
    return "NAD", False, "FII", [("3035", code)], element


def pcd(code: str, chain: str) -> tuple:
    return chain, False, "PCD", [("C501/5245", code)], "C501/5482"


def alc(code: str, element: str, chain: str = "ALC") -> tuple:
    return chain, False, "ALC", [("5463", code)], element


def tax(chain: str, element: str, after: bool = False) -> tuple:
    return chain, after, "TAX", VAT, element


def pri(element: str, code: str | None = None) -> tuple:
    return "LIN/PRI", False, "PRI", [("C509/5125", code)] if code else [], element


def pia(kind: str, *codes: str) -> tuple:
    return "LIN", False, "PIA", [("4347", kind)] + [("C212/7143", c) for c in codes], "C212/7140"


C = {
    "BT-1": ("", False, "BGM", [], "C106/1004|1004"), "BT-2": dtm("137"), "BT-3": ("", False, "BGM", [], "C002/1001"),
    "BT-5": ("CUX", False, "CUX", [("C504/6347", "2")], "C504/6345"),
    "BT-6": ("CUX", False, "CUX", [("C504/6347", "6")], "C504/6345"),
    "BT-7": dtm("131"),
    "BT-8": ("", False, "DTM", [("C507/2005", "3"), ("C507/2005", "35"), ("C507/2005", "432")], "C507/2005"),
    "BT-9": dtm("13", "PYT|PAT"), "BT-10": ref("CR", "NAD/RFF"), "BT-11": ref("AEP"), "BT-12": ref("CT"),
    "BT-13": ref("ON"), "BT-14": ref("VN"), "BT-15": ref("ALO"), "BT-16": ref("AAK"), "BT-17": ref("GC"),
    "BT-18": ("RFF", False, "GIR", [("7297", "14"), ("C506/1153@RFF", "ATS")], "C206/7402"),
    "BT-19": ref("AOU", "NAD/RFF"), "BT-20": ftx("AAB"), "BT-21": ("", False, "FTX", [], "4451"),
    "BT-22": ftx(None), "BT-23": ftx("DOC", "C107/4441"), "BT-24": ftx("DOC"), "BT-25": ref("OI"),
    "BT-26": dtm("384", "RFF"), "BT-30": ref("GN", "NAD/RFF"), "BT-31": ref("VA", "NAD/RFF"),
    "BT-32": ("NAD/RFF", False, "RFF", [("C506/1153", "AHP"), ("C506/1153", "FC")], "C506/1154"),
    "BT-33": ftx("REG"), "BT-34": com("EM", "IC"), "BT-41": ("NAD/CTA", False, "CTA", [], "C056/3412"),
    "BT-42": com("TE"), "BT-43": com("EM"), "BT-47": ref("GN", "NAD/RFF"), "BT-48": ref("VA", "NAD/RFF"),
    "BT-49": com("EM", "IC"), "BT-56": ("NAD/CTA", False, "CTA", [], "C056/3412"), "BT-57": com("TE"),
    "BT-58": com("EM"), "BT-61": ref("GN", "NAD/RFF"), "BT-63": ref("VA", "NAD/RFF"), "BT-72": dtm("35"),
    "BT-73": dtm("167"), "BT-74": dtm("168"), "BT-81": ("PYT|PAT", False, "PAI", [], "C534/4461"),
    "BT-82": ftx("AAT"), "BT-83": ref("PQ"), "BT-84": fii("RB", "C078/3194"), "BT-85": fii("RB", "C078/3192"),
    "BT-86": fii("RB", "C088/3433"), "BT-87": fii("PB", "C078/3194"), "BT-88": fii("PB", "C078/3192"),
    "BT-89": ref("AVS", "NAD/RFF"), "BT-90": ref("AII", "NAD/RFF"), "BT-91": fii("BI", "C078/3194"),
    "BT-92": moa("204", "ALC/MOA"), "BT-93": moa("25", "ALC/MOA"), "BT-94": pcd("1", "ALC/PCD"),
    "BT-95": tax("ALC/TAX", "5305"), "BT-96": tax("ALC/TAX", "C243/5278"), "BT-97": alc("A", "C552/1230"),
    "BT-98": alc("A", "C552/5189"), "BT-99": moa("23", "ALC/MOA"), "BT-100": moa("25", "ALC/MOA"),
    "BT-101": pcd("2", "ALC/PCD"), "BT-102": tax("ALC/TAX", "5305"), "BT-103": tax("ALC/TAX", "C243/5278"),
    "BT-104": alc("C", "C552/1230"), "BT-105": alc("C", "C214/7161"), "BT-106": moa("79", "MOA", True),
    "BT-107": moa("260", "MOA", True), "BT-108": moa("259", "MOA", True), "BT-109": moa("389", "MOA", True),
    "BT-110": moa("176", "MOA", True), "BT-111": moa("2", "MOA", True), "BT-112": moa("388", "MOA", True),
    "BT-113": moa("113", "MOA", True), "BT-114": moa("366", "MOA", True), "BT-115": moa("9", "MOA", True),
    "BT-116": moa("125", "TAX", True), "BT-117": moa("124", "TAX", True), "BT-118": tax("TAX", "5305", True),
    "BT-119": tax("TAX", "C243/5278", True), "BT-120": ftx("AGM"), "BT-121": ftx("AGM", "C107/4441"),
    "BT-122": ref("ATS", "EFI"), "BT-123": ("EFI", False, "EFI", [], "C077/7008"),
    "BT-124": com("AO", chain="EFI"), "BT-125": ("EFI", False, "EFI", [], "C077/1508"),
    "BT-126": ("LIN", False, "LIN", [], "1082"), "BT-127": ftx("ACB", chain="LIN"), "BT-128": ref("AVE", "LIN/RFF"),
    "BT-129": ("LIN", False, "QTY", [("C186/6063", "47")], "C186/6060"),
    "BT-130": ("LIN", False, "QTY", [("C186/6063", "47")], "C186/6411"), "BT-131": moa("203", "LIN/MOA"),
    "BT-132": ("LIN/RFF", False, "RFF", [("C506/1153", "ON")], "C506/1156"), "BT-133": ref("AWQ", "LIN/RFF"),
    "BT-134": dtm("167", "LIN"), "BT-135": dtm("168", "LIN"), "BT-136": moa("204", "LIN/ALC/MOA"),
    "BT-137": moa("25", "LIN/ALC/MOA"), "BT-138": pcd("1", "LIN/ALC/PCD"),
    "BT-139": alc("A", "C552/1230", "LIN/ALC"), "BT-140": alc("A", "C552/5189", "LIN/ALC"),
    "BT-141": moa("23", "LIN/ALC/MOA"), "BT-142": moa("25", "LIN/ALC/MOA"), "BT-143": pcd("2", "LIN/ALC/PCD"),
    "BT-144": alc("C", "C552/1230", "LIN/ALC"), "BT-145": alc("C", "C214/7161", "LIN/ALC"),
    "BT-146": pri("C509/5118", "AAA"), "BT-147": moa("509", "LIN/ALC/MOA"), "BT-148": pri("C509/5118", "AAB"),
    "BT-149": pri("C509/5284"), "BT-150": pri("C509/6411"), "BT-151": tax("LIN/TAX", "5305"),
    "BT-152": tax("LIN/TAX", "C243/5278"), "BT-153": ("LIN", False, "IMD", [("7077", "F")], "C273/7008#1"),
    "BT-154": ("LIN", False, "IMD", [("7077", "A")], "C273/7008#1"), "BT-155": pia("5", "SA"),
    "BT-156": pia("5", "IN"), "BT-157": ("LIN", False, "LIN", [("C212/7143", "SRV")], "C212/7140"),
    "BT-158": pia("1", "STI", "ZZZ"), "BT-159": ("LIN", False, "ALI", [], "3239"),
    "BT-160": ftx("ACF", "C108/4440#1", "LIN"), "BT-161": ftx("ACF", "C108/4440#2", "LIN"),
}
C |= party("SE", ("BT-27", "C080/3036#1"), ("BT-28", "C080/3036#2"), ("BT-29", "C082/3039"))
C |= address("SE", "BT-35", "BT-36", "BT-162", "BT-37", "BT-38", "BT-39", "BT-40")
C |= party("BY", ("BT-44", "C080/3036#1"), ("BT-45", "C080/3036#2"), ("BT-46", "C082/3039"))
C |= address("BY", "BT-50", "BT-51", "BT-163", "BT-52", "BT-53", "BT-54", "BT-55")
C |= party("PE", ("BT-59", "C080/3036#1"), ("BT-60", "C082/3039")) | party("LC", ("BT-62", "C080/3036#1"))
C |= address("LC", "BT-64", "BT-65", "BT-164", "BT-66", "BT-67", "BT-68", "BT-69")
C |= party("DP", ("BT-70", "C080/3036#1"), ("BT-71", "C082/3039"))
C |= address("DP", "BT-75", "BT-76", "BT-165", "BT-77", "BT-78", "BT-79", "BT-80")
UNDER = {  # the party under which a carrier in SG2, SG3 or SG5 stands
    "BT-10": "BY", "BT-19": "BY", "BT-30": "SE", "BT-31": "SE", "BT-32": "SE", "BT-34": "SE", "BT-41": "SE",
    "BT-42": "SE", "BT-43": "SE", "BT-47": "BY", "BT-48": "BY", "BT-49": "BY", "BT-56": "BY", "BT-57": "BY",
    "BT-58": "BY", "BT-61": "PE", "BT-63": "LC", "BT-84": "SE or PE", "BT-85": "SE or PE", "BT-86": "SE or PE",
    "BT-87": "BY", "BT-88": "BY", "BT-89": "BY", "BT-90": "BY", "BT-91": "BY",
}


# ---- Proof for D.14B, by hand. m: parameter of the official model binding, s: official syntax rule (test and text),
# c: line of the official code list rules, x: other evidence in full. A sample whose value equals its UBL twin is
# added by the program. Terms with none of these are judgements or open.
P14 = {
    "BT-1": "m:BR-02", "BT-2": "m:BR-03 s:015", "BT-3": "m:BR-04", "BT-5": "m:BR-05",
    "BT-6": "m:Accounting_currency s:100", "BT-7": "s:014", "BT-8": "s:011 s:293 s:294 c:30",
    "BT-9": "m:BR-CO-25 s:106", "BT-10": "s:096", "BT-11": "s:054", "BT-12": "s:048", "BT-13": "s:049",
    "BT-14": "s:050", "BT-15": "s:051", "BT-16": "s:052", "BT-17": "s:045", "BT-18": "s:053 s:057 s:295",
    "BT-19": "s:096", "BT-20": "m:BR-CO-25", "BT-21": "c:42", "BT-23": "c:48", "BT-24": "m:BR-01",
    "BT-25": "m:Preceding_Invoice m:BR-55", "BT-26": "s:055 s:056", "BT-27": "m:BR-06", "BT-28": "s:069",
    "BT-29": "m:BR-CO-26", "BT-30": "m:BR-CO-26", "BT-31": "m:BR-CO-26 m:BR-S-02", "BT-32": "m:BR-S-02 s:096",
    "BT-34": "s:098", "BT-40": "m:BR-09", "BT-44": "m:BR-07", "BT-45": "s:069", "BT-47": "s:096",
    "BT-48": "m:BR-AE-02", "BT-55": "m:BR-11", "BT-59": "m:Payee m:BR-17", "BT-60": "m:BR-17", "BT-61": "s:096",
    "BT-62": "m:BR-18 s:064", "BT-63": "m:BR-S-02 s:096", "BT-64": "m:BR-19", "BT-65": "m:BR-19", "BT-66": "m:BR-19",
    "BT-67": "m:BR-19", "BT-68": "m:BR-19", "BT-69": "m:BR-20", "BT-72": "s:013 m:BR-IC-11",
    "BT-73": "m:Invoice_Period s:016", "BT-74": "m:Invoice_Period s:017", "BT-80": "m:BR-IC-12", "BT-81": "m:BR-49",
    "BT-83": "s:041", "BT-84": "m:CreditTransfer_information m:BR-50", "BT-85": "s:090", "BT-87": "s:083 s:090",
    "BT-88": "s:090", "BT-89": "s:096", "BT-90": "s:096", "BT-91": "s:083", "BT-92": "m:BR-31", "BT-93": "m:BR-35",
    "BT-94": "s:121", "BT-95": "m:BR-32", "BT-97": "m:BR-33", "BT-98": "m:BR-33", "BT-99": "m:BR-36",
    "BT-100": "m:BR-40", "BT-101": "s:121", "BT-102": "m:BR-37", "BT-104": "m:BR-38", "BT-105": "m:BR-38",
    "BT-106": "m:BR-12", "BT-107": "m:BR-DEC-10", "BT-108": "m:BR-DEC-11", "BT-109": "m:BR-13",
    "BT-110": "m:BR-DEC-13", "BT-111": "m:BR-53", "BT-112": "m:BR-14", "BT-113": "m:BR-DEC-16",
    "BT-114": "m:BR-DEC-17 m:BR-CO-16", "BT-115": "m:BR-15", "BT-116": "m:BR-45", "BT-117": "m:BR-46",
    "BT-118": "m:BR-47", "BT-119": "m:BR-48", "BT-120": "m:BR-E-10", "BT-121": "m:BR-E-10",
    "BT-122": "m:Additional_supporting_documents m:BR-52", "BT-125": "c:117", "BT-126": "m:BR-21", "BT-127": "s:195",
    "BT-128": "s:218", "BT-129": "m:BR-22", "BT-130": "m:BR-23", "BT-131": "m:BR-24", "BT-132": "s:218 s:219",
    "BT-133": "s:218", "BT-134": "m:Invoice_Line_Period s:190", "BT-135": "m:Invoice_Line_Period s:190",
    "BT-136": "m:BR-41", "BT-137": "m:BR-DEC-25", "BT-138": "s:251", "BT-139": "m:BR-42", "BT-140": "m:BR-42",
    "BT-141": "m:BR-43", "BT-142": "m:BR-DEC-28", "BT-143": "s:251", "BT-144": "m:BR-44", "BT-145": "m:BR-44",
    "BT-146": "m:BR-26", "BT-147": "s:243", "BT-148": "m:BR-28", "BT-149": "s:210", "BT-150": "s:210",
    "BT-151": "m:BR-CO-04", "BT-153": "m:BR-25", "BT-154": "s:172", "BT-155": "s:164", "BT-156": "s:164",
    "BT-158": "s:164", "BT-159": "s:183", "BT-160": "m:Item_attributes m:BR-54", "BT-161": "m:Item_attributes m:BR-54",
}
X14 = {  # evidence that the program cannot find by itself, and remarks on the D.14B proof
    "BT-4": "no vendor file contains BT-4 (terms.yaml: no name, no source)",
    "BT-7": f"{EXAMPLES}/EDIFACT_EXAMPLE5.TXT:6 DTM+131:20130410 = en16931/cii/examples/CII_example5.xml:365-367 "
            "TaxPointDate; the UBL twins of samples 2 and 5 leave it out",
    "BT-8": f"no EDIFACT sample has DTM+3, 35 or 432 without a date; {TWINS}/ubl-tc434-example2.xml:27 has code 3 "
            "with nothing behind it in EDIFACT_EXAMPLE2.TXT",
    "BT-18": f"{EXAMPLES}/EDIFACT_EXAMPLE5.TXT:22-23 RFF+ATS, GIR+14+OBJ999 = {TWINS}/ubl-tc434-example5.xml:53",
    "BT-21": f"{EXAMPLES}/EDIFACT_EXAMPLE5.TXT:11 FTX+AAI = en16931/cii/examples/CII_example5.xml:29 SubjectCode; "
             "the UBL twins carry no subject code",
    "BT-23": "samples 2 and 5 hold P3 and P1 where the UBL twins hold a text ('Invoicing on purchase order'): the "
             "carrier is proven, the translation of the code is not; syntax rule SR-046 counts RFF+DOC instead",
    "BT-32": "the model binding names RFF+FC (BR-S-02), the syntax rule and sample 5 RFF+AHP",
    "BT-62": "the model binding puts BR-18 to BR-20 under NAD+AE (parameter Tax_Representative), syntax rule SR-064, "
             "BR-S-02 and samples 2 and 5 use NAD+LC",
    "BT-82": f"{EXAMPLES}/EDIFACT_EXAMPLE5.TXT:14 FTX+AAT = en16931/cii/examples/CII_example5.xml:349 Information; "
             "no rule names FTX+AAT and the UBL twin has no such text",
    "BT-85": "no sample has C078/3192",
    "BT-86": "BR-CO-02 of the model binding tests C088/3434, samples 2, 7 and 9 carry the BIC in C088/3433",
    "BT-87": f"{EXAMPLES}/EDIFACT_EXAMPLE0.TXT:1 NAD+BY ... FII+PB+1234 (no twin). The model binding contradicts "
             "this: parameter Card_information names FII+BI, and BR-51 tests RFF+AVS",
    "BT-88": "no sample has a card holder",
    "BT-90": f"{EXAMPLES}/EDIFACT_EXAMPLE5.TXT:43 RFF+AII:DK5678 = en16931/cii/examples/CII_example5.xml:336 "
             "CreditorReferenceID; the UBL twin leaves it out",
    "BT-114": "no sample has MOA+366",
    "BT-121": "no sample has a code in FTX+AGM C107/4441",
    "BT-125": f"{EXAMPLES}/EDIFACT_EXAMPLE2.TXT:143 UNO package after UNT = EmbeddedDocumentBinaryObject of "
              f"{TWINS}/ubl-tc434-example2.xml; no rule says how the package is tied to the EFI group",
    "BT-162": "no rule and no sample for a third street part; SR-074 forbids only the fourth",
    "BT-163": "as BT-162", "BT-164": "as BT-162", "BT-165": "as BT-162",
}
PROOF14 = {"BT-4": "open", "BT-87": "judgement", "BT-162": "judgement", "BT-163": "judgement", "BT-164": "judgement",
           "BT-165": "judgement"}

# ---- Older directories, by hand. {element:code} is looked up in that directory and replaced by its title and line.
# A carrier that exists but whose use for this term is only a convention of the D.14B binding is a judgement.
CONVENTION = {
    "BT-6": "code 6 is named as information currency, the VAT accounting currency is the binding's reading",
    "BT-8": "a date qualifier without a date as a code is a convention of the D.14B binding",
    "BT-10": "the code names a customer reference; that it is the buyer reference is the binding's reading",
    "BT-17": "the code names a government contract; tender or lot is the binding's reading",
    "BT-18": "the code names an external object; invoiced object is the binding's reading",
    "BT-23": "FTX+DOC for the process type is a convention of the D.14B binding",
    "BT-24": "FTX+DOC for the specification is a convention of the D.14B binding; the tool adds BT-24 itself",
    "BT-28": "the directory gives the second name part no meaning (ruling 10)",
    "BT-45": "the directory gives the second name part no meaning (ruling 10)",
    "BT-30": "the code names a government reference; legal registration is the binding's reading",
    "BT-47": "the code names a government reference; legal registration is the binding's reading",
    "BT-61": "the code names a government reference; legal registration is the binding's reading",
    "BT-33": "regulatory information as the seller's legal information is the reading of sample 5",
    "BT-34": "CTA+IC with an e-mail as the electronic address is a convention of the D.14B binding",
    "BT-49": "CTA+IC with an e-mail as the electronic address is a convention of the D.14B binding",
    "BT-73": "charge period as invoicing period is the binding's reading; 263 and 194/206 say it directly",
    "BT-74": "charge period as invoicing period is the binding's reading; 263 and 194/206 say it directly",
    "BT-82": "mode of settlement information as payment means text is the reading of sample 5",
    "BT-87": "paying financial institution as card account is the binding's reading",
    "BT-88": "paying financial institution as card account is the binding's reading",
    "BT-90": "the code names a bank's transaction reference; creditor identifier is the binding's reading",
    "BT-91": "buyer's financial institution as debited account is the binding's reading",
    "BT-97": "C552/1230 is an identifier of the allowance; as reason text it is the binding's reading (ruling 27)",
    "BT-104": "C552/1230 is an identifier of the charge; as reason text it is the binding's reading (ruling 27)",
    "BT-139": "C552/1230 is an identifier of the allowance; as reason text it is the binding's reading (ruling 27)",
    "BT-144": "C552/1230 is an identifier of the charge; as reason text it is the binding's reading (ruling 27)",
    "BT-111": "'VAT, 2nd value' as the VAT total in the accounting currency is the binding's reading",
    "BT-121": "a code in C107/4441 of the exemption note is a convention of the D.14B binding",
    "BT-134": "charge period as line period is the binding's reading",
    "BT-135": "charge period as line period is the binding's reading",
    "BT-160": "name and value in the two text parts of FTX+ACF is a convention of the D.14B binding",
    "BT-161": "name and value in the two text parts of FTX+ACF is a convention of the D.14B binding",
    "BT-162": "third street part as address line 3 is an analogy, see D.14B",
    "BT-163": "third street part as address line 3 is an analogy, see D.14B",
    "BT-164": "third street part as address line 3 is an analogy, see D.14B",
    "BT-165": "third street part as address line 3 is an analogy, see D.14B",
}
REGION = {"D01B": ("the vendor file lists C819 with 3055 only, a fault of the source (ruling 4); the neighbours "
                   "D.14B (C819/3228) and D.96A (3229) show a region", "judgement"),
          "D96A": ("3229 stands alone in NAD and is an identifier, not the name that D.14B has in C819/3228",
                   "judgement")}
OTHER_ELEMENT = {"BT-1": {"D96A": ("1004 stands alone in BGM, there is no C106 yet (ruling 3)", "fact")}}
OTHER_ELEMENT |= {term: {"D96A": REGION["D96A"]} for term in ("BT-39", "BT-54", "BT-68", "BT-79")}
TAXREP = ("no code for a party declaring VAT; closest {3035:AE|agent of a declarant}, which the D.14B model "
          "binding also names (parameter Tax_Representative)", "judgement")
NO_EFI = "INVOIC has no EFI group here"
DIRECT_DEBIT = "{1153:AKJ|direct debit reference} or {1153:ANZ|direct debit reference}"
LISTS = "no code STI (CPV); classification lists that have a code: {7143:HS|harmonised system}, " \
        "{7143:CC|industry commodity code}, {7143:CG|commodity grouping}"
CLOSEST = {  # term -> directory -> (text, fact|judgement|open); only where the D.14B carrier is not there
    "BT-8": {"D96A": ("{2005:3} and {2005:35} exist, 432 does not", "judgement")},
    "BT-18": {"D96A": ("SG1 holds only RFF and DTM, and there is no code ATS; closest RFF {1153:MG|meter unit} for "
                       "metered supplies or {1153:ZZZ|mutually defined} by agreement", "judgement")},
    "BT-19": {"D96A": ("no code for a buyer accounting reference; {1153:ADT|group accounting} and "
                       "{1153:ALA|procurement budget} mean something else", "judgement")},
    "BT-26": {"D96A": ("closest DTM {2005:171|date of the reference} in the same group as RFF+OI (the engine reads "
                       "it)", "judgement")},
    "BT-39": REGION, "BT-54": REGION, "BT-68": REGION, "BT-79": REGION,
    "BT-62": {"D96A": TAXREP}, "BT-63": {"D96A": TAXREP}, "BT-64": {"D96A": TAXREP}, "BT-65": {"D96A": TAXREP},
    "BT-66": {"D96A": TAXREP}, "BT-67": {"D96A": TAXREP}, "BT-69": {"D96A": TAXREP}, "BT-164": {"D96A": TAXREP},
    "BT-89": {"D01B": (f"no code for a mandate; closest {DIRECT_DEBIT}", "judgement"),
              "D96A": ("no code for a mandate or a direct debit; {1153:DAN|debit account} is the account, not the "
                       "mandate", "judgement")},
    "BT-109": {"D96A": ("closest {5025:125|taxable amount} in the totals group, read as net total (ruling 9); else "
                        "79 less 260 plus 259", "judgement")},
    "BT-112": {"D96A": ("closest {5025:77|invoice amount}, {5025:86|message total} (both read, ruling 9) or "
                        "{5025:39|invoice total}; in D.14B code 77 means the amount of one line", "judgement")},
    "BT-114": {"D96A": ("no rounding code; {5025:165|adjustment amount} is the nearest name", "judgement")},
    "BT-120": {"D96A": ("no exemption code; closest FTX {4451:TXD|tax declaration}, or any free text", "judgement")},
    "BT-121": {"D96A": ("no exemption code; closest C107/4441 of FTX {4451:TXD|tax declaration}", "judgement")},
    "BT-122": {"D01B": (NO_EFI + "; closest SG1 RFF {1153:ATS|external object} (then it cannot be told from BT-18) "
                        "or {1153:AWR|original document reference}", "judgement"),
               "D96A": (NO_EFI + "; closest SG1 RFF with a document code such as {1153:AAL|drawing number}",
                        "judgement")},
    "BT-123": {"D01B": (NO_EFI + "; closest an FTX in the SG1 group of the reference", "judgement"),
               "D96A": (NO_EFI + ", and SG1 has no FTX: no carrier", "fact")},
    "BT-124": {"D01B": (NO_EFI + "; COM stands only under CTA and has no code for a URL: no carrier", "fact"),
               "D96A": (NO_EFI + "; COM stands only under CTA and has no code for a URL: no carrier", "fact")},
    "BT-125": {"D01B": (NO_EFI + "; the directory has no place for a binary object: no carrier", "fact"),
               "D96A": (NO_EFI + "; the directory has no place for a binary object: no carrier", "fact")},
    "BT-128": {"D01B": ("no code AVE; closest line RFF {1153:MG|meter unit} or {1153:ATS|external object}",
                        "judgement"),
               "D96A": ("no code AVE; closest line RFF {1153:MG|meter unit}", "judgement")},
    "BT-133": {"D96A": ("no code for an accounting entry; {1153:ADT|group accounting} is the nearest name",
                        "judgement")},
    "BT-147": {"D96A": ("no code for an allowance per unit; it can be computed as PRI AAB less PRI AAA when both "
                        "are given", "judgement")},
    "BT-157": {"D96A": ("no code SRV; closest {7143:EN|article number of the EAN system} (the engine reads it)",
                        "judgement")},
    "BT-158": {"D01B": (LISTS, "fact"), "D96A": (LISTS, "fact")},
}
TOTAL_CODES = "{5025:77|invoice amount}, {5025:86|message total} (read, ruling 9), {5025:39|invoice total} (not read)"
ALSO = {  # other carriers the directory offers for the same content: judgements, most of them not read yet
    "BT-3": "codes in the list: {1001:380|commercial invoice} {1001:381|credit note} {1001:384|corrected invoice} "
            "{1001:389|self-billed invoice} {1001:261|self-billed credit note} {1001:386|prepayment invoice} "
            "{1001:326|partial invoice}",
    "BT-5": "the currency group is optional in the message, so the currency may be missing altogether",
    "BT-9": "a due date as a period after a reference date in PAT C112 (2475, 2009, 2151, 2152) is not read; "
            "DTM {2005:140|payment due date} is read",
    "BT-20": "discount terms come structured as PAT with 4279 {4279:22|discount}, PCD {5245:12|discount}, "
             "DTM {2005:12|discount due date}, MOA {5025:52|discount amount}; EN 16931 has only the text BT-20 for "
             "them; not read",
    "BT-27": "seller as NAD {3035:SU|supplier} (read if there is no SE) or {3035:II|issuer of the invoice} (not "
             "read); name continued in C080/3036#2 to #5 (ruling 10); unstructured C058",
    "BT-31": "RFF+VA under NAD {3035:SU|supplier} is read only if there is no SE; under "
             "{3035:II|issuer of the invoice} not at all",
    "BT-44": "buyer as NAD {3035:IV|invoicee} (ruling 11)",
    "BT-59": "payee as NAD {3035:RE|party that receives the payment}; not read",
    "BT-70": "delivery party as NAD {3035:ST|ship to}, {3035:CN|consignee} or {3035:UC|ultimate consignee}; not read",
    "BT-72": "other dates that may stand for the supply: DTM {2005:1|service completed}, {2005:11|despatch} (read "
             "as ambiguous), {2005:17|delivery, estimated}, {2005:50|goods receipt}; DTM 35 in the line group; the "
             "date of a delivery note (SG1 RFF {1153:DQ|delivery note} or {1153:AAK|despatch advice} with DTM "
             "{2005:171|date of the reference}); none of these is read as BT-72",
    "BT-73": "DTM {2005:263|invoicing period} with format {2379:718|from-to}, DTM {2005:194|start} (read)",
    "BT-74": "DTM {2005:263|invoicing period} with format {2379:718|from-to}, DTM {2005:206|end} (read)",
    "BT-30": "RFF {1153:XA|company or place registration} (read)",
    "BT-81": "codes in the list: {4461:30|credit transfer} {4461:31|debit transfer} {4461:42|payment to bank "
             "account} {4461:48|bank card} {4461:49|direct debit} {4461:58} {4461:59}",
    "BT-92": "MOA {5025:8|allowance or charge amount} (read)", "BT-99": "MOA {5025:8|allowance or charge amount} (read)",
    "BT-94": "PCD {5245:3|allowance or charge} (read)", "BT-101": "PCD {5245:3|allowance or charge} (read)",
    "BT-95": "the TAX group under ALC is optional; without it the allowance has no VAT category",
    "BT-102": "the TAX group under ALC is optional; without it the charge has no VAT category",
    "BT-109": "MOA {5025:125|taxable amount} in the totals group, outside a TAX group (read, ruling 9)",
    "BT-110": "MOA {5025:124|tax amount} in the totals group (read)",
    "BT-112": f"MOA {TOTAL_CODES}",
    "BT-116": "one rate given only in the header TAX group (TAX, MOA) with MOA 125 and 124 in the totals, or rates "
              "given only in the line TAX groups: the breakdown then has to be derived; not read",
    "BT-117": "as BT-116", "BT-119": "as BT-116",
    "BT-118": "as BT-116. Categories in the list: {5305:S|standard} {5305:Z|zero rated} {5305:E|exempt} {5305:AE} "
              "{5305:K} {5305:G|export, not charged} {5305:O|outside scope} {5305:L} {5305:M} {5305:B|transferred} "
              "{5305:AA|lower rate} {5305:H|higher rate}",
    "BT-151": "categories in the list: see BT-118",
    "BT-120": "FTX {4451:TXD|tax declaration} or {4451:AHU|place of the exemption law}; not read as an exemption "
              "reason",
    "BT-131": "MOA {5025:66|goods item total} or {5025:38|invoice item amount}; not read",
    "BT-153": "IMD {7077:C|code}, {7077:B|code and text}, {7077:E|short description}, {7077:S|structured}: coded "
              "or short descriptions; the engine takes E, B, X or an uncoded text as a stand-in when there is no "
              "IMD+F",
}
# ---- What the engine reads in the older directories where it differs from "the D.14B carrier, if it exists".
NOT_READ = {  # by design
    "BT-28": "joined into BT-27 (ruling 10)", "BT-45": "joined into BT-44 (ruling 10)",
    "BT-34": "roles.py has no electronic-address contact for older directories",
    "BT-49": "roles.py has no electronic-address contact for older directories",
    "BT-122": "roles.py has no document group", "BT-123": "roles.py has no document group",
    "BT-124": "roles.py has no document group", "BT-125": "roles.py has no document group",
}
READ_INSTEAD = {  # the engine reads the closest carrier named above
    ("BT-26", "D96A"), ("BT-109", "D96A"), ("BT-112", "D96A"), ("BT-157", "D96A"), ("BT-158", "D01B"),
    ("BT-158", "D96A"), ("BT-39", "D01B"), ("BT-54", "D01B"), ("BT-68", "D01B"), ("BT-79", "D01B"),
    ("BT-39", "D96A"), ("BT-54", "D96A"), ("BT-79", "D96A"),
}
PARTLY = {"BT-8": "D96A", "BT-9": "D01B D96A", "BT-20": "D01B D96A", "BT-72": "D01B D96A", "BT-116": "D01B D96A",
          "BT-117": "D01B D96A", "BT-118": "D01B D96A", "BT-119": "D01B D96A", "BT-27": "D01B D96A",
          "BT-31": "D01B D96A", "BT-70": "D01B D96A", "BT-59": "D01B D96A"}
GROUP_CARRIER = {
    "BG-1": "header FTX other than AAB, AAT, AGM, DOC, REG", "BG-2": "header FTX 4451=DOC",
    "BG-3": "SG1 RFF C506/1153=OI with DTM 384", "BG-4": "SG2 NAD 3035=SE", "BG-5": "SG2 NAD 3035=SE, C059 to 3207",
    "BG-6": "SG5 CTA, COM under NAD+SE", "BG-7": "SG2 NAD 3035=BY", "BG-8": "SG2 NAD 3035=BY, C059 to 3207",
    "BG-9": "SG5 CTA, COM under NAD+BY", "BG-10": "SG2 NAD 3035=PE", "BG-11": "SG2 NAD 3035=LC",
    "BG-12": "SG2 NAD 3035=LC, C059 to 3207", "BG-13": "SG2 NAD 3035=DP and header DTM 35",
    "BG-14": "header DTM 167, 168", "BG-15": "SG2 NAD 3035=DP, C059 to 3207", "BG-16": "SG8 PAI, SG1 RFF+PQ, FTX+AAT",
    "BG-17": "SG2 FII 3035=RB under NAD+SE or PE", "BG-18": "SG2 FII 3035=PB under NAD+BY",
    "BG-19": "SG3 RFF AVS, AII and SG2 FII 3035=BI under NAD+BY", "BG-20": "SG16 ALC 5463=A",
    "BG-21": "SG16 ALC 5463=C", "BG-22": "SG52 MOA", "BG-23": "SG54 TAX 5283=7, C241/5153=VAT with MOA",
    "BG-24": "SG26 EFI", "BG-25": "SG27 LIN", "BG-26": "SG27 DTM 167, 168", "BG-27": "SG40 ALC 5463=A",
    "BG-28": "SG40 ALC 5463=C", "BG-29": "SG30 PRI", "BG-30": "SG35 TAX 5283=7, C241/5153=VAT",
    "BG-31": "SG27 LIN, PIA, IMD, ALI", "BG-32": "SG27 FTX 4451=ACF",
}
GROUP_PROOF = {
    "BG-3": "m:Preceding_Invoice", "BG-4": "m:Seller", "BG-10": "m:Payee", "BG-11": "m:Tax_Representative",
    "BG-14": "m:Invoice_Period", "BG-16": "m:Payment_instructions", "BG-17": "m:CreditTransfer_information",
    "BG-18": "m:Card_information", "BG-20": "m:Document_level_allowances", "BG-21": "m:Document_level_charges",
    "BG-22": "m:Document_totals", "BG-23": "m:VAT_breakdown", "BG-24": "m:Additional_supporting_documents",
    "BG-25": "m:Invoice_Line", "BG-26": "m:Invoice_Line_Period", "BG-27": "m:Invoice_line_allowances",
    "BG-28": "m:Invoice_line_charges", "BG-32": "m:Item_attributes",
}
READ_WITHOUT_SAMPLE = {"BT-8", "BT-85", "BT-88", "BT-114", "BT-121", "BT-162", "BT-163", "BT-164", "BT-165"}
FACT_BY_OTHER_TWIN = {"BT-7", "BT-18", "BT-21", "BT-82", "BT-90", "BT-125"}
SAMPLES_M0 = {"1", "2", "3", "4", "5", "6", "7", "9"}  # tests/acceptance/test_m0_twins.py
ORDER = {"fact": 0, "judgement": 1, "open": 2}


def title(code) -> str:
    return code.get("title") or code.get("desc") or ""


def number(term: str) -> int:
    return int(term.split("-")[1])


# ---------------------------------------------------------------- official binding: where each parameter stands
def binding_lines() -> dict[str, str]:
    out = {}
    for key, rel in (("m", MODEL), ("s", SYNTAX)):
        text = (VENDOR / rel).read_text("utf-8")
        for m in re.finditer(r'<param name="([^"]+)"', text):
            name = m.group(1).strip().replace("EDIFACT-SR-", "")
            out.setdefault(f"{key}:{name}", f"{rel}:{text.count(chr(10), 0, m.start()) + 1}")
    text = (VENDOR / SYNTAX_TEXT).read_text("utf-8")
    for m in re.finditer(r'id="EDIFACT-SR-(\d+)"', text):
        out[f"t:{m.group(1)}"] = f"{SYNTAX_TEXT}:{text.count(chr(10), 0, m.start()) + 1}"
    return out


def refs(spec: str, lines: dict[str, str]) -> list[str]:
    out = []
    for ref in spec.split():
        kind, name = ref.split(":", 1)
        if kind == "c":
            out.append(f"{CODES_SCH}:{name}")
        elif kind == "s":
            out.append(f"{lines[ref]} and {lines['t:' + name]} (EDIFACT-SR-{name})")
        else:
            out.append(f"{lines[ref]} ({name})")
    return out


# ---------------------------------------------------------------- the directories
def check(d: Dir, term: str) -> dict:
    chain, after, seg, quals, val = C[term]
    out = {"group": None, "seg": False, "val": None, "codes": [], "lines": collections.defaultdict(set)}
    g = d.group(chain, after)
    if g is None:
        return out
    out["group"] = g[0] or "header"
    if g[0]:
        out["lines"]["messages/invoic.xml"].add(g[1].sourceline)
    out["seg"] = d.seg_in(g[1], seg) is not None
    for v in val.split("|"):
        e = d.element(seg, v)
        if e is not None:
            out["val"] = v
            out["lines"]["segments.xml"].add(e.sourceline)
            break
    party = [("3035@NAD", p) for p in UNDER[term].split(" or ")] if term in UNDER else []
    for el, code in quals + party:
        s2 = seg
        if "@" in el:
            el, s2 = el.split("@")
        c = d.code(el.split("/")[-1], code)
        if c is not None:
            out["lines"]["codes.xml"].add(c.sourceline)
        out["codes"].append((s2, el, code, d.element(s2, el) is not None, title(c) if c is not None else None))
    return out


def problems(term: str, r: dict) -> list[str]:
    seg = C[term][2]
    if r["group"] is None:
        return [f"no group with the trigger {C[term][0]}"]
    out = [] if r["seg"] else [f"{seg} is not in {r['group']}"]
    if r["val"] is None:
        out.append(f"{seg} has no {C[term][4].split('|')[0]}")
    for s2, el, code, has_element, name in r["codes"]:
        if not has_element:
            out.append(f"{s2} has no {el}")
        if name is None:
            out.append(f"code {code} is not in list {el.split('/')[-1]}")
    return out


def carrier(term: str, r: dict) -> str:
    chain, _, seg, quals, val = C[term]
    under = f" under NAD+{UNDER[term]}" if term in UNDER else ""
    other = [f"{el.split('@')[1]} {el.split('@')[0]}={code}" for el, code in quals if "@" in el]
    grouped: dict[str, list[str]] = {}
    for el, code in quals:
        if "@" not in el:
            grouped.setdefault(el, []).append(code)
    codes = " " + ", ".join(f"{el}={' or '.join(found)}" for el, found in grouped.items()) if grouped else ""
    with_ = f" with {', '.join(other)}" if other else ""
    return f"{r['group'] or '?'}{under} {seg}{codes}{with_} -> {r['val'] or val.split('|')[0]}"


def cite(d: Dir, text: str, lines: dict) -> str:
    """{element:code|own words} -> 'element=code (own words)', with the line of the code noted. The directory's
    own titles are not copied into the output (LGPL source); --titles prints them for reading at the desk."""
    def one(m: re.Match) -> str:
        code = d.code(m.group(1), m.group(2))
        if code is None:
            return f"{m.group(1)}={m.group(2)} (not in the list)"
        lines["codes.xml"].add(code.sourceline)
        words = title(code) if TITLES else m.group(3)
        return f"{m.group(1)}={m.group(2)}" + (f" ({words})" if words else "")
    return re.sub(r"\{(\w+):(\w+)(?:\|([^}]*))?\}", one, text)


def where(d: Dir, lines: dict) -> str:
    parts = [f"{name}:{','.join(map(str, sorted(found)))}" for name, found in sorted(lines.items()) if found]
    return f" [edifact-mapping/src/Mapping/{d.name}: {'; '.join(parts)}]" if parts else ""


def older(d: Dir, term: str) -> tuple[str, str, bool]:
    """Cell text, proof, and whether the D.14B carrier is there."""
    r = check(d, term)
    lines, bad = r["lines"], problems(term, r)
    names = ", ".join(f"{code} '{name}'" for _, _, code, _, name in r["codes"] if name) if TITLES else ""
    moved = r["val"] is not None and r["val"] != C[term][4].split("|")[0]
    if not bad and moved:
        note, proof = OTHER_ELEMENT[term][d.name]
        text = f"same segment, other element: {carrier(term, r)}" + (f" ({names})" if names else "") + \
            f". {proof.capitalize()}: {note}"
    elif not bad:
        text = f"same carrier: {carrier(term, r)}" + (f" ({names})" if names else "")
        proof = "fact"
        if term in CONVENTION:
            text += f". Judgement: {CONVENTION[term]}"
            proof = "judgement"
    else:
        closest, proof = CLOSEST.get(term, {}).get(d.name, ("no closest carrier worked out", "open"))
        text = f"not as in D.14B ({'; '.join(bad)}). {proof.capitalize()}: {cite(d, closest, lines)}"
    if term in ALSO:
        text += f". Also (judgement): {cite(d, ALSO[term], lines)}"
    return text + where(d, lines), proof, not bad


# ---------------------------------------------------------------- official samples, engine and twins
def same(a: str | None, b: str) -> bool:
    if a == b:
        return True
    try:
        return a is not None and Decimal(a) == Decimal(b)
    except InvalidOperation:
        return False


def samples() -> dict[str, dict]:
    from tests.support.ubl_reader import read_ubl_lines

    from invoic_check.edifact.tree import parse
    from invoic_check.mapping.engine import map_message
    out: dict[str, dict] = collections.defaultdict(lambda: {"found": set(), "agree": {}, "twin": set()})
    for n in ("0", "0a", "1", "2", "3", "4", "5", "6", "7", "8", "9"):
        name = f"{EXAMPLES}/EDIFACT_EXAMPLE{n}.TXT"
        data = (VENDOR / name).read_bytes()
        twin = VENDOR / TWINS / f"ubl-tc434-example{n}.xml"
        terms, lines = read_ubl_lines(twin) if twin.exists() else ({}, {})
        for path in terms:
            out[re.sub(r"\[\d+\]", "", path).split("/")[-1]]["twin"].add(n)
        for f in map_message(parse(data)[0]).findings:
            if f.added_by_tool or not f.sources:
                continue
            out[f.term]["found"].add(n)
            if f.path in terms and same(f.target, terms[f.path][0]):
                line = data.count(b"\n", 0, f.sources[0].offset) + 1
                out[f.term]["agree"].setdefault(n, f"{name}:{line} = {TWINS}/{twin.name}:{lines.get(f.path)}")
    return out


# ---------------------------------------------------------------- tests
def tests() -> dict[str, dict[str, set[str]]]:
    out: dict[str, dict[str, set[str]]] = collections.defaultdict(lambda: collections.defaultdict(set))
    key = (HERE / "tests/acceptance/d01b_good.expected.yaml").read_text("utf-8")
    for term in set(re.findall(r"^\s*(?:[\w\[\]-]+/)*(B[TG]-\d+)(?:\[\d+\])?:", key, re.M)):
        out[term]["D01B"].add("d01b_good.expected.yaml")
    unit = (HERE / "tests/unit/test_mapping.py").read_text("utf-8")
    for body in re.split(r"\n(?=def test_|@pytest)", unit):
        name = re.search(r"def (test_\w+)", body)
        if not name:
            continue
        which = "D96A" if "96A" in body else "D14B" if "14B" in body or "SAMPLES" in body else "D01B"
        for term in set(re.findall(r"BT-\d+", body)):
            out[term][which].add("test_mapping.py")
    return out


# ---------------------------------------------------------------- rows
def main() -> None:
    data = yaml.safe_load((HERE / "src/invoic_check/data/terms.yaml").read_text("utf-8"))
    lines, found, tested = binding_lines(), samples(), tests()
    dirs = {n: Dir(n) for n in DIRS}
    rows, by_term = [], {}
    for entry in data["terms"]:
        term = entry["id"]
        shown = entry.get("described_as")
        row = {"term": term, "group": entry["group"] or "",
               "name": entry["name"] or f"(no confirmed name{'; an official example shows ' + shown if shown else ''})"}
        s = found[term]
        if term not in C:
            row |= {"d14b": "no carrier known", "d01b": "no carrier known", "d96a": "no carrier known",
                    "source": X14.get(term, ""), "proof": "open", "proof_d14b": "open", "proof_d01b": "open",
                    "proof_d96a": "open", "mapped": "no", "mapped_detail": "D14B: no; D01B: no; D96A: no",
                    "tested": "no", "sample": "none"}
            rows.append(row)
            by_term[term] = row
            continue
        r14 = check(dirs["D14B"], term)
        assert not problems(term, r14), (term, problems(term, r14))
        row["d14b"] = carrier(term, r14)
        source = refs(P14.get(term, ""), lines)
        agree = s["agree"]
        if agree:
            best = agree.get("5") or agree[sorted(agree)[0]]
            source.append(f"sample equals twin: {best}")
        if term in X14:
            source.append(X14[term])
        row["source"] = "; ".join(source)
        p14 = PROOF14.get(term) or ("fact" if term in P14 or agree or term in FACT_BY_OTHER_TWIN else "judgement")
        proofs, mapped = {"D14B": p14}, {}
        mapped["D14B"] = ("yes" if s["found"] else "yes (in the code, no sample has it)"
                          if term in READ_WITHOUT_SAMPLE else "no")
        for n in ("D01B", "D96A"):
            text, proof, there = older(dirs[n], term)
            row[n.lower()] = text
            proofs[n] = proof
            if term in NOT_READ:
                mapped[n] = f"no ({NOT_READ[term]})"
            elif term == "BT-8" and n == "D96A":
                mapped[n] = "partly (3 and 35 only)"
            elif there or (term, n) in READ_INSTEAD:
                mapped[n] = "partly (see 'Also')" if n in PARTLY.get(term, "") else "yes"
            else:
                mapped[n] = "no (no carrier)"
        row["proof"] = max(proofs.values(), key=ORDER.get)
        row |= {f"proof_{n.lower()}": p for n, p in proofs.items()}
        short = {n: m.split(" ")[0] for n, m in mapped.items()}
        row["mapped"] = ("yes" if set(short.values()) == {"yes"} else "no" if set(short.values()) == {"no"}
                         else "partly")
        row["mapped_detail"] = "; ".join(f"{n}: {m}" for n, m in mapped.items())
        t = {n: set(v) for n, v in tested[term].items()}
        twins = sorted((s["twin"] & s["found"] & SAMPLES_M0), key=lambda x: int(x))
        if twins:
            t.setdefault("D14B", set()).add(f"test_m0_twins.py samples {','.join(twins)}")
        row["tested"] = "; ".join(f"{n}: {', '.join(sorted(t[n]))}" for n in DIRS if n in t) or "no"
        order = lambda x: (int(x.rstrip("a")), x)  # noqa: E731
        row["sample"] = (f"EDIFACT samples {','.join(sorted(s['found'], key=order))}" if s["found"] else "none") + \
            (f"; equal to the UBL twin in {','.join(sorted(agree, key=order))}" if agree else "") + \
            (f"; only in the UBL twin of {','.join(sorted(s['twin'] - s['found'], key=order))}"
             if s["twin"] - s["found"] else "")
        rows.append(row)
        by_term[term] = row
    members = collections.defaultdict(list)
    for entry in data["terms"]:
        if entry["group"]:
            members[entry["group"]].append(by_term[entry["id"]])
    groups = []
    for entry in data["groups"]:
        bg, mine = entry["id"], members[entry["id"]]
        row = {"term": bg, "name": entry["name"] or "(no confirmed name)", "group": entry["group"] or "", "d14b": GROUP_CARRIER[bg]}
        ids = ", ".join(m["term"] for m in mine)
        for n in ("d01b", "d96a"):
            other = [m["term"] for m in mine if not m[n].startswith("same carrier")]
            row[n] = (f"{len(mine) - len(other)} of {len(mine)} terms have the D.14B carrier"
                      + (f"; not: {', '.join(other)}" if other else ""))
            row[f"proof_{n}"] = max((m[f"proof_{n}"] for m in mine), key=ORDER.get)
        row["proof_d14b"] = max((m["proof_d14b"] for m in mine), key=ORDER.get)
        row["proof"] = max((row[f"proof_{n}"] for n in ("d14b", "d01b", "d96a")), key=ORDER.get)
        row["source"] = "; ".join(refs(GROUP_PROOF.get(bg, ""), lines) + [f"by its terms {ids}"])
        kinds = {m["mapped"] for m in mine}
        row["mapped"] = kinds.pop() if len(kinds) == 1 else "partly"
        row["mapped_detail"] = "; ".join(f"{m['term']}: {m['mapped']}" for m in mine if m["mapped"] != "yes") or \
            "all terms yes"
        row["tested"] = f"{sum(m['tested'] != 'no' for m in mine)} of {len(mine)} terms"
        row["sample"] = f"{sum(m['sample'] != 'none' for m in mine)} of {len(mine)} terms"
        groups.append(row)
    fields = ["term", "name", "group", "d14b", "d01b", "d96a", "source", "proof", "mapped", "tested", "sample",
              "proof_d14b", "proof_d01b", "proof_d96a", "mapped_detail"]
    out = HERE / ("docs/TERMS_COVERAGE.csv" if not TITLES else "out/TERMS_COVERAGE.titles.csv")
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fields, lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: number(r["term"])) + sorted(groups, key=lambda r: number(r["term"])))
    for kind, some in (("terms", rows), ("groups", groups)):
        print(kind, len(some))
        for column in ("proof", "proof_d14b", "proof_d01b", "proof_d96a", "mapped"):
            print("  ", column, dict(collections.Counter(r[column] for r in some)))
        print("   tested", sum(r["tested"] != "no" for r in some) if kind == "terms" else "-",
              "in a sample", sum(r["sample"] != "none" for r in some) if kind == "terms" else "-")
        for n in DIRS:
            print("   mapped", n, dict(collections.Counter(
                re.search(rf"{n}: (\w+)", r["mapped_detail"]).group(1) for r in some)) if kind == "terms" else "-")


if __name__ == "__main__":
    main()
