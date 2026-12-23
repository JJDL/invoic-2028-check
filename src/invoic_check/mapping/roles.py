"""What differs between the EDIFACT directories, as data: group numbers and code values.

To add a directory, add a row to GROUPS and, where its partners use other codes, to CODES.
"""
from __future__ import annotations

HEADER = {"reference": "SG1", "party": "SG2", "party_reference": "SG3", "contact": "SG5", "currency": "SG7",
          "terms": "SG8"}

GROUPS: dict[str, dict[str, str]] = {
    "D96A": HEADER | {
        "allowance": "SG15", "allowance_percent": "SG18", "allowance_amount": "SG19", "allowance_tax": "SG21",
        "line": "SG25", "line_terms": "SG27", "line_amount": "SG26", "line_price": "SG28",
        "line_reference": "SG29",
        "line_tax": "SG33", "line_allowance": "SG38", "line_allowance_percent": "SG40",
        "line_allowance_amount": "SG41", "totals": "SG48", "tax_summary": "SG50"},
    "D01B": HEADER | {
        "allowance": "SG16", "allowance_percent": "SG19", "allowance_amount": "SG20", "allowance_tax": "SG22",
        "line": "SG26", "line_terms": "SG28", "line_amount": "SG27", "line_price": "SG29",
        "line_reference": "SG30",
        "line_tax": "SG34", "line_allowance": "SG39", "line_allowance_percent": "SG41",
        "line_allowance_amount": "SG42", "totals": "SG50", "tax_summary": "SG52"},
    "D14B": HEADER | {
        "allowance": "SG16", "allowance_percent": "SG19", "allowance_amount": "SG20", "allowance_tax": "SG22",
        "document": "SG26",
        "line": "SG27", "line_terms": "SG29", "line_amount": "SG28", "line_price": "SG30",
        "line_reference": "SG31",
        "line_tax": "SG35", "line_allowance": "SG40", "line_allowance_percent": "SG42",
        "line_allowance_amount": "SG43", "totals": "SG52", "tax_summary": "SG54"},
}

# Code values per use. D.14B follows the official bindings; the older directories add to them (ruling 9).
_D14B: dict[str, tuple[str, ...]] = {
    "net_total": ("389",), "tax_total": ("176",), "gross_total": ("388",),
    "net_total_general": (), "gross_total_general": (),      # codes that do not say net or gross
    "allowance_amount": ("204",), "charge_amount": ("23",),
    "allowance_percent": ("1",), "charge_percent": ("2",),
    "trading_name": ("C080/3036#2",),                          # empty: the second part belongs to the name
    "electronic_address": ("IC",),                             # contact whose e-mail is BT-34 or BT-49
}
_BEFORE = _D14B | {
    "tax_total": ("176", "124"), "net_total_general": ("125",), "gross_total_general": ("77", "86"),
    "allowance_amount": ("204", "8"), "charge_amount": ("23", "8"),
    "allowance_percent": ("1", "3"), "charge_percent": ("2", "3"),
    "trading_name": (), "electronic_address": (),
}
CODES = {"D96A": _BEFORE, "D01B": _BEFORE, "D14B": _D14B}

# UNTDID 5305 codes that EN 16931 uses. Older directories do not list all of them (ruling 7).
TAX_CATEGORIES = frozenset({"S", "Z", "E", "AE", "K", "G", "O", "L", "M", "B"})
NO_TAX = frozenset({"E", "AE", "K", "G", "O"})
RATE_KINDS = {"AA": "lower rate", "H": "higher rate"}  # category S in EN 16931, which tells rates by percent

CREDIT_OR_CORRECTION = frozenset({"381", "384", "261", "262", "396"})
CLASSIFICATIONS = frozenset({"STI", "HS", "CC", "GN", "ZZZ"})  # 7143 codes that name a classification list

# Elements that hold free text, where a line break is kept (ruling 38): notes, descriptions, reasons, and
# the unstructured name and address.
FREE_TEXT = frozenset({"4440", "7008", "7160", "1230", "3124"})

# Names of parties, streets, places and files. A tab in one does no harm; in a code or number it does.
NAMES = frozenset({"3036", "3042", "3164", "3228", "3192", "3412", "1508"})

# ISO 3166-1 as the official rules list it (BR-CL-14), with XI for Northern Ireland and 1A for Kosovo
COUNTRIES = frozenset("""
1A AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV
BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET
FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM
IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD
ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE
PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST
SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS
XI YE YT ZA ZM ZW
""".split())

# Codes that say nothing beyond the normal case; not worth a warning when the rest of the segment is used.
QUIET: dict[str, frozenset[str]] = {
    "3055": frozenset({"5", "6", "9", "86", "91", "92"}),  # ISO, UN/ECE, GS1, message sender, seller, buyer
    "1225": frozenset({"9"}),        # original
    "4453": frozenset({"1", "3"}),   # how the text is to be used
    "6343": frozenset({"4"}),        # invoicing currency
    "4471": frozenset({"2"}),        # off invoice
    "4279": frozenset({"1", "3"}),   # basic terms, fixed date
}
