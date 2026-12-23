"""Seller, buyer, payee, tax representative, delivery party, and the bank details that stand under them."""
from __future__ import annotations

from ..edifact.tree import Group
from ..model import Status
from .discounts import PENALTY_OR_DISCOUNT, coded_terms
from .reader import Candidate, Reader, inexact, unclear
from .values import country as iso_country

NAME, ID, FREE = "C080/3036", "C082/3039", "C058/3124"
ADDRESS = {"BG-4": ("BG-5", "BT-35", "BT-36", "BT-162", "BT-37", "BT-38", "BT-39", "BT-40"),
           "BG-7": ("BG-8", "BT-50", "BT-51", "BT-163", "BT-52", "BT-53", "BT-54", "BT-55"),
           "BG-11": ("BG-12", "BT-64", "BT-65", "BT-164", "BT-66", "BT-67", "BT-68", "BT-69"),
           "BG-13": ("BG-15", "BT-75", "BT-76", "BT-165", "BT-77", "BT-78", "BT-79", "BT-80")}
ISSUER = ("only the issuer of the invoice (NAD+II) is given; whether the issuer is also the supplier is not "
          "certain")  # ruling 65
UNKNOWN_KIND = "the kind of this number is not coded (RFF+ZZZ or no qualifier)"
BUYER_UNCLEAR = "BY and IV name different parties; only the contract shows who received the supply"


class Party:
    """One EN 16931 party, read from one or more NAD groups that stand for it."""

    def __init__(self, r: Reader, bg: str, groups: list[Group], codes: str, law: bool = False,
                 differ: Status = Status.CONFLICTING, why: str = "", strict: bool = False, doubt: str = ""):
        self.r, self.bg, self.groups, self.codes, self.law = r, bg, groups, codes, law
        self.differ, self.why, self.strict = differ, why, strict
        self.doubt = doubt      # why it is not certain that these NAD groups stand for this party
        for group in groups:
            r.use(group.segments[0], "3035")
        self.free = [] if not law or self.values(NAME) else r.joined([g.segments[0] for g in groups], FREE)
        ids = [c.raw for c in self.values(ID)]
        self.only_number = f"only identified by number {', '.join(dict.fromkeys(ids))}" if ids else ""

    def values(self, *paths: str, n: int = 1, **how) -> list[Candidate]:
        return self.r.each([g.segments[0] for g in self.groups], *paths, n=n, **how)

    def references(self, *codes: str | None) -> list[Candidate]:
        groups = [s for g in self.groups for s in self.r.groups("party_reference", g)]
        return self.r.each(self.r.find(groups, "RFF", C506_1153=codes), "C506/1154")

    def put(self, path: str, found: list[Candidate], looked: str = "") -> None:
        path = f"{self.bg}/{path}"
        if self.strict and found and (len(found) < len(self.groups) or len({c.target for c in found}) > 1):
            found = unclear(found, BUYER_UNCLEAR + ": " + "; ".join(
                f"segment {c.sources[0].segment} says {c.raw!r}" for c in found))
        elif not found and looked and self.free:
            text = self.free[0]
            self.r.add(path, Status.FREE_TEXT_ONLY, None, text.sources,
                       note=f"name and address stand only in the unstructured text {text.raw!r}")
            return
        elif not found and looked and self.only_number and not self.values(NAME):
            looked += f"; {self.only_number}"
        if self.doubt:
            found = unclear(found, self.doubt)
        self.r.put(path, found, looked, self.differ, self.why)

    def register(self, path: str) -> None:
        """The company register number: RFF+XA before RFF+GN (rulings 60 and 79)."""
        own, other = self.references("XA"), self.references("GN")
        for c in other if own else ():
            if c.raw != own[0].raw:
                self.r.warn(f"segment {c.sources[0].segment} (RFF+GN): {c.raw!r} not used, because RFF+XA "
                            f"gives the register number {own[0].raw!r}")
        self.put(path, own or self.r.as_in_d14b(other, "RFF+GN for the register number"))

    def name(self, bt: str, trading: str = "", extra: list[Candidate] | None = None) -> None:
        segs = [g.segments[0] for g in self.groups]
        if self.r.codes["trading_name"]:
            found = self.values(NAME)
            if trading:
                self.put(trading, self.values(NAME, n=2))
        else:
            found = [c for s in segs for c in self.r.joined([s], NAME)]
        self.put(bt, found + (extra or []), f"C080/3036 of NAD+{self.codes}" if self.law else "")

    def ids(self, path: str, repeats: bool = False) -> None:
        found: dict[object, list[Candidate]] = {}
        for group in self.groups:
            seg = group.segments[0]
            listed, agency = seg.get("C082/1131") or "", seg.get("C082/3055")
            scheme = listed if len(listed) == 4 and listed.isdigit() else "0088" if agency == "9" else ""
            because = "" if not scheme or scheme == listed else \
                "scheme 0088 (GLN) follows from the agency code 3055 = 9 (GS1)"
            if one := self.r.one(seg, ID, because=because, **({"scheme": scheme} if scheme else {})):
                self.r.use(seg, *(["C082/1131"] if scheme == listed else []))
                found.setdefault((one.target, scheme) if repeats else "", []).append(one)
        for i, same in enumerate(found.values(), 1):
            self.put(f"{path}[{i}]" if repeats else path, same)

    def address(self) -> None:
        bg, street, line2, line3, city, post_code, region, country = ADDRESS[self.bg]
        nad = f"of NAD+{self.codes}" if self.law else ""

        def need(what: str) -> str:
            return f"{what} {nad}" if nad else ""

        self.put(f"{bg}/{street}", self.values("C059/3042"), need("C059/3042 (street)"))
        self.put(f"{bg}/{line2}", self.values("C059/3042", n=2))
        third = [c for g in self.groups for c in self.r.joined([g.segments[0]], "C059/3042", only=(3, 4))]
        self.put(f"{bg}/{line3}", third)
        self.put(f"{bg}/{city}", self.values("3164"), need("3164 (city)"))
        self.put(f"{bg}/{post_code}", self.values("3251"), need("3251 (post code)"))
        self.put(f"{bg}/{region}", [
            c if c.sources[0].element.startswith("C819/3228") else inexact([c], "region given as a code")[0]
            for c in self.values("C819/3228", "3229", "C819/3229")])  # ruling 79
        self.put(f"{bg}/{country}", self.values("3207", convert=iso_country), need("3207 (country)"))

    def contact(self, bg: str, name: str, phone: str, mail: str, electronic: str) -> None:
        r, apart = self.r, self.r.codes["electronic_address"]
        groups = [c for g in self.groups for c in r.groups("contact", g)]
        people = [g for g in groups if g.segments[0].get("3139") not in apart]
        address = [g for g in groups if g.segments[0].get("3139") in apart]
        for seg in r.find(people + address, "CTA"):
            r.use(seg, "3139")
        self.put(f"{bg}/{name}", r.each(r.find(people, "CTA"), "C056/3412"))
        for path, where, code, attrs in ((f"{bg}/{phone}", people, "TE", {}),
                                         (f"{bg}/{mail}", people, "EM", {}),
                                         (electronic, address, "EM", {"scheme": "EM"})):
            found = []
            for seg in r.find(where, "COM"):
                for n, kind in seg.all("C076/3155"):
                    if kind == code and (one := r.one(seg, "C076/3148", n=n, **attrs)):
                        r.used.add((seg.index, "C076/3155", n))
                        found.append(one)
            self.put(path, found)


def nads(r: Reader, *codes: str) -> list[Group]:
    return [g for g in r.groups("party") if g.segments[0].get("3035") in codes]


def seller(r: Reader) -> Party:
    main, supplier = nads(r, "SE"), nads(r, "SU")
    issuer = [] if main or supplier else nads(r, "II")
    p = Party(r, "BG-4", main or supplier or issuer, "SE or SU", law=True, doubt=ISSUER if issuer else "")
    extra = []
    if main and supplier:
        extra = [c for g in supplier for c in r.joined([g.segments[0]], NAME)]
    p.name("BT-27", "BT-28", extra)
    p.ids("BT-29", repeats=True)
    p.register("BT-30")
    vat, tax = p.references("VA"), p.references("AHP", "FC")
    if not vat and not tax:
        vat = tax = unclear(p.references("ZZZ", None), UNKNOWN_KIND)  # ruling 60: it may be either
    looked = "" if vat or tax else "RFF+VA, RFF+FC and RFF+AHP under NAD+SE or SU"
    p.put("BT-31", vat, looked)
    p.put("BT-32", tax, looked)
    p.put("BT-33", _text(r, "REG"))
    p.address()
    p.contact("BG-6", "BT-41", "BT-42", "BT-43", "BT-34")
    return p


def buyer(r: Reader) -> Party:
    main, invoicee = nads(r, "BY"), nads(r, "IV")
    strict = bool(main and invoicee) and _different(main[0], invoicee[0])
    both = bool(main and invoicee)
    p = Party(r, "BG-7", main + invoicee, "BY or IV", law=True, strict=strict,
              differ=Status.AMBIGUOUS if both else Status.CONFLICTING,
              why="BY and IV do not agree" if both else "")
    p.name("BT-44", "BT-45")
    p.ids("BT-46")
    p.register("BT-47")
    p.put("BT-48", p.references("VA"))
    p.address()
    p.contact("BG-9", "BT-56", "BT-57", "BT-58", "BT-49")
    r.put("BT-10", p.references("CR"))
    r.put("BT-19", p.references("AOU"))
    return p


def _different(a: Group, b: Group) -> bool:
    """Whether two NAD groups name different parties: by name, or by number where a name is missing."""
    one, two = a.segments[0], b.segments[0]
    for path in (NAME, ID):
        if one.get(path) and two.get(path):
            return one.all(path) != two.all(path)
    return True


def others(r: Reader) -> Party:
    """Payee, tax representative and delivery party; returns the payee."""
    payee = Party(r, "BG-10", nads(r, "PE"), "PE")
    payee.name("BT-59")
    payee.ids("BT-60")
    payee.register("BT-61")
    agent = Party(r, "BG-11", nads(r, "LC"), "LC", law=bool(nads(r, "LC")))
    if agent.groups:
        agent.name("BT-62")
        agent.put("BT-63", agent.references("VA"), "RFF+VA under NAD+LC")
        agent.address()
    delivery = Party(r, "BG-13", nads(r, "DP"), "DP")
    delivery.name("BT-70")
    delivery.ids("BT-71")
    delivery.address()
    return payee


def payment(r: Reader, sell: Party, buy: Party, payee: Party) -> None:
    terms, root = r.groups("terms"), r.msg.root
    r.put("BG-16/BT-81", r.each(r.find([root, *terms], "PAI"), "C534/4461"))
    references = r.find(r.groups("reference"), "RFF", C506_1153="PQ")
    r.put("BG-16/BT-83", r.each(references, "C506/1154"))
    due = [g for g in terms if g.segments[0].get("4279") not in PENALTY_OR_DISCOUNT]
    r.put("BT-9", r.dates(due, "13", "140"))
    r.put("BT-20", coded_terms(r) + _text(r, "AAB"))

    accounts: dict[str, list] = {}
    for seg in r.find(sell.groups + payee.groups, "FII", _3035="RB"):
        if number := seg.get("C078/3194"):
            accounts.setdefault(number, []).append(seg)
    for i, segs in enumerate(accounts.values(), 1):
        path = f"BG-16/BG-17[{i}]"
        r.put(f"{path}/BT-84", r.each(segs, "C078/3194"))
        r.put(f"{path}/BT-85", [c for s in segs for c in r.joined([s], "C078/3192")])
        bics = [s for s in segs if s.get("C088/1131") in (None, "25")]  # 25: bank identification (BIC)
        r.put(f"{path}/BT-86", r.each(bics, "C088/3433"))
        for seg in bics:
            r.use(seg, "C088/1131")
    cards = r.find(buy.groups, "FII", _3035="PB")
    r.put("BG-16/BG-18/BT-87", r.each(cards, "C078/3194"))
    r.put("BG-16/BG-18/BT-88", [c for s in cards for c in r.joined([s], "C078/3192")])
    both = Party(r, "BG-16/BG-19", sell.groups + buy.groups + payee.groups, "")
    both.put("BT-89", both.references("AVS"))
    both.put("BT-91", r.each(r.find(buy.groups, "FII", _3035="BI"), "C078/3194"))


def _text(r: Reader, code: str) -> list[Candidate]:
    return coded_text(r, [r.msg.root], code)


def coded_text(r: Reader, groups: list[Group], *codes: str) -> list[Candidate]:
    """The text of coded FTX notes. A coded note in a text field counts as another form (DECISIONS.md)."""
    found = r.joined(r.find(groups, "FTX", _4451=codes), "C108/4440")
    return inexact(found, f"text of the coded note FTX+{'/'.join(codes)}")
