"""Write the mapped values as a UBL 2.1 Invoice or CreditNote, and nothing else.

Every finding with a target ends up in the document, or UblError names the path. No value is computed,
defaulted or filled in. Three things that are not invoice values are written, because UBL needs them:
- fixed markers: charge or allowance, tax scheme VAT (other: FC), document type 130 and 50, scheme SEPA;
- an empty cbc:ID before a sales order reference without a purchase order reference, and an empty
  cbc:NetworkID in a payment card: UBL demands the element, EN 16931 has no value for it;
- the payment means code and the payment reference are repeated for every further credit transfer, as in the
  official example 01.01.

Placement source: the UBL/CII twins 01.01-01.04_comprehensive_test in vendor/xrechnung-testsuite (the CII file
marks each value with its BT number); tests/unit/test_ubl.py repeats that comparison and names the rules that
confirm the rest. Credit notes: BT-9 in vendor/xrechnung-schematron/test/instances/ubl-cn/
ubl-cn-br-tmp-6-test.xml, BT-11 in vendor/en16931/test/testfiles/CreditNote-Max_content.xml line 81.
"""
from __future__ import annotations

import re

from lxml import etree

from .model import Finding, MappedInvoice
from .terms import pattern_of

_URN = "urn:oasis:names:specification:ubl:schema:xsd:"
_NS = {"cac": _URN + "CommonAggregateComponents-2", "cbc": _URN + "CommonBasicComponents-2"}

# BR-CL-01 in vendor/en16931/ubl/schematron/codelist/EN16931-UBL-codes.sch, part CreditNoteTypeCode. 81 is
# in both parts; UNTDID 1001 calls it "Credit note related to goods or services", so it becomes a CreditNote.
CREDIT_NOTE_CODES = frozenset("81 83 261 262 296 308 381 396 420 458 502 503 532".split())


class UblError(Exception):
    """A value that this module cannot express in UBL. The message starts with the path."""


# --- where each term goes
# "cac:X#key" is one particular cac:X: the same key means the same element. {0}, {1} are the indexes of the
# finding's path. "@name" is an attribute of an element that another term writes.

def _address(group: str, element: str, line1: int, line3: int) -> dict[str, str]:
    """Five of the six address terms are numbered in a row; line 3 was added to the standard later."""
    numbers = (line1, line1 + 1, line3, line1 + 2, line1 + 3, line1 + 4, line1 + 5)
    steps = ("cbc:StreetName", "cbc:AdditionalStreetName", "cac:AddressLine/cbc:Line", "cbc:CityName",
             "cbc:PostalZone", "cbc:CountrySubentity", "cac:Country/cbc:IdentificationCode")
    return {f"{group}/BT-{n}": f"{element}/{step}" for n, step in zip(numbers, steps, strict=True)}


def _allowance(group: str, element: str, first: int, with_tax: bool) -> dict[str, str]:
    steps = ["cbc:Amount", "cbc:BaseAmount", "cbc:MultiplierFactorNumeric"]
    if with_tax:
        steps += ["cac:TaxCategory/cbc:ID", "cac:TaxCategory/cbc:Percent"]
    steps += ["cbc:AllowanceChargeReason", "cbc:AllowanceChargeReasonCode"]
    return {f"{group}/BT-{first + i}": f"{element}/{step}" for i, step in enumerate(steps)}


_SELLER = "cac:AccountingSupplierParty/cac:Party"
_BUYER = "cac:AccountingCustomerParty/cac:Party"
_AGENT = "cac:TaxRepresentativeParty"
_MEANS = "cac:PaymentMeans#1"
_TOTAL = "cac:LegalMonetaryTotal"
_SUBTOTAL = "cac:TaxTotal#document/cac:TaxSubtotal#{0}"
_ATTACHED = "cac:AdditionalDocumentReference#supporting{0}"
_LINE = "cac:InvoiceLine#{0}"
_ITEM = f"{_LINE}/cac:Item"
_PRICE = f"{_LINE}/cac:Price"

PLACES: dict[str, str] = {
    "BT-1": "cbc:ID",
    "BT-2": "cbc:IssueDate",
    "BT-3": "cbc:InvoiceTypeCode",
    "BT-5": "cbc:DocumentCurrencyCode",
    "BT-6": "cbc:TaxCurrencyCode",
    "BT-7": "cbc:TaxPointDate",
    "BT-8": "cac:InvoicePeriod/cbc:DescriptionCode",
    "BT-9": "cbc:DueDate",
    "BT-10": "cbc:BuyerReference",
    "BT-11": "cac:ProjectReference/cbc:ID",
    "BT-12": "cac:ContractDocumentReference/cbc:ID",
    "BT-13": "cac:OrderReference/cbc:ID",
    "BT-14": "cac:OrderReference/cbc:SalesOrderID",
    "BT-15": "cac:ReceiptDocumentReference/cbc:ID",
    "BT-16": "cac:DespatchDocumentReference/cbc:ID",
    "BT-17": "cac:OriginatorDocumentReference/cbc:ID",
    "BT-18": "cac:AdditionalDocumentReference#object/cbc:ID",
    "BT-19": "cbc:AccountingCost",
    "BT-20": "cac:PaymentTerms/cbc:Note",
    "BG-1[]/BT-21": "cbc:Note#{0}",
    "BG-1[]/BT-22": "cbc:Note#{0}",
    "BG-2/BT-23": "cbc:ProfileID",
    "BG-2/BT-24": "cbc:CustomizationID",
    "BG-3[]/BT-25": "cac:BillingReference#{0}/cac:InvoiceDocumentReference/cbc:ID",
    "BG-3[]/BT-26": "cac:BillingReference#{0}/cac:InvoiceDocumentReference/cbc:IssueDate",
    "BG-4/BT-27": f"{_SELLER}/cac:PartyLegalEntity/cbc:RegistrationName",
    "BG-4/BT-28": f"{_SELLER}/cac:PartyName/cbc:Name",
    "BG-4/BT-29[]": f"{_SELLER}/cac:PartyIdentification#{{0}}/cbc:ID",
    "BG-4/BT-30": f"{_SELLER}/cac:PartyLegalEntity/cbc:CompanyID",
    "BG-4/BT-31": f"{_SELLER}/cac:PartyTaxScheme#vat/cbc:CompanyID",
    "BG-4/BT-32": f"{_SELLER}/cac:PartyTaxScheme#other/cbc:CompanyID",
    "BG-4/BT-33": f"{_SELLER}/cac:PartyLegalEntity/cbc:CompanyLegalForm",
    "BG-4/BT-34": f"{_SELLER}/cbc:EndpointID",
    **_address("BG-4/BG-5", f"{_SELLER}/cac:PostalAddress", 35, 162),
    "BG-4/BG-6/BT-41": f"{_SELLER}/cac:Contact/cbc:Name",
    "BG-4/BG-6/BT-42": f"{_SELLER}/cac:Contact/cbc:Telephone",
    "BG-4/BG-6/BT-43": f"{_SELLER}/cac:Contact/cbc:ElectronicMail",
    "BG-7/BT-44": f"{_BUYER}/cac:PartyLegalEntity/cbc:RegistrationName",
    "BG-7/BT-45": f"{_BUYER}/cac:PartyName/cbc:Name",
    "BG-7/BT-46": f"{_BUYER}/cac:PartyIdentification/cbc:ID",
    "BG-7/BT-47": f"{_BUYER}/cac:PartyLegalEntity/cbc:CompanyID",
    "BG-7/BT-48": f"{_BUYER}/cac:PartyTaxScheme#vat/cbc:CompanyID",
    "BG-7/BT-49": f"{_BUYER}/cbc:EndpointID",
    **_address("BG-7/BG-8", f"{_BUYER}/cac:PostalAddress", 50, 163),
    "BG-7/BG-9/BT-56": f"{_BUYER}/cac:Contact/cbc:Name",
    "BG-7/BG-9/BT-57": f"{_BUYER}/cac:Contact/cbc:Telephone",
    "BG-7/BG-9/BT-58": f"{_BUYER}/cac:Contact/cbc:ElectronicMail",
    "BG-10/BT-59": "cac:PayeeParty/cac:PartyName/cbc:Name",
    "BG-10/BT-60": "cac:PayeeParty/cac:PartyIdentification/cbc:ID",
    "BG-10/BT-61": "cac:PayeeParty/cac:PartyLegalEntity/cbc:CompanyID",
    "BG-11/BT-62": f"{_AGENT}/cac:PartyName/cbc:Name",
    "BG-11/BT-63": f"{_AGENT}/cac:PartyTaxScheme#vat/cbc:CompanyID",
    **_address("BG-11/BG-12", f"{_AGENT}/cac:PostalAddress", 64, 164),
    "BG-13/BT-70": "cac:Delivery/cac:DeliveryParty/cac:PartyName/cbc:Name",
    "BG-13/BT-71": "cac:Delivery/cac:DeliveryLocation/cbc:ID",
    "BG-13/BT-72": "cac:Delivery/cbc:ActualDeliveryDate",
    "BG-13/BG-14/BT-73": "cac:InvoicePeriod/cbc:StartDate",
    "BG-13/BG-14/BT-74": "cac:InvoicePeriod/cbc:EndDate",
    **_address("BG-13/BG-15", "cac:Delivery/cac:DeliveryLocation/cac:Address", 75, 165),
    "BG-16/BT-81": f"{_MEANS}/cbc:PaymentMeansCode",
    "BG-16/BT-82": f"{_MEANS}/cbc:PaymentMeansCode/@name",
    "BG-16/BT-83": f"{_MEANS}/cbc:PaymentID",
    "BG-16/BG-17[]/BT-84": "cac:PaymentMeans#{0}/cac:PayeeFinancialAccount/cbc:ID",
    "BG-16/BG-17[]/BT-85": "cac:PaymentMeans#{0}/cac:PayeeFinancialAccount/cbc:Name",
    "BG-16/BG-17[]/BT-86": "cac:PaymentMeans#{0}/cac:PayeeFinancialAccount/cac:FinancialInstitutionBranch"
                           "/cbc:ID",
    "BG-16/BG-18/BT-87": f"{_MEANS}/cac:CardAccount/cbc:PrimaryAccountNumberID",
    "BG-16/BG-18/BT-88": f"{_MEANS}/cac:CardAccount/cbc:HolderName",
    "BG-16/BG-19/BT-89": f"{_MEANS}/cac:PaymentMandate/cbc:ID",
    "BG-16/BG-19/BT-90": f"{_SELLER}/cac:PartyIdentification#sepa/cbc:ID",
    "BG-16/BG-19/BT-91": f"{_MEANS}/cac:PaymentMandate/cac:PayerFinancialAccount/cbc:ID",
    **_allowance("BG-20[]", "cac:AllowanceCharge#allowance{0}", 92, with_tax=True),
    **_allowance("BG-21[]", "cac:AllowanceCharge#charge{0}", 99, with_tax=True),
    "BG-22/BT-106": f"{_TOTAL}/cbc:LineExtensionAmount",
    "BG-22/BT-107": f"{_TOTAL}/cbc:AllowanceTotalAmount",
    "BG-22/BT-108": f"{_TOTAL}/cbc:ChargeTotalAmount",
    "BG-22/BT-109": f"{_TOTAL}/cbc:TaxExclusiveAmount",
    "BG-22/BT-110": "cac:TaxTotal#document/cbc:TaxAmount",
    "BG-22/BT-111": "cac:TaxTotal#accounting/cbc:TaxAmount",
    "BG-22/BT-112": f"{_TOTAL}/cbc:TaxInclusiveAmount",
    "BG-22/BT-113": f"{_TOTAL}/cbc:PrepaidAmount",
    "BG-22/BT-114": f"{_TOTAL}/cbc:PayableRoundingAmount",
    "BG-22/BT-115": f"{_TOTAL}/cbc:PayableAmount",
    "BG-23[]/BT-116": f"{_SUBTOTAL}/cbc:TaxableAmount",
    "BG-23[]/BT-117": f"{_SUBTOTAL}/cbc:TaxAmount",
    "BG-23[]/BT-118": f"{_SUBTOTAL}/cac:TaxCategory/cbc:ID",
    "BG-23[]/BT-119": f"{_SUBTOTAL}/cac:TaxCategory/cbc:Percent",
    "BG-23[]/BT-120": f"{_SUBTOTAL}/cac:TaxCategory/cbc:TaxExemptionReason",
    "BG-23[]/BT-121": f"{_SUBTOTAL}/cac:TaxCategory/cbc:TaxExemptionReasonCode",
    "BG-24[]/BT-122": f"{_ATTACHED}/cbc:ID",
    "BG-24[]/BT-123": f"{_ATTACHED}/cbc:DocumentDescription",
    "BG-24[]/BT-124": f"{_ATTACHED}/cac:Attachment/cac:ExternalReference/cbc:URI",
    "BG-24[]/BT-125": f"{_ATTACHED}/cac:Attachment/cbc:EmbeddedDocumentBinaryObject",
    "BG-25[]/BT-126": f"{_LINE}/cbc:ID",
    "BG-25[]/BT-127": f"{_LINE}/cbc:Note",
    "BG-25[]/BT-128": f"{_LINE}/cac:DocumentReference/cbc:ID",
    "BG-25[]/BT-129": f"{_LINE}/cbc:InvoicedQuantity",
    "BG-25[]/BT-130": f"{_LINE}/cbc:InvoicedQuantity/@unitCode",
    "BG-25[]/BT-131": f"{_LINE}/cbc:LineExtensionAmount",
    "BG-25[]/BT-132": f"{_LINE}/cac:OrderLineReference/cbc:LineID",
    "BG-25[]/BT-133": f"{_LINE}/cbc:AccountingCost",
    "BG-25[]/BG-26/BT-134": f"{_LINE}/cac:InvoicePeriod/cbc:StartDate",
    "BG-25[]/BG-26/BT-135": f"{_LINE}/cac:InvoicePeriod/cbc:EndDate",
    **_allowance("BG-25[]/BG-27[]", f"{_LINE}/cac:AllowanceCharge#allowance{{1}}", 136, with_tax=False),
    **_allowance("BG-25[]/BG-28[]", f"{_LINE}/cac:AllowanceCharge#charge{{1}}", 141, with_tax=False),
    "BG-25[]/BG-29/BT-146": f"{_PRICE}/cbc:PriceAmount",
    "BG-25[]/BG-29/BT-147": f"{_PRICE}/cac:AllowanceCharge#allowance/cbc:Amount",
    "BG-25[]/BG-29/BT-148": f"{_PRICE}/cac:AllowanceCharge#allowance/cbc:BaseAmount",
    "BG-25[]/BG-29/BT-149": f"{_PRICE}/cbc:BaseQuantity",
    "BG-25[]/BG-29/BT-150": f"{_PRICE}/cbc:BaseQuantity/@unitCode",
    "BG-25[]/BG-30/BT-151": f"{_ITEM}/cac:ClassifiedTaxCategory/cbc:ID",
    "BG-25[]/BG-30/BT-152": f"{_ITEM}/cac:ClassifiedTaxCategory/cbc:Percent",
    "BG-25[]/BG-31/BT-153": f"{_ITEM}/cbc:Name",
    "BG-25[]/BG-31/BT-154": f"{_ITEM}/cbc:Description",
    "BG-25[]/BG-31/BT-155": f"{_ITEM}/cac:SellersItemIdentification/cbc:ID",
    "BG-25[]/BG-31/BT-156": f"{_ITEM}/cac:BuyersItemIdentification/cbc:ID",
    "BG-25[]/BG-31/BT-157": f"{_ITEM}/cac:StandardItemIdentification/cbc:ID",
    "BG-25[]/BG-31/BT-158[]": f"{_ITEM}/cac:CommodityClassification#{{1}}/cbc:ItemClassificationCode",
    "BG-25[]/BG-31/BT-159": f"{_ITEM}/cac:OriginCountry/cbc:IdentificationCode",
    "BG-25[]/BG-31/BG-32[]/BT-160": f"{_ITEM}/cac:AdditionalItemProperty#{{1}}/cbc:Name",
    "BG-25[]/BG-31/BG-32[]/BT-161": f"{_ITEM}/cac:AdditionalItemProperty#{{1}}/cbc:Value",
}
_CREDIT_NOTE_PLACES = {
    "BT-3": "cbc:CreditNoteTypeCode",
    "BT-9": f"{_MEANS}/cbc:PaymentDueDate",  # a CreditNote has no cbc:DueDate
    "BT-11": "cac:AdditionalDocumentReference#project/cbc:ID",  # nor a cac:ProjectReference
}

# Fixed markers, written when the element is created: element and kind of key -> (child path, text).
_MARKERS = {
    "cac:AllowanceCharge#allowance": ("cbc:ChargeIndicator", "false"),
    "cac:AllowanceCharge#charge": ("cbc:ChargeIndicator", "true"),
    "cac:TaxCategory": ("cac:TaxScheme/cbc:ID", "VAT"),
    "cac:ClassifiedTaxCategory": ("cac:TaxScheme/cbc:ID", "VAT"),
    "cac:PartyTaxScheme#vat": ("cac:TaxScheme/cbc:ID", "VAT"),
    "cac:PartyTaxScheme#other": ("cac:TaxScheme/cbc:ID", "FC"),
    "cac:AdditionalDocumentReference#object": ("cbc:DocumentTypeCode", "130"),
    "cac:AdditionalDocumentReference#project": ("cbc:DocumentTypeCode", "50"),
    "cac:DocumentReference": ("cbc:DocumentTypeCode", "130"),
    "cac:OrderReference": ("cbc:ID", ""),
    "cac:CardAccount": ("cbc:NetworkID", ""),
}

_AMOUNTS = {f"BT-{n}" for n in (92, 93, 99, 100, *range(106, 118), 131, 136, 137, 141, 142, 146, 147, 148)}
_SCHEME = {"scheme": "schemeID"}
_ATTRIBUTES = {  # keys of Finding.attrs that a term can carry -> name of the UBL attribute
    **{f"BT-{n}": _SCHEME for n in (18, 29, 30, 34, 46, 47, 49, 60, 61, 71, 128, 157)},
    **{term: {"currency": "currencyID"} for term in _AMOUNTS},
    "BT-125": {"mime": "mimeCode", "filename": "filename"},
    "BT-158": {"scheme": "listID", "version": "listVersionID"},
}

# --- order of the elements
# As in the official examples in vendor/ (compared in tests/unit/test_ubl.py); no UBL schema is shipped there.
_HEAD = "DocumentCurrencyCode TaxCurrencyCode AccountingCost BuyerReference InvoicePeriod OrderReference " \
        "BillingReference DespatchDocumentReference ReceiptDocumentReference "
_BODY = "AccountingSupplierParty AccountingCustomerParty PayeeParty TaxRepresentativeParty Delivery " \
        "PaymentMeans PaymentTerms AllowanceCharge TaxTotal LegalMonetaryTotal "
_PARTY = "EndpointID PartyIdentification PartyName PostalAddress PartyTaxScheme PartyLegalEntity Contact"
_ADDRESS = "StreetName AdditionalStreetName CityName PostalZone CountrySubentity AddressLine Country"
_REFERENCE = "ID IssueDate DocumentTypeCode DocumentDescription Attachment"
_LINES = "ID Note InvoicedQuantity CreditedQuantity LineExtensionAmount AccountingCost InvoicePeriod " \
         "OrderLineReference DocumentReference AllowanceCharge Item Price"
ORDER: dict[str, list[str]] = {parent: children.split() for parent, children in {
    "Invoice": "CustomizationID ProfileID ID IssueDate DueDate InvoiceTypeCode Note TaxPointDate " + _HEAD
               + "OriginatorDocumentReference ContractDocumentReference AdditionalDocumentReference "
                 "ProjectReference " + _BODY + "InvoiceLine",
    "CreditNote": "CustomizationID ProfileID ID IssueDate TaxPointDate CreditNoteTypeCode Note " + _HEAD
                  + "ContractDocumentReference AdditionalDocumentReference OriginatorDocumentReference "
                  + _BODY + "CreditNoteLine",
    "InvoicePeriod": "StartDate EndDate DescriptionCode",
    "OrderReference": "ID SalesOrderID",
    "InvoiceDocumentReference": _REFERENCE,
    "AdditionalDocumentReference": _REFERENCE,
    "DocumentReference": _REFERENCE,
    "Attachment": "EmbeddedDocumentBinaryObject ExternalReference",
    "Party": _PARTY,
    "PayeeParty": _PARTY,
    "TaxRepresentativeParty": _PARTY,
    "PostalAddress": _ADDRESS,
    "Address": _ADDRESS,
    "PartyTaxScheme": "CompanyID TaxScheme",
    "PartyLegalEntity": "RegistrationName CompanyID CompanyLegalForm",
    "Contact": "Name Telephone ElectronicMail",
    "Delivery": "ActualDeliveryDate DeliveryLocation DeliveryParty",
    "DeliveryLocation": "ID Address",
    "PaymentMeans": "PaymentMeansCode PaymentDueDate PaymentID CardAccount PayeeFinancialAccount "
                    "PaymentMandate",
    "CardAccount": "PrimaryAccountNumberID NetworkID HolderName",
    "PayeeFinancialAccount": "ID Name FinancialInstitutionBranch",
    "PaymentMandate": "ID PayerFinancialAccount",
    "AllowanceCharge": "ChargeIndicator AllowanceChargeReasonCode AllowanceChargeReason "
                       "MultiplierFactorNumeric Amount BaseAmount TaxCategory",
    "TaxCategory": "ID Percent TaxExemptionReasonCode TaxExemptionReason TaxScheme",
    "ClassifiedTaxCategory": "ID Percent TaxScheme",
    "TaxTotal": "TaxAmount TaxSubtotal",
    "TaxSubtotal": "TaxableAmount TaxAmount TaxCategory",
    "LegalMonetaryTotal": "LineExtensionAmount TaxExclusiveAmount TaxInclusiveAmount AllowanceTotalAmount "
                          "ChargeTotalAmount PrepaidAmount PayableRoundingAmount PayableAmount",
    "InvoiceLine": _LINES,
    "CreditNoteLine": _LINES,
    "Item": "Description Name BuyersItemIdentification SellersItemIdentification StandardItemIdentification "
            "OriginCountry CommodityClassification ClassifiedTaxCategory AdditionalItemProperty",
    "AdditionalItemProperty": "Name Value",
    "Price": "PriceAmount BaseQuantity AllowanceCharge",
}.items()}


# --- writing

def to_ubl(inv: MappedInvoice) -> bytes:
    """The invoice as UBL. Raises UblError if a value cannot be written without changing or losing it."""
    findings = sorted((f for f in inv.findings if f.target is not None), key=_sort_key)
    for before, finding in zip(findings, findings[1:], strict=False):
        if before.path == finding.path:
            raise UblError(f"{finding.path}: given twice")
    credit_note = inv.value("BT-3") in CREDIT_NOTE_CODES
    writer = _Writer("CreditNote" if credit_note else "Invoice")
    currency = inv.value("BT-5")
    if inv.value("BG-22/BT-111") is not None and inv.value("BT-6") in (None, currency):
        raise UblError("BG-22/BT-111: only a currency of its own (BT-6) tells it apart from BT-110")
    transfers = sorted({int(f.path.split("[")[1].split("]")[0]) for f in findings
                        if f.path.startswith("BG-16/BG-17[")})
    for finding in findings:
        writer.write(finding, inv.value("BT-6") if finding.term == "BT-111" else currency, transfers)
    writer.repeat_payment_means()
    _sort(writer.root)
    return etree.tostring(writer.root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _sort_key(finding: Finding) -> tuple[bool, list[int], str]:
    """Invoice order; attributes last, because the element they belong to has to be there first."""
    is_attribute = "/@" in PLACES.get(pattern_of(finding.path), "")
    return is_attribute, [int(n) for n in re.findall(r"\d+", finding.path)], finding.path


class _Writer:
    def __init__(self, kind: str) -> None:
        self.credit_note = kind == "CreditNote"
        self.root = etree.Element(f"{{{_URN}{kind}-2}}{kind}", nsmap={None: f"{_URN}{kind}-2", **_NS})
        self.made: dict[tuple[etree._Element, str], etree._Element] = {}

    def write(self, finding: Finding, currency: str | None, transfers: list[int]) -> None:
        path, value = finding.path, finding.target
        pattern = pattern_of(path)
        if pattern not in PLACES or pattern.rsplit("/", 1)[-1].removesuffix("[]") != finding.term:
            raise UblError(f"{path}: no UBL element for {finding.term} at this path")
        if not value or not value.strip():
            raise UblError(f"{path}: the value is empty")
        place = self._place(pattern)
        indexes = [int(n) for n in re.findall(r"\[(\d+)\]", path)]
        if pattern.startswith("BG-16/BG-17[]"):
            indexes = [transfers.index(indexes[0]) + 1]  # the first one shares its element with the code
        element_path, _, attribute = place.format(*indexes).partition("/@")
        if attribute:
            self._write_attribute(element_path, attribute, value, path)
            return
        element = self._element(element_path)
        if finding.term == "BT-21":
            # Notation "#code#text": 01.01_comprehensive_test_ubl.xml (Note), BT-21 and BT-22 in its CII twin.
            if "#" in value:
                raise UblError(f"{path}: a subject code cannot contain #")
            value = f"#{value}#"
        elif finding.term == "BT-22":
            if not element.text and re.match(r"#\w+#", value):
                raise UblError(f"{path}: the text would be read as a subject code")
            value = (element.text or "") + value
        _set(element, None, value, path)
        self._write_attrs(element, finding, currency)

    def _place(self, pattern: str) -> str:
        if not self.credit_note:
            return PLACES[pattern]
        place = _CREDIT_NOTE_PLACES.get(pattern, PLACES[pattern])
        return place.replace("cac:InvoiceLine#", "cac:CreditNoteLine#").replace("Invoiced", "Credited")

    def _element(self, path: str) -> etree._Element:
        """The element at this path; what is missing on the way is created, with its fixed markers."""
        element = self.root
        for step in path.split("/"):
            parent = element
            found = self.made.get((parent, step))
            if found is not None:
                element = found
                continue
            element = self.made[parent, step] = etree.SubElement(parent, _tag(step.split("#")[0]))
            child_path, text = _MARKERS.get(step.rstrip("0123456789"), ("", ""))
            marker = element
            for child in filter(None, child_path.split("/")):
                parent, marker = marker, etree.SubElement(marker, _tag(child))
                self.made[parent, child] = marker
            if text:
                marker.text = text
            if step == "cac:PartyIdentification#sepa":
                identifier = etree.SubElement(element, _tag("cbc:ID"), schemeID="SEPA")
                self.made[element, "cbc:ID"] = identifier
        return element

    def _write_attribute(self, element_path: str, name: str, value: str, path: str) -> None:
        element: etree._Element | None = self.root
        for step in element_path.split("/"):
            element = self.made.get((element, step))
            if element is None:
                raise UblError(f"{path}: the value it belongs to is missing")
        _set(element, name, value, path)

    def _write_attrs(self, element: etree._Element, finding: Finding, currency: str | None) -> None:
        names = _ATTRIBUTES.get(finding.term, {})
        for key, value in finding.attrs.items():
            if key not in names:
                raise UblError(f"{finding.path}: UBL has no place for its {key} {value!r}")
            _set(element, names[key], value, finding.path)
        if finding.term in _AMOUNTS and currency:
            _set(element, "currencyID", currency, finding.path)

    def repeat_payment_means(self) -> None:
        """Rule UBL-SR-47: every cac:PaymentMeans of an invoice carries the same code."""
        means = [element for (_, step), element in self.made.items() if step.startswith("cac:PaymentMeans#")]
        for name in ("cbc:PaymentMeansCode", "cbc:PaymentID"):
            first = self.made.get((means[0], name)) if means else None
            for other in means[1:] if first is not None else []:
                etree.SubElement(other, _tag(name)).text = first.text


def _tag(step: str) -> str:
    prefix, name = step.split(":")
    return f"{{{_NS[prefix]}}}{name}"


def _set(element: etree._Element, attribute: str | None, value: str, path: str) -> None:
    """Set the text or an attribute; never overwrite something different."""
    try:
        if attribute is None:
            element.text = value
        elif element.get(attribute, value) == value:
            element.set(attribute, value)
        else:
            raise UblError(f"{path}: {attribute} is both {element.get(attribute)!r} and {value!r}")
    except ValueError as exc:
        raise UblError(f"{path}: XML cannot hold a control character in the value") from exc


def _sort(element: etree._Element) -> None:
    if len(element) > 1:
        order = ORDER[etree.QName(element).localname]
        element[:] = sorted(element, key=lambda child: order.index(etree.QName(child).localname))
    for child in element:
        _sort(child)
