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
        r"leistungsempfaenger schuldet die (?:umsatz|mehrwert)?steuer|reverse charge|"
    r"steuerschuld(?:nerschaft)? geht (?:(?:gemaess|gem|nach) ustg )?auf den leistungsempfaenger ueber"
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
            rf"reverse ?charg|(?:§ ?|\b)13 ?b\b(?: |$)(?=.{{0,30}}ustg)|§ ?13 ?b\b|autoliqui|accounted for|"
            rf"account for .{{0,20}}{_TAX}|"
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
_TAKEN_BACK = (r"gegenstandslos|ungueltig|hinfaellig|entfaellt|entfallen|stornier|aufgehoben|widerruf|"
               r"irrtuemlich|"
               r"\b(?:ignor|streich|gestrichen|korrig|falsch|void|cancelled|obsolete|disregard)")
_DOUBT = _regex(
    r"\?|\ufffd|pflichtig|taxable|\b(?:nicht|nie|kein\w*|nein|ohne|nur|ausser|ausgenommen|sofern|soweit|"
    r"falls|"
    r"wenn|ob|siehe|vgl|anlage|anhang|separat|gesondert|entfaellt|pos|position\w*|teilweise|no|not|non|"
    r"none|without|"
    r"only|except|if|unless|whether|see|attach\w*|partly|noch|unklar|unbekannt|offen|evtl|eventuell|"
    r"vielleicht|ggf|moeglich\w*|vorbehalt\w*|beantragt|"
    r"abgelehnt|abgelaufen|versagt|verweigert|geprueft|pruef\w+|unzutreffend|unknown|maybe|perhaps|"
    r"possibl\w+|"
    r"pending|rejected|denied|refused|expired)\b|" + _TAKEN_BACK)

# ruling 81: what a coded reason may not be
_RATE = _regex(r"\b0*[1-9]\d?(?: \d+)? ?(?:%|prozent|percent|vom hundert)|\b(?:zzgl|zuzueglich|plus|inkl|"
               r"incl\w*|"
               r"enthalten\w*)\b")
# rulings 81 and 105: a coded reason in own words must name an exemption, the law or a subject of § 4 UStG
_EXEMPTION = _regex(
    r"steuerfrei|befrei|exempt|zero rat|tax free|nicht steuerbar|§ ?(?:4|19|25)\b.{0,60}ustg|"
    r"\bart\w* 1[3-5]\d|"
    r"kleinuntern|"
    r"ausfuhr|\bexport|drittland|innergem|intra ?(?:eu|community)|differenzbest|margin scheme|second ?hand|"
    r"vermiet|verpacht|\bmiete|\bpacht|wohnraum|grundstueck|grunderwerb|heilbehandl|heilberuf|arzt|aerzt|"
    r"hebamm|"
    r"physiother|krankenh|krankenpf|altenpf|pflegeleist|pflegedienst|medizinisch|medical|hospital|"
    r"versicher|insurance|"
    r"kredit|darlehen|\bzins|geldverkehr|zahlungsverkehr|wertpapier|finanzdienst|financial|\bloan|bauspar|"
    r"unterricht|"
    r"schulleist|schulgeld|bildung|education|training|museum|theater|orchester|konzert|jugendhilfe|wohlfahrt|"
    r"betreuung|blutkonserv|briefmark|lotterie|sportwett|gluecksspiel|seeschiff|luftfahrt|anlagegold|"
    r"ehrenamt|universaldienst|reiseleist|\brent(?:al)?\b|\blease")

# ruling 82: a note that may change the meaning of another one, unless it is on an everyday subject
_RESTRICTS = _regex(r"\b(?:nicht|nie|kein\w*|nein|nur|erst|lediglich|ausser|ausgenommen|sofern|soweit|"
                    r"falls|not|"
                    r"only|except|unless|no(?! ?\d)|pos(?:ition\w*)? ?\d+)\b")
_EVERYDAY = _regex(r"skonto|abzug|abzuege|rabatt|zahl|payment|ueberweis|konto|bank|reklam|umtausch|rueckga|"
                   r"ruecksend|retour|eigentum|haftung|gewaehr|garantie|liefertermin|lieferzeit|verpack|"
                   r"palett|"
                   r"porto|unterschrift|storno|widerspruch|telefon|e ?mail|feiertag|geoeffnet")
_ON_A_NOTE = _regex(r"hinweis|vermerk|\bobig|\bvorsteh|\bvorgenannt|\btext|\bsatz\b|zutreff|\bbefrei|§|"
                    r"\babove\b|\bnote\b")
_UNFINISHED = _regex(r"\b(?:ein\w{0,2}|kein\w{0,2}|d(?:er|ie|as|es|em|en)|von|vom|fuer|um|nach|gemaess|gem|"
                     r"und|oder|"
                     r"nicht|nur|mit|als|zu|zur|zum|bei|ohne|is|not|no|of|for|the|an?|under|by)$")

# rulings 85 and 102: open words for self-billing
_SELF_BILLING = _regex(
    r"im namen und (?:auf |fuer )?rechnung|on behalf of|"
    r"(?:ausgestellt|erstellt|erteilt|issued) (?:durch|vom?|by) (?:den |dem |the )?(?:leistungsempfaenger|"
    r"kunden?|"
    r"kaeufer|abnehmer|customer|buyer|recipient)|"
    r"selbst ?(?:faktur|abrechn)|eigen ?(?:faktur|rechnung|abrechn)|self ?(?:bill|invoic)|"
    r"gutschrift\w* ?verfahren|"
    r"abrechnung\w* ?gutschrift|(?:per|mittels|durch|im wege der|als) gutschrift|"
    r"gutschrift.{0,20}\b14 abs\w* 2\b|"
    r"(?:durch|vom?|by) (?:den |dem |the )?(?:leistungsempfaenger|empfaenger|kunden?|kaeufer|abnehmer|"
    r"customer|buyer|"
    r"recipient) (?:\w+ )?(?:ausgestellt|erstellt|erteilt|abgerechnet|issued)|"
    r"(?:rechnung\w*|abrechnung\w*|issued) (?:durch|by) (?:den |the )?(?:leistungsempfaenger|kunden|"
    r"customer|buyer)|"
    r"abrechn\w* (?:ueber|fuer|von) ihre?\b|rechnen (?:wir )?ihre?\b.{0,40}\bab\b")
_CREDIT = _regex(r"gutschrift|credit (?:note|memo|advice)")
# a sentence with "Gutschrift" is harmless only if it names a return or a future credit and has no other words
_REFUND = _regex(r"ruecksend|rueckgabe|ruecknahme|rueckliefer|retour|leergut|\w*pfand|mehrweg|\breturn|"
                 r"(?:gutschrift|note) (?:\w+ )?(?:folgt|follows)\b|gutschrift erfolgt (?:bei|nach|separat|"
                 r"gesondert)")
_REFUND_WORDS = _regex(
    r"(?:\w*(?:ruecksend|rueckgabe|ruecknahme|rueckliefer|retour|leergut|pfand|mehrweg|palett|gutschrift)\w*|"
    r"credit|notes?|returns?|returned|follows?|issued|upon|will|be|is|for|after|the|a|of|your|you|receive|"
    r"goods|"
    r"der|die|das|des|dem|den|eine?[rsnm]?|fuer|ihre?[nrsm]?|sie|wir|ihnen|bei|nach|zur?|zum|von|vom|ueber|"
    r"und|oder|"
    r"wird|werden|erhalten|erteilen|erfolgt|folgt|separat|gesondert|automatisch|umgehend|binnen|innerhalb|"
    r"tagen?|"
    r"wochen|ware|leere?[nr]?|behaelter|kisten|flaschen|faesser|\d+| )+")
_PAYMENT = _regex(r"zahl|payment|\bpaid|\bpay|faellig|\bdue\b|ueberweis|skonto|lastschrift|mahn|valuta")
_PERCENT = _regex(r"[1-9]\d? ?(?:%|prozent|percent|vom hundert)")
_TAX_WORD = _regex(r"(?:regel|normal)satz|steuer(?!berat|kanzlei)|\bust|\bmwst|\bvat\b|\btax")
_WAREHOUSE = _regex(r"\b(?:eu|eg|ec) ?\w*(?:lager|warehouse|depot|hub|logisti)\w*")
REDUCTION = _regex(
    r"skonto|rabatt|\bbon(?:us|i)\b|nachlass|minderung|rueckverguet|(?<!ohne )\babzug|abzueglich|discount|"
    r"rebate|allowance|%"
)
_DATE = (r"(?:\d{1,2} \d{1,2} (?:20)?\d\d|20\d\d \d{1,2} \d{1,2}|20\d{6}|(?:0?[1-9]|1[0-2]) 20\d\d|"
         r"(?:\d{1,2} )?(?:jan|feb|maerz|mar|apr|mai|may|jun|jul|aug|sep|okt|oct|nov|dez|"
         r"dec)\w* (?:\d{1,2} )?20\d\d|"
         r"(?:kw|kalenderwoche|quartal|q) ?\d+)\b")
_FILLER = (r"(?:(?!unbek|offen|unklar|bestell|auftrag|angebot|rechnung|nicht|unknown|order|zahl|"
           r"geplant|voraussicht|erwartet|expected|planned)\w+ ){0,3}")
_SUPPLY_DATE = _regex(
    r"(?:(?:leistung|liefer|supply|deliver|service|performance)\w*|(?:date|period|time) of (?:supply|"
    r"delivery|"
    rf"service|performance)|geliefert|erbracht|ausgefuehrt) (?!bis |ab |until |by )"
    rf"{_FILLER}(?:{_DATE}|(?:im jahr |jahr )?20\d\d$|"
    r"rechnungsdatum|datum der rechnung|invoice date|date of (?:the |this )?invoice)|"
    r"(?:rechnungsdatum|invoice date) (?:\w+ ){0,3}(?:liefer|leistung|supply|delivery)\w* ?dat|"
    rf"\b{_DATE} {_FILLER}(?:geliefert|erbracht|ausgefuehrt|delivered|supplied|performed)")
_ISSUE_DATE = _regex(r"(?:rechnung\w*datum|datum der rechnung|ausstellungsdatum|invoice date|"
                     r"date of (?:the )?"
                     rf"(?:invoice|issue)) (?:\w+ )?{_DATE}")
_INVOICE_NUMBER = _regex(r"\b(?:rechnungs?|invoice) ?(?:nr|nummer|no|number)(?: \w+)? (?:\w+ ){0,2}\w*\d")
_TAX_NUMBER = _regex(r"\b(?:(?P<vat>ust|umsatzsteuer|mwst|vat)|steuer|tax|st) ?(?:id|nr|nummer|no\b|number|"
                     r"reg)"
                     r"[^\d]{0,40}\d(?: ?\w?\d){7}|\b(?P<id>de) ?\d{9}\b")
_PARTY = _regex(r"\b(?:(?P<buyer>ihre?r?|kunden?|kaeufers?|abnehmers?|\w*empfaengers?|your|customers?|"
                r"buyers?)|"
                r"unser\w*|our|eigene|verkaeufers?|lieferanten?|sellers?|suppliers?)\b")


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
    about = _WAREHOUSE.sub(" ", text)
    loose = frozenset() if clear else frozenset(t for t, words in HINTS.items() if words.search(about))
    return Reading(clear, loose, not clear and bool(_DOUBT.search(text)))


def _clear(text: str) -> frozenset[str]:
    """The topics of a text made of nothing but statements, references to the law and neutral words."""
    laws = [(m["nr"] + (m["letter"] or ""), re.sub(r"buchst\w*|bst|lit| ", "", m["rest"]))
            for m in _LAW.finditer(text)]
    rest, said = " ".join(_DIRECTIVE.sub(" ", _LAW.sub(" ", text)).split()), set()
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


def gives_reason(text: str) -> bool:
    """Rulings 81 and 105: a coded reason names an exemption, without a doubt or a tax rate."""
    text = normal(text)
    return bool(_EXEMPTION.search(text)) and not _DOUBT.search(text) and not _RATE.search(text)


def sentences(text: str) -> list[str]:
    """Split at full stops, but not behind a number or a short word such as "Abs."."""
    return [part for part in re.split(r"[;!?]\s|\n|(?<=[^\W\d]{4})\.\s|(?<=\d{4})\.\s", text) if part.strip()]


def clauses(sentence: str) -> list[str]:
    return [normal(part) for part in re.split(r",\s|:\s| - |\b(?:und|aber|and|"
                                              r"but)\b", sentence) if part.strip()]


def disturbs(text: str) -> bool:
    """Rulings 82 and 103: the note may negate, limit, take back or contradict the note beside it."""
    whole = normal(text)
    if _UNFINISHED.search(whole) or re.search(_TAKEN_BACK, whole):
        return True
    if _TAX_WORD.search(_TAX_NUMBER.sub(" ", whole)):     # speaks about tax, and is no clear statement
        return True
    return any((_RESTRICTS.search(c) or _PERCENT.search(c))
               and (_ON_A_NOTE.search(c) or not _EVERYDAY.search(c))
               for s in sentences(text) for c in clauses(s))


def names_self_billing(text: str, credit_note: bool) -> bool:
    """Rulings 85 and 102: an open word for self-billing, or "Gutschrift" that is not clearly a refund."""
    if _SELF_BILLING.search(normal(text)):
        return True
    return not credit_note and any(
        _CREDIT.search(s) and not (_REFUND.search(s) and _REFUND_WORDS.fullmatch(s))
        for s in map(normal, sentences(text)))


def _supply_date(text: str) -> bool:
    """Ruling 105: a date in a sentence about payment is no supply date."""
    for s in sentences(text):
        parts = re.split(r",\s", s) if _PAYMENT.search(normal(s)) else [s]
        if any(_SUPPLY_DATE.search(p) and not _PAYMENT.search(p) for p in map(normal, parts)):
            return True
    return False


def named_details(text: str) -> set[str]:
    """Rulings 76 and 84: the terms for which the text holds a value of the right kind for the right party."""
    found = {"BT-72"} if _supply_date(text) else set()
    text = normal(text)
    values = {"BT-1": _INVOICE_NUMBER, "BT-2": _ISSUE_DATE}
    found |= {term for term, words in values.items() if words.search(text)}
    end = 0
    for m in _TAX_NUMBER.finditer(text):
        before = re.search(r"[^\d]*$", text[max(end, m.start() - 40):m.start()])[0]
        parties = list(_PARTY.finditer(before + m[0]))      # the nearest word before the number counts
        if parties and parties[-1]["buyer"]:
            found |= {"BT-48"} if m["vat"] or m["id"] else set()     # a buyer's tax number replaces nothing
        else:
            found.add("BT-31" if m["vat"] or m["id"] else "BT-32")
        end = m.end()
    return found
