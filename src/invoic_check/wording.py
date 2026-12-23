"""What a free text says about tax (ruling 49).

A text is clear about a topic only if it consists of known statements, references to the law and neutral
words. One other word, such as "kein", "nur", "Position" or "falls", makes it a loose hint: a person must
read it. So the lists of statements and neutral words may stay short; a gap costs a manual check, never a
wrong pass.
HINTS is wide on purpose. It finds texts that a person should read and never lets anything pass.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

REVERSE, INTRA_EU, EXPORT, EXEMPT = "reverse charge", "intra-Community supply", "export", "exemption"
MARGIN, TRIANGLE, LAST_BUYER, CASH = (
    "margin scheme",
    "triangular transaction",
    "last buyer owes",
    "cash accounting",
)
LIMIT = "limit"         # a text that restricts another one: "gilt nicht für ..."

def _regex(words: str) -> re.Pattern:
    """Compiled with a limit on the length of a word, so a long hostile text takes linear time."""
    return re.compile(words.replace(r"\w*", r"\w{0,30}").replace(r"\w+", r"\w{1,30}"))


_LAW = re.compile(
    r"§{1,3} ?(?P<nr>\d+) ?(?P<letter>[a-z]\b)?"
    r"(?P<rest>(?: ?\b(?:abs|absatz|nr|nummer|satz|buchst|buchstabe|bst|lit|ziff|ziffer|halbsatz) ?"
    r"(?:\d+(?: ?[a-z]{1,2}\b)?|[a-z]{1,2}\b))*)")
_DIRECTIVE = re.compile(
    r"\bart(?:ikel|icle)? ?\d+(?: abs(?:atz)? ?\d+)?(?: (?:der |of )?(?:the )?(?:council )?"
    r"(?:directive|richtlinie|mwstsystrl)(?: 2006 112 (?:eg|ec))?)?"
)
_FREE = (r"(?:umsatz|mehrwert)?steuerfrei(?:e|er|es|en)?|(?:umsatz|mehrwert)?steuerbefreit(?:e|er|es|en)?|"
         r"von der (?:umsatz|mehrwert)?steuer befreit|exempt from vat|vat exempt")
_VAT = r"(?:umsatz|mehrwert)steuer"
_STATEMENTS = {
    "small": (
        rf"keine {_VAT} (?:berechnet|ausgewiesen|erhoben)|{_VAT} (?:wird )?nicht "
        rf"(?:berechnet|ausgewiesen|erhoben)|kein ausweis (?:von|der) {_VAT}|kleinunternehmer(?:regelung)?"
    ),
    INTRA_EU: rf"\binnergem\w* (?:(?:{_FREE}) )?lieferung(?:en)?|intra community supply(?: of goods)?",
    "goods out": r"ausfuhrlieferung(?:en)?|export supply",
    REVERSE: (
        r"steuerschuldnerschaft des leistungsempfaengers|leistungsempfaenger ist (?:der )?steuerschuldner|"
        r"leistungsempfaenger schuldet die (?:umsatz|mehrwert)?steuer|reverse charge"
    ),
    TRIANGLE: r"\binnergem\w* dreiecksgeschaefts?",
    LAST_BUYER: r"steuerschuldnerschaft des letzten abnehmers",
    MARGIN: (
        r"differenzbesteuerung|(?:gebrauchtgegenstaende|kunstgegenstaende|sammlungsstuecke und"
        r" antiquitaeten) "
        r"sonderregelung|sonderregelung fuer reisebueros"
    ),
    CASH: r"versteuerung nach vereinnahmten entgelten",
    "free": _FREE,
}
_STATEMENT = {topic: _regex(rf"\b(?:{words})\b") for topic, words in _STATEMENTS.items()}
_PARAGRAPHS = {EXEMPT: {"4", "19"}, INTRA_EU: {"4", "6a"}, EXPORT: {"4", "6"}, REVERSE: {"13b"},
               TRIANGLE: {"25b"}, LAST_BUYER: {"25b"}, MARGIN: {"25", "25a"}, CASH: {"20"}}
_NEUTRAL = frozenset(
    "der die das des dem den ein eine einer es ist sind gilt wird erfolgt da als und diese dieser dieses"
    " hinweis lieferung lieferungen leistung leistungen umsatz umsaetze rechnung verfahren gemaess gem nach"
    " laut lt im sinne ustg i v m the this is a an of under applies procedure mechanism supply invoice vat"
    .split()
)

_TAX = r"(?:steuer|\bust|\bmwst|\bvat|\btax)"
HINTS = {
    topic: _regex(words)
    for topic, words in {
        REVERSE: (
            rf"steuerschuld|schulde\w* .{{0,30}}{_TAX}|{_TAX}.{{0,30}}(?:schuld|liab)|liab\w*"
            rf" .{{0,30}}{_TAX}|"
            rf"reverse ?charg|(?:§ ?|\b)13 ?b\b(?: |$)(?=.{{0,30}}ustg)|§ ?13 ?b\b|autoliqui|account\w* for|"
            rf"(?:umkehr|verlager|uebergang)\w* .{{0,20}}{_TAX}|{_TAX}.{{0,30}}(?:by|from) the "
            r"(?:customer|recipient|buyer)|"
            rf"{_TAX}.{{0,30}}(?:kaeufer|kunde|abnehmer|empfaenger) (?:\w+ )?(?:abzu|zu |trag|zahl|entrich)|"
            r"btw verlegd|tax shift|inversione contabile|inversion del sujeto"
        ),
        INTRA_EU: (
            r"inner ?gem|innereurop|\bi ?g l|intra ?(?:eu|ec|com|gem|union)|"
            r"\b(?:eu|eg|ec|eec|unions?|gemeinschaft\w*|community) ?(?:\w+ )?(?:\w*liefer|suppl|deliver|sale|"
            r"verkauf|versand|umsa|export|ausland)|(?:liefer|suppl|deliver|verkauf|sale|versand|verbring)\w* "
            r".{0,30}\b(?:eu|eg|ec|unionsgebiet|gemeinschaftsgebiet|\w*mitgliedst\w+|member state)\b|§ ?6"
            r" ?a\b|"
            r"\b4 (?:nr )?1 ?(?:buchst\w* |lit )?b\b|\bart\w* 138|erwerbs(?:be)?steuer"
        ),
        TRIANGLE: r"dreieck|triang|\b25 ?b\b|\bart\w* 141|letzte\w* abnehmer",
        EXPORT: r"ausfuhr|\bexport|drittland|third countr|\bart\w* 146",
        EXEMPT: (
            rf"{_TAX}\w* ?(?:frei|befrei|exempt|free)|\bbefrei|exempt|zero ?rat|\bnull"
            r" ?(?:steuer|satz|prozent)|"
            rf"\b(?:nicht|not|non|ohne|without|keine?r?|no) (?:\w+ ){{0,2}}\w*{_TAX}|§ ?(?:4|19)\b|"
            rf"\b0 ?%? {_TAX}|{_TAX}\w* 0\b(?! ?\d)|"
            r"\b(?:4|19|nr \d+ ?\w?) ustg|kleinuntern|small (?:business|entrepr)|outside the scope"
        ),
        MARGIN: (
            r"differenzbest|margin scheme|profit margin|§ ?25(?: ?a)?\b(?! ?b\b)|\b25 ?a ustg|"
            r"sonderregel\w* .{0,20}(?:reise|gebraucht|kunst|sammlung|antiquit)|second ?hand goods|"
            r"(?:reise|gebraucht|kunst|sammlung|antiquit)\w* .{0,20}sonderregel|travel agent"
        ),
        CASH: r"vereinnahmt|\bist ?versteuer|cash accounting",
        LIMIT: (
            r"\b(?:gilt|gelten|betrifft|betreffen|appl\w+) (?:\w+ ){0,3}(?:nicht|nur|not|only)\b|ausgenommen|"
            r"\b(?:nicht|nur|not|only) (?:\w+ )?(?:fuer|for|to)\b|trifft (?:\w+ )?nicht zu|not"
            r" apply|\bexcept|\bausser\b"
        ),
    }.items()
}
_DOUBT = _regex(
    r"\?|\ufffd|pflichtig|taxable|\b(?:nicht|nie|kein\w*|nein|ohne|nur|ausser|ausgenommen|sofern|soweit|falls|"
    r"wenn|ob|siehe|vgl|anlage|anhang|separat|gesondert|entfaellt|pos|position\w*|teilweise|no|not|non|none|without|"
    r"only|except|if|unless|whether|see|attach\w*|partly)\b")

SELF_BILLING = _regex(r"gutschrift|selbst ?(?:faktur|abrechn)|eigenfaktur|self ?(?:bill|invoic)|"
                          r"rechnung\w* durch (?:den )?(?:leistungsempfaenger|kunden)")
REDUCTION = _regex(
    r"skonto|rabatt|\bbon(?:us|i)\b|nachlass|minderung|rueckverguet|(?<!ohne )\babzug|abzueglich|discount|"
    r"rebate|allowance|%"
)
_MONTH = r"jan|feb|maerz|mar|apr|mai|may|jun|jul|aug|sep|okt|oct|nov|dez|dec"
_SUPPLY_NAME = _regex(
    r"(?:leistung|liefer|supply|deliver|service|performance)\w* ?(?:\w+"
    r" )?(?:datum|zeitraum|zeitpunkt|monat|\btag|"
    r"termin|date|period)|(?:date|period|time) of (?:supply|delivery|service|performance)|geliefert|erbracht|"
    r"ausgefuehrt|delivered|supplied|performed|(?:leistung|lieferung) (?:im|am|vom)\b"
)
_SUPPLY_VALUE = _regex(
    rf"\d{{1,2}} \d{{1,2}} \d{{2}}|\b20\d\d\b|\b20\d{{6}}\b|\b(?:{_MONTH})\w* ?\d|\d{{1,2}} (?:{_MONTH})|"
    r"rechnung\w*datum|datum der rechnung|invoice date|date of (?:the |this )?invoice|lieferschein|delivery"
    r" note"
)
_TAX_NUMBER = (
    r"(?:\b(?:ust|umsatzsteuer|mwst|vat|steuer|tax|st) ?(?:id|nr|nummer|no\b|number|reg)[^\d]{0,30}\d"
    r"[\w ]{4,20}|\bde ?\d{9}\b)"
)
_BUYERS = (r"\b(?:ihre?|kunden?|kaeufers?|abnehmers?|"
           r"\w{0,30}empfaengers?|your|customers?|buyers?)\b[^\d]{0,30}")


@dataclass(frozen=True)
class Reading:
    clear: frozenset[str]   # topics the text states without a doubt
    loose: frozenset[str]   # topics it only touches
    doubt: bool             # it holds a negation, a condition, a reference or something unreadable


def normal(text: str) -> str:
    """Lower case, no umlauts, "Par." as §, and blanks for all punctuation except the question mark."""
    text = unicodedata.normalize("NFKC", re.sub("[\u00ad\u200b-\u200d\ufeff]", "", text)).casefold()
    text = text.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    text = re.sub(r"\bpar(?:agra(?:ph|f))?\b[. ]*(?=\d)", "§ ", text)
    return " ".join(re.sub(r"[^\w§%?\ufffd]+|_", " ", text).split())


def read(text: str) -> Reading:
    text = normal(text)
    clear = _clear(text)
    loose = frozenset() if clear else frozenset(t for t, words in HINTS.items() if words.search(text))
    return Reading(clear, loose, not clear and bool(_DOUBT.search(text)))


def _clear(text: str) -> frozenset[str]:
    """The topics of a text made of nothing but statements, references to the law and neutral words."""
    laws = [(m["nr"] + (m["letter"] or ""), re.sub(r"buchst\w*|bst|lit| ", "", m["rest"]))
            for m in _LAW.finditer(text)]
    rest, said = _DIRECTIVE.sub(" ", _LAW.sub(" ", text)), set()
    in_vat_act = "ustg" in rest.split()
    for topic, words in _STATEMENT.items():
        rest, hits = words.subn(" ", rest)
        if hits:
            said.add(topic)
    paragraphs = {paragraph for paragraph, _ in laws}
    if set(rest.split()) - _NEUTRAL or (laws and not in_vat_act):
        return frozenset()
    free, out = "free" in said, "goods out" in said
    topics = said - {"free", "goods out", "small"}
    if free and ("6a" in paragraphs or ("4", "nr1b") in laws):
        topics.add(INTRA_EU)
    if free and (out or ("4", "nr1a") in laws):
        topics.add(EXPORT)
    if free and "4" in paragraphs and not topics or "small" in said and "19" in paragraphs:
        topics.add(EXEMPT)
    explained = (not free or topics & {EXEMPT, INTRA_EU, EXPORT}) and (not out or EXPORT in topics) \
        and ("small" not in said or "19" in paragraphs) \
        and paragraphs <= {p for topic in topics for p in _PARAGRAPHS[topic]}
    return frozenset(topics) if explained else frozenset()


def read_code(code: str) -> Reading:
    """A VATEX code of BT-121. Its last part says which reason it stands for."""
    if not code.upper().startswith("VATEX-"):
        return Reading(frozenset(), frozenset({EXEMPT}), True)
    special = {"AE": REVERSE, "IC": INTRA_EU, "G": EXPORT, "D": MARGIN, "F": MARGIN, "I": MARGIN, "J": MARGIN}
    kind = code.upper().split("-", 2)[-1]
    return Reading(frozenset({special.get(kind, EXEMPT) if code.upper().startswith("VATEX-EU-") else EXEMPT}),
                   frozenset(), False)


def names_supply_date(text: str) -> bool:
    text = normal(text)
    return bool(_SUPPLY_NAME.search(text) and _SUPPLY_VALUE.search(text))


def names_tax_number(text: str, buyer: bool = False) -> bool:
    """A tax number or VAT ID in a text. One called the customer's is never taken for the seller's."""
    text = normal(text)
    theirs = _BUYERS + _TAX_NUMBER
    return bool(re.search(theirs, text) if buyer else re.search(_TAX_NUMBER, re.sub(theirs, " ", text)))
