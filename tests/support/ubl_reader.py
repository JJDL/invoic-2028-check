"""Independent reader: UBL Invoice / CreditNote -> {path: (value, attrs)} for EN 16931 terms.

This is the reverse route. It imports nothing from src/, so an error in our mapping or our UBL writer
cannot hide in it. Paths follow docs/PATHS.md.

Binding source: vendor/en16931/ubl/schematron/UBL/*.sch (element names, contexts and cardinalities, rule
ids quoted below) and vendor/en16931/ubl/examples. Where neither of these shows an element, the
testsuite vendor/xrechnung-testsuite (card account, SEPA creditor) does.

No silent loss: each element text and each attribute must be read as a term or stand in IGNORED with a
reason. Anything left over raises UnknownContent.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from lxml import etree

CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
NS = {"cac": CAC, "cbc": CBC}
ROOTS = {
    "{urn:oasis:names:specification:ubl:schema:xsd:Invoice-2}Invoice": "Invoice",
    "{urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2}CreditNote": "CreditNote",
}
SCHEMA_LOCATION = "{http://www.w3.org/2001/XMLSchema-instance}schemaLocation"

# What the reader does not return, and why. Each is checked where it is read, not skipped blindly.
IGNORED = {
    "@xsi:schemaLocation": "technical pointer to the XSD, no invoice content",
    "@currencyID": "repeats BT-5 (for BT-111: BT-6); any other currency raises",
    "TaxScheme/ID": "constant VAT that marks the VAT terms; for the seller another value selects BT-32",
    "ChargeIndicator": "selects allowance or charge group; at price level it must be false",
    "DocumentTypeCode": "130 selects BT-18 / BT-128, 50 in a credit note selects BT-11; others raise",
    "PaymentMeansCode (repeated)": "BG-16 occurs once; each further PaymentMeans must repeat the code",
    "PaymentID (repeated)": "BT-83 occurs once; each further PaymentMeans must repeat it or omit it",
    "CardAccount/NetworkID": "mandatory in UBL, no EN 16931 term",
}

Terms = dict[str, tuple[str, dict[str, str]]]


class UnknownContent(ValueError):
    """The document holds something this reader cannot assign to a term."""


def read_ubl(source: bytes | str | Path) -> Terms:
    return read_ubl_lines(source)[0]


def read_ubl_lines(source: bytes | str | Path) -> tuple[Terms, dict[str, int]]:
    """Terms, and for each path the line of the XML file on which its element starts."""
    data = source if isinstance(source, bytes) else Path(source).read_bytes()
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
    reader = _Reader(etree.fromstring(data, parser))
    reader.document()
    reader.sweep()
    return reader.terms, reader.lines


class _Reader:
    def __init__(self, root: etree._Element):
        if root.tag not in ROOTS:
            raise UnknownContent(f"root element {root.tag}")
        self.root = root
        self.credit = ROOTS[root.tag] == "CreditNote"
        self.terms: Terms = {}
        self.lines: dict[str, int] = {}
        self.read_text: set[etree._Element] = set()
        self.read_attr: set[tuple[etree._Element, str]] = set()
        self.currency = ""

    # --- primitives
    def each(self, parent, path: str) -> list:
        return [] if parent is None else parent.xpath(path, namespaces=NS)

    def first(self, parent, path: str):
        """Only the first match is read; a second one is then found unread by sweep()."""
        return next(iter(self.each(parent, path)), None)

    def mark(self, el) -> str:
        self.read_text.add(el)
        return el.text or ""

    def attr(self, el, name: str) -> str | None:
        if name in el.attrib:
            self.read_attr.add((el, name))
        return el.get(name)

    def put(self, path: str, el, value: str | None = None, **attrs: str) -> None:
        """Store a term. attrs maps our key to the XML attribute name."""
        if el is None:
            return
        if path in self.terms:
            raise UnknownContent(f"{path} occurs twice, line {el.sourceline}")
        found = {key: self.attr(el, name) for key, name in attrs.items()}
        text = self.mark(el)
        self.terms[path] = (
            text if value is None else value,
            {k: v for k, v in found.items() if v is not None},
        )
        self.lines[path] = el.sourceline

    def amount(self, path: str, el) -> None:
        if el is None:
            return
        currency = self.attr(el, "currencyID")
        if currency != self.currency:
            raise UnknownContent(
                f"{path} is in {currency}, the invoice in {self.currency}, line {el.sourceline}"
            )
        self.put(path, el)

    def quantity(self, path: str, unit_path: str, el) -> None:
        if el is None:
            return
        self.put(path, el)
        unit = self.attr(el, "unitCode")
        if unit is not None:
            self.terms[unit_path] = (unit, {})
            self.lines[unit_path] = el.sourceline

    def expect(self, el, allowed: Callable[[str], bool], what: str) -> str:
        """Read an element that selects a term but is none itself."""
        text = "" if el is None else self.mark(el).strip()
        if not allowed(text):
            raise UnknownContent(f"{what}: {text!r}" + ("" if el is None else f", line {el.sourceline}"))
        return text

    def sweep(self) -> None:
        for el in self.root.iter():
            if not isinstance(el.tag, str):
                continue  # comments and processing instructions
            where = f"{self.root.getroottree().getpath(el)}, line {el.sourceline}"
            leaf = not any(isinstance(c.tag, str) for c in el)
            text = "".join(el.xpath("text()"))
            if el not in self.read_text and (leaf or text.strip()):
                raise UnknownContent(f"unread element {where}")
            if el in self.read_text and (not leaf or text != (el.text or "")):
                raise UnknownContent(f"element read as text has further content: {where}")
            for name in el.attrib:
                if (el, name) not in self.read_attr and name != SCHEMA_LOCATION:
                    raise UnknownContent(f"unread attribute {name} at {where}")

    # --- document
    def document(self) -> None:
        r = self.root
        self.currency = r.findtext("cbc:DocumentCurrencyCode", "", NS)
        for path, name in {
            "BG-2/BT-24": "cbc:CustomizationID",  # BR-01
            "BG-2/BT-23": "cbc:ProfileID",
            "BT-1": "cbc:ID",  # BR-02
            "BT-2": "cbc:IssueDate",  # BR-03
            "BT-3": "cbc:CreditNoteTypeCode" if self.credit else "cbc:InvoiceTypeCode",  # BR-04
            "BT-5": "cbc:DocumentCurrencyCode",  # BR-05
            "BT-6": "cbc:TaxCurrencyCode",  # BR-53
            "BT-7": "cbc:TaxPointDate",  # BR-CO-03
            "BT-8": "cac:InvoicePeriod/cbc:DescriptionCode",  # BR-CO-03, UBL-SR-49
            "BT-10": "cbc:BuyerReference",
            "BT-12": "cac:ContractDocumentReference/cbc:ID",  # UBL-SR-01
            "BT-13": "cac:OrderReference/cbc:ID",
            "BT-14": "cac:OrderReference/cbc:SalesOrderID",
            "BT-15": "cac:ReceiptDocumentReference/cbc:ID",  # UBL-SR-02
            "BT-16": "cac:DespatchDocumentReference/cbc:ID",  # UBL-SR-03
            "BT-17": "cac:OriginatorDocumentReference/cbc:ID",  # UBL-SR-56
            "BT-19": "cbc:AccountingCost",
            "BT-20": "cac:PaymentTerms/cbc:Note",  # UBL-SR-05
        }.items():
            self.put(path, self.first(r, name))
        # BT-9: DueDate in an invoice, PaymentMeans/PaymentDueDate in a credit note (UBL-SR-45)
        due = "cac:PaymentMeans/cbc:PaymentDueDate" if self.credit else "cbc:DueDate"
        self.put("BT-9", self.first(r, due))
        if not self.credit:
            self.put("BT-11", self.first(r, "cac:ProjectReference/cbc:ID"))  # UBL-SR-39
        self.notes()
        for n, ref in enumerate(self.each(r, "cac:BillingReference"), 1):  # BR-55, UBL-SR-06
            self.put(f"BG-3[{n}]/BT-25", self.first(ref, "cac:InvoiceDocumentReference/cbc:ID"))
            self.put(f"BG-3[{n}]/BT-26", self.first(ref, "cac:InvoiceDocumentReference/cbc:IssueDate"))
        self.parties()
        self.delivery()
        self.payment()
        self.allowances(
            r,
            "",
            ("BG-20", "BG-21"),
            ("BT-92 BT-93 BT-94 BT-97 BT-98", "BT-99 BT-100 BT-101 BT-104 BT-105"),
            (("BT-95", "BT-96"), ("BT-102", "BT-103")),
        )
        self.totals()
        self.attachments()
        lines = "cac:CreditNoteLine" if self.credit else "cac:InvoiceLine"  # BR-16
        for n, line in enumerate(self.each(r, lines), 1):
            self.line(f"BG-25[{n}]", line)

    def notes(self) -> None:
        # EN 16931-3-2 writes BT-21 into the note text as "#CODE#text". Only that exact form is split;
        # "text##Delivery terms" (sample 1) stays whole.
        for n, note in enumerate(self.each(self.root, "cbc:Note"), 1):
            coded = re.match(r"#([A-Z]{3})#(.*)\Z", note.text or "", re.S)
            if coded:
                self.put(f"BG-1[{n}]/BT-21", note, coded[1])
                self.put(f"BG-1[{n}]/BT-22", note, coded[2])
            else:
                self.put(f"BG-1[{n}]/BT-22", note)

    def address(self, group: str, parent, terms: str) -> None:
        names = (
            "cbc:StreetName",
            "cbc:AdditionalStreetName",
            "cac:AddressLine/cbc:Line",
            "cbc:CityName",
            "cbc:PostalZone",
            "cbc:CountrySubentity",
            "cac:Country/cbc:IdentificationCode",
        )
        for term, name in zip(terms.split(), names, strict=True):
            self.put(f"{group}/{term}", self.first(parent, name))

    def contact(self, group: str, party, terms: str) -> None:
        for term, name in zip(terms.split(), ("Name", "Telephone", "ElectronicMail"), strict=True):
            self.put(f"{group}/{term}", self.first(party, f"cac:Contact/cbc:{name}"))

    def tax_ids(self, party, vat_path: str, other_path: str | None = None) -> None:
        for reg in self.each(party, "cac:PartyTaxScheme"):  # UBL-SR-12, -13, -53
            scheme = self.expect(self.first(reg, "cac:TaxScheme/cbc:ID"), bool, "tax scheme").upper()
            path = vat_path if scheme == "VAT" else other_path
            if path is None:
                raise UnknownContent(f"tax scheme {scheme}, line {reg.sourceline}")
            self.put(path, self.first(reg, "cbc:CompanyID"))

    def parties(self) -> None:
        seller = self.first(self.root, "cac:AccountingSupplierParty/cac:Party")
        self.put("BG-4/BT-27", self.first(seller, "cac:PartyLegalEntity/cbc:RegistrationName"))  # BR-06
        self.put("BG-4/BT-28", self.first(seller, "cac:PartyName/cbc:Name"))  # UBL-SR-10
        ids = [i for i in self.each(seller, "cac:PartyIdentification/cbc:ID") if not self.creditor(i)]
        for n, el in enumerate(ids, 1):
            self.put(f"BG-4/BT-29[{n}]", el, scheme="schemeID")  # BR-CO-26
        self.put("BG-4/BT-30", self.first(seller, "cac:PartyLegalEntity/cbc:CompanyID"), scheme="schemeID")
        self.tax_ids(seller, "BG-4/BT-31", "BG-4/BT-32")
        self.put("BG-4/BT-33", self.first(seller, "cac:PartyLegalEntity/cbc:CompanyLegalForm"))  # UBL-SR-14
        self.put("BG-4/BT-34", self.first(seller, "cbc:EndpointID"), scheme="schemeID")  # BR-62
        self.address(
            "BG-4/BG-5", self.first(seller, "cac:PostalAddress"), "BT-35 BT-36 BT-162 BT-37 BT-38 BT-39 BT-40"
        )
        self.contact("BG-4/BG-6", seller, "BT-41 BT-42 BT-43")

        buyer = self.first(self.root, "cac:AccountingCustomerParty/cac:Party")
        self.put("BG-7/BT-44", self.first(buyer, "cac:PartyLegalEntity/cbc:RegistrationName"))  # BR-07
        self.put("BG-7/BT-45", self.first(buyer, "cac:PartyName/cbc:Name"))  # UBL-SR-40
        self.put("BG-7/BT-46", self.first(buyer, "cac:PartyIdentification/cbc:ID"), scheme="schemeID")
        self.put("BG-7/BT-47", self.first(buyer, "cac:PartyLegalEntity/cbc:CompanyID"), scheme="schemeID")
        self.tax_ids(buyer, "BG-7/BT-48")
        self.put("BG-7/BT-49", self.first(buyer, "cbc:EndpointID"), scheme="schemeID")  # BR-63
        self.address(
            "BG-7/BG-8", self.first(buyer, "cac:PostalAddress"), "BT-50 BT-51 BT-163 BT-52 BT-53 BT-54 BT-55"
        )
        self.contact("BG-7/BG-9", buyer, "BT-56 BT-57 BT-58")

        payee = self.first(self.root, "cac:PayeeParty")
        self.put("BG-10/BT-59", self.first(payee, "cac:PartyName/cbc:Name"))  # BR-17
        payee_ids = [i for i in self.each(payee, "cac:PartyIdentification/cbc:ID") if not self.creditor(i)]
        self.put("BG-10/BT-60", next(iter(payee_ids), None), scheme="schemeID")  # UBL-SR-20
        self.put("BG-10/BT-61", self.first(payee, "cac:PartyLegalEntity/cbc:CompanyID"), scheme="schemeID")

        rep = self.first(self.root, "cac:TaxRepresentativeParty")
        self.put("BG-11/BT-62", self.first(rep, "cac:PartyName/cbc:Name"))  # BR-18
        self.tax_ids(rep, "BG-11/BT-63")  # BR-56
        self.address(
            "BG-11/BG-12", self.first(rep, "cac:PostalAddress"), "BT-64 BT-65 BT-164 BT-66 BT-67 BT-68 BT-69"
        )

    def creditor(self, el) -> bool:
        """BT-90: party identifier of seller or payee with scheme SEPA (UBL-SR-29)."""
        if (el.get("schemeID") or "").upper() != "SEPA":
            return False
        self.attr(el, "schemeID")
        self.put("BG-16/BG-19/BT-90", el)
        return True

    def delivery(self) -> None:
        d = self.first(self.root, "cac:Delivery")  # UBL-SR-24
        self.put("BG-13/BT-70", self.first(d, "cac:DeliveryParty/cac:PartyName/cbc:Name"))  # UBL-SR-25
        self.put("BG-13/BT-71", self.first(d, "cac:DeliveryLocation/cbc:ID"), scheme="schemeID")
        self.put("BG-13/BT-72", self.first(d, "cbc:ActualDeliveryDate"))
        self.put("BG-13/BG-14/BT-73", self.first(self.root, "cac:InvoicePeriod/cbc:StartDate"))  # BR-29
        self.put("BG-13/BG-14/BT-74", self.first(self.root, "cac:InvoicePeriod/cbc:EndDate"))
        self.address(
            "BG-13/BG-15",
            self.first(d, "cac:DeliveryLocation/cac:Address"),
            "BT-75 BT-76 BT-165 BT-77 BT-78 BT-79 BT-80",
        )

    def payment(self) -> None:
        account = 0
        for means in self.each(self.root, "cac:PaymentMeans"):
            code = self.first(means, "cbc:PaymentMeansCode")
            self.once("BG-16/BT-81", code)  # BR-49, UBL-SR-47
            name = None if code is None else self.attr(code, "name")  # UBL-SR-46
            if name is not None:
                if self.terms.setdefault("BG-16/BT-82", (name, {}))[0] != name:
                    raise UnknownContent(f"second payment means text {name!r}")
                self.lines.setdefault("BG-16/BT-82", code.sourceline)
            self.once("BG-16/BT-83", self.first(means, "cbc:PaymentID"))  # UBL-SR-44
            acc = self.first(means, "cac:PayeeFinancialAccount")  # BR-50, BR-61
            if acc is not None:
                account += 1
                group = f"BG-16/BG-17[{account}]"
                self.put(f"{group}/BT-84", self.first(acc, "cbc:ID"))
                self.put(f"{group}/BT-85", self.first(acc, "cbc:Name"))
                self.put(f"{group}/BT-86", self.first(acc, "cac:FinancialInstitutionBranch/cbc:ID"))
            card = self.first(means, "cac:CardAccount")  # BR-51, UBL-SR-54
            self.put("BG-16/BG-18/BT-87", self.first(card, "cbc:PrimaryAccountNumberID"))
            self.put("BG-16/BG-18/BT-88", self.first(card, "cbc:HolderName"))
            network = self.first(card, "cbc:NetworkID")
            if network is not None:
                self.mark(network)
            mandate = self.first(means, "cac:PaymentMandate")  # UBL-SR-28, -55
            self.put("BG-16/BG-19/BT-89", self.first(mandate, "cbc:ID"))
            self.put("BG-16/BG-19/BT-91", self.first(mandate, "cac:PayerFinancialAccount/cbc:ID"))

    def once(self, path: str, el) -> None:
        """A term that EN 16931 allows once but UBL repeats in each PaymentMeans."""
        if el is None:
            return
        if path not in self.terms:
            self.put(path, el)
        elif self.mark(el) != self.terms[path][0]:
            raise UnknownContent(f"second, different {path}: {el.text!r}, line {el.sourceline}")

    def allowances(self, parent, prefix, groups, terms, taxes) -> None:
        """BR-31..BR-38 (document), BR-41..BR-44 (line). terms: amount base percent reason code."""
        count = [0, 0]
        for ac in self.each(parent, "cac:AllowanceCharge"):
            flag = self.expect(
                self.first(ac, "cbc:ChargeIndicator"),
                lambda t: t in ("true", "false", "1", "0"),
                "ChargeIndicator",
            )
            kind = int(flag in ("true", "1"))
            count[kind] += 1
            group = f"{prefix}{groups[kind]}[{count[kind]}]"
            amount, base, percent, reason, code = terms[kind].split()
            self.amount(f"{group}/{amount}", self.first(ac, "cbc:Amount"))
            self.amount(f"{group}/{base}", self.first(ac, "cbc:BaseAmount"))
            self.put(f"{group}/{percent}", self.first(ac, "cbc:MultiplierFactorNumeric"))
            self.put(f"{group}/{reason}", self.first(ac, "cbc:AllowanceChargeReason"))
            self.put(f"{group}/{code}", self.first(ac, "cbc:AllowanceChargeReasonCode"))
            if taxes:
                self.tax_category(group, self.first(ac, "cac:TaxCategory"), taxes[kind])

    def tax_category(self, group: str, category, terms) -> None:
        if category is None:
            return
        self.put(f"{group}/{terms[0]}", self.first(category, "cbc:ID"))
        self.put(f"{group}/{terms[1]}", self.first(category, "cbc:Percent"))
        self.expect(self.first(category, "cac:TaxScheme/cbc:ID"), lambda t: t.upper() == "VAT", "tax scheme")

    def totals(self) -> None:
        t = self.first(self.root, "cac:LegalMonetaryTotal")
        for term, name in {
            "BT-106": "LineExtensionAmount",  # BR-12
            "BT-107": "AllowanceTotalAmount",  # BR-CO-11
            "BT-108": "ChargeTotalAmount",  # BR-CO-12
            "BT-109": "TaxExclusiveAmount",  # BR-13
            "BT-112": "TaxInclusiveAmount",  # BR-14
            "BT-113": "PrepaidAmount",  # BR-CO-16
            "BT-114": "PayableRoundingAmount",  # BR-CO-16
            "BT-115": "PayableAmount",  # BR-15
        }.items():
            self.amount(f"BG-22/{term}", self.first(t, f"cbc:{name}"))
        tax_currency = self.root.findtext("cbc:TaxCurrencyCode", None, NS)
        n = 0
        for total in self.each(self.root, "cac:TaxTotal"):
            el = self.first(total, "cbc:TaxAmount")
            if (
                el is not None
                and el.get("currencyID") not in (self.currency, None)
                and el.get("currencyID") == tax_currency
            ):  # BR-53
                self.attr(el, "currencyID")
                self.put("BG-22/BT-111", el)
            else:
                self.amount("BG-22/BT-110", el)  # BR-CO-14, BR-CO-15
            for sub in self.each(total, "cac:TaxSubtotal"):  # BR-45..BR-48
                n += 1
                group = f"BG-23[{n}]"
                self.amount(f"{group}/BT-116", self.first(sub, "cbc:TaxableAmount"))
                self.amount(f"{group}/BT-117", self.first(sub, "cbc:TaxAmount"))
                category = self.first(sub, "cac:TaxCategory")
                self.tax_category(group, category, ("BT-118", "BT-119"))
                self.put(f"{group}/BT-120", self.first(category, "cbc:TaxExemptionReason"))  # BR-E-10
                self.put(f"{group}/BT-121", self.first(category, "cbc:TaxExemptionReasonCode"))

    def attachments(self) -> None:
        n = 0
        for doc in self.each(self.root, "cac:AdditionalDocumentReference"):
            code_el = self.first(doc, "cbc:DocumentTypeCode")
            if code_el is not None:  # UBL-SR-04, UBL-SR-43
                codes = ("130", "50") if self.credit else ("130",)
                code = self.expect(code_el, lambda t, c=codes: t in c, "DocumentTypeCode")
                if code == "130":
                    self.put("BT-18", self.first(doc, "cbc:ID"), scheme="schemeID")
                else:
                    self.put("BT-11", self.first(doc, "cbc:ID"))
                continue
            n += 1
            group = f"BG-24[{n}]"
            self.put(f"{group}/BT-122", self.first(doc, "cbc:ID"))  # BR-52
            self.put(f"{group}/BT-123", self.first(doc, "cbc:DocumentDescription"))  # UBL-SR-33
            self.put(f"{group}/BT-124", self.first(doc, "cac:Attachment/cac:ExternalReference/cbc:URI"))
            self.put(
                f"{group}/BT-125",
                self.first(doc, "cac:Attachment/cbc:EmbeddedDocumentBinaryObject"),
                mime="mimeCode",
                filename="filename",
            )  # UBL-DT-06, -07

    def line(self, group: str, line) -> None:
        self.put(f"{group}/BT-126", self.first(line, "cbc:ID"))  # BR-21
        self.put(f"{group}/BT-127", self.first(line, "cbc:Note"))  # UBL-SR-34
        for doc in self.each(line, "cac:DocumentReference"):  # UBL-SR-52
            code = self.first(doc, "cbc:DocumentTypeCode")
            if code is not None:
                self.expect(code, lambda t: t == "130", "line DocumentTypeCode")
            self.put(f"{group}/BT-128", self.first(doc, "cbc:ID"), scheme="schemeID")
        quantity = "cbc:CreditedQuantity" if self.credit else "cbc:InvoicedQuantity"  # BR-22, BR-23
        self.quantity(f"{group}/BT-129", f"{group}/BT-130", self.first(line, quantity))
        self.amount(f"{group}/BT-131", self.first(line, "cbc:LineExtensionAmount"))  # BR-24
        self.put(f"{group}/BT-132", self.first(line, "cac:OrderLineReference/cbc:LineID"))  # UBL-SR-35
        self.put(f"{group}/BT-133", self.first(line, "cbc:AccountingCost"))
        self.put(f"{group}/BG-26/BT-134", self.first(line, "cac:InvoicePeriod/cbc:StartDate"))  # BR-30
        self.put(f"{group}/BG-26/BT-135", self.first(line, "cac:InvoicePeriod/cbc:EndDate"))
        self.allowances(
            line,
            f"{group}/",
            ("BG-27", "BG-28"),
            ("BT-136 BT-137 BT-138 BT-139 BT-140", "BT-141 BT-142 BT-143 BT-144 BT-145"),
            None,
        )
        price = self.first(line, "cac:Price")  # BR-26
        self.amount(f"{group}/BG-29/BT-146", self.first(price, "cbc:PriceAmount"))
        self.quantity(f"{group}/BG-29/BT-149", f"{group}/BG-29/BT-150", self.first(price, "cbc:BaseQuantity"))
        discount = self.first(price, "cac:AllowanceCharge")  # BR-28, UBL-SR-37
        if discount is not None:
            self.expect(
                self.first(discount, "cbc:ChargeIndicator"),
                lambda t: t in ("false", "0"),
                "price ChargeIndicator",
            )
            self.amount(f"{group}/BG-29/BT-147", self.first(discount, "cbc:Amount"))
            self.amount(f"{group}/BG-29/BT-148", self.first(discount, "cbc:BaseAmount"))
        item = self.first(line, "cac:Item")
        self.tax_category(
            f"{group}/BG-30", self.first(item, "cac:ClassifiedTaxCategory"), ("BT-151", "BT-152")
        )
        g = f"{group}/BG-31"
        self.put(f"{g}/BT-153", self.first(item, "cbc:Name"))  # BR-25
        self.put(f"{g}/BT-154", self.first(item, "cbc:Description"))  # UBL-SR-50
        self.put(f"{g}/BT-155", self.first(item, "cac:SellersItemIdentification/cbc:ID"))
        self.put(f"{g}/BT-156", self.first(item, "cac:BuyersItemIdentification/cbc:ID"))
        self.put(f"{g}/BT-157", self.first(item, "cac:StandardItemIdentification/cbc:ID"), scheme="schemeID")
        for n, el in enumerate(self.each(item, "cac:CommodityClassification/cbc:ItemClassificationCode"), 1):
            self.put(f"{g}/BT-158[{n}]", el, scheme="listID", version="listVersionID")  # BR-64, BR-65
        self.put(f"{g}/BT-159", self.first(item, "cac:OriginCountry/cbc:IdentificationCode"))
        for n, prop in enumerate(self.each(item, "cac:AdditionalItemProperty"), 1):  # BR-54
            self.put(f"{g}/BG-32[{n}]/BT-160", self.first(prop, "cbc:Name"))
            self.put(f"{g}/BG-32[{n}]/BT-161", self.first(prop, "cbc:Value"))
