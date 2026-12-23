# Which VAT details must be extractable, and how the tool decides
Technical evidence, not tax advice. Spec for `legal.py`, `wording.py` and `verdict.py`.

## Sources
| Short | Source | How read |
|---|---|---|
| L24 | Finance ministry letter 15 Oct 2024, III C 2 - S 7287-a/23/10001 :007, BStBl I p. 1320 | full PDF (lstn.niedersachsen.de/download/214737) |
| L25 | Finance ministry letter 15 Oct 2025, BStBl I p. 1806 | only through L26 paras 10, 22 and secondary reports; the ministry's site refuses access |
| L26 | Finance ministry letter 15 Oct 2026, III C 5 - S 7287-a/00019/021/017 | full PDF (zdh.de) |
| K | KoSIT/FeRD, "Empfehlungen zu Pflichtangaben in einer E-Rechnung, Teil I", 25 July 2025 | full PDF (xeinkauf.de); quotes the law and assigns business terms. L26 para 8 recommends it |
| V | UStDV §§ 31, 33, 34, 34a | gesetze-im-internet.de |
| U | UStG § 14 | dejure.org (state of 1 Jan 2025); §§ 14(4), 14a quoted in K |

Key passages: L24 para 33 (an agreed format such as EDIFACT stays usable after the transition if it allows correct and complete
extraction into EN 16931 or an interoperable format); para 34 (information loss: content or meaning changes or is no longer
recognisable); para 35 (all mandatory details must be in the structured part; a link is not enough); para 65 (EDI transition ends with 2027).
L26 paras 22, 23: a business rule failure matters for VAT only where it concerns a mandatory detail.

## Checks
Contribution: pass = extractable, NE = not_extractable, NP = needs_person.
General: any term used is missing or conflicting: NE; ambiguous or free_text_only: NP.

| key | law | terms (K) | applies | special rules |
|---|---|---|---|---|
| seller_name_address | § 14(4) no. 1 | BT-27; BT-35/36/162, 37, 38, 40 | always | party only as GLN or other number: NP. Street, city or post code missing: NE. Only the country missing: NP |
| buyer_name_address | § 14(4) no. 1 | BT-44; BT-50/51/163, 52, 53, 55 | always | as above |
| seller_tax_id | § 14(4) no. 2 | BT-31 or BT-32 | always | BT-30 (company register) does not count. A number whose kind is not coded: NP. No number, but a text holds one: NP (rulings 53, 84); a number the text calls the customer's does not count |
| issue_date | § 14(4) no. 3 | BT-2 | always | not found, but a text holds the invoice date: NP (rulings 76, 84) |
| invoice_number | § 14(4) no. 4 | BT-1 | always | not found, but a text holds an invoice number: NP (rulings 76, 84) |
| quantity_description | § 14(4) no. 5 | per line BT-129, BT-130, BT-153 | always | no line at all: NE. Quantity without unit: BT-130 is ambiguous. Only an article number as description: NP |
| supply_date | § 14(4) no. 6 | BT-72, or BT-73+74, or BT-134+135 on every line | not for prepayment invoices (386) | despatch date only: ambiguous. Dates on only some lines: NE. No date, but a text holds one: NP (rulings 53, 84). A period that ends before it starts is conflicting: NE (ruling 77). A date in a clause about payment does not count (ruling 105) |
| receipt_date | § 14(4) no. 6 with (5) | BT-7 | 386 with a stated receipt date | |
| cash_accounting | § 14(4) no. 6a | BT-22 (also BT-7/8) | from 1 Jan 2028, if the partner profile or the file says the supplier taxes on receipts | a text that only touches the topic: NP. BT-8 = 432 without a clear note: NP (ruling 78). Otherwise not_applicable, and the report says the file cannot show this |
| net_per_rate | § 14(4) no. 7 | BT-116 with BT-118/119 per rate or exemption | always | several rates and no breakdown: NE. One rate, also if only the lines state it: the invoice net total is the breakdown (ruling 88). BT-5 not found or unclear: NP, conflicting: NE (ruling 74). An unclear tax category: NP, a missing one beside a rate: pass (ruling 89). An unclear or conflicting BT-106, 107, 108, 109, 112, BT-131, 92 or 99: NP (ruling 90), but NE if a conflicting BT-109 is the only net amount |
| agreed_reductions | § 14(4) no. 7 | BT-92/97, BT-136/139, BT-20, BT-22 | if the file contains an allowance, discount terms (also unclear ones, ruling 50) or a reduction note | only the amount decides; a missing reason (BT-97, BT-139) does not (ruling 54) |
| rate_and_tax | § 14(4) no. 8 | BT-119, BT-117, BT-110 | taxed supplies | stated tax against net x rate: see ruling 12. BT-110 against the sum of BT-117: NE (ruling 56). BT-110 not found beside a complete breakdown: pass (ruling 89). BT-5 as for net_per_rate |
| exemption_note | § 14(4) no. 8 | BT-120 or BT-121, or BT-22 | every part with rate 0, except categories AE and B | see "Free text". Category Z without a note: NP (ruling 42). A clear exemption text on a fully taxed invoice: a warning only (ruling 92) |
| retention_note | § 14(4) no. 9 | BT-22 | cannot be seen from the file | not_applicable, said in the report |
| self_billing | § 14(4) no. 10 | BT-3 = 389 (or 261), BT-22 | invoice type 389 or 261, or the word "Gutschrift" on another type | only a word (Gutschrift and its compounds, Selbstfakturierung, self-billed), no code: NP. "Gutschrift" is no such word on type 381, in an item name, or in a sentence that names a return or a future credit and holds no unknown word (rulings 85, 102). The document name (BGM 1000) counts like a text |
| reverse_charge | § 14a(1), (5) | BT-120/121 | category AE or B, or a reverse-charge text | neither text nor code: NE. A text on a taxed supply, or one that is not clear: NP |
| intra_eu_supply | § 14a(3) | BT-120/121, BT-31, BT-48 | category K, or a text saying so, or an untaxed supply whose buyer or delivery country is another EU state while BT-48 is not found | the last case: NP whatever the texts say (ruling 52). Text not clear: a missing VAT ID is NP, else NE |
| margin_travel | § 14a(6) | BT-22 | text present | not clear, or the invoice shows tax: NP (ruling 96) |
| triangular | § 14a(7) | BT-22, BT-31, BT-48 | text present | not clear, or it does not say that the last buyer owes the tax: NP |

## Term names read in K
The vendor files do not name these next to their number; the KoSIT/FeRD table does.

- BT-28 Seller trading name
- BT-35 Seller address line 1
- BT-36 Seller address line 2
- BT-162 Seller address line 3
- BT-39 Seller country subdivision
- BT-45 Buyer trading name
- BT-50 Buyer address line 1
- BT-51 Buyer address line 2
- BT-163 Buyer address line 3
- BT-54 Buyer country subdivision
- BG-1 INVOICE NOTE
- BG-7 BUYER
- BG-13 DELIVERY INFORMATION
- BG-22 DOCUMENT TOTALS
- BG-29 PRICE DETAILS
- BG-31 ITEM INFORMATION

## Free text (ruling 49)
Read in BT-20, BT-22, BT-127, BT-120 and BT-121. A text never switches a check off.

- Clear: the whole text consists of known statements, fitting paragraphs of the UStG and neutral words
  (`_STATEMENT`, `_PARAGRAPHS`, `_NEUTRAL` in `wording.py`). It passes. One other word, such as a negation, a condition, a
  position number or another subject, makes it a hint.
- Hint: a word of the topic occurs (`HINTS`). NP.
- Neither: the text says nothing about the topic. A required note is then not found: NE.
- A text in the coded place for the reason (BT-120, from FTX+AGM) needs no known statement, because the code says what it is.
  It must name an exemption, the law or a subject of § 4 UStG (`_EXEMPTION`), and be free of negations, conditions, doubts, tax rates and references to other documents, else
  NP (rulings 81, 105). BT-121 must be a VATEX code.
- One part of the invoice, one note. If the file has category AE, B, K or G, the reason of that category covers only its part.
  One header note for several other untaxed parts: NP, and so is one reason that the mapping copied to all parts.
  Notes in the lines count only if every line of the part has one.
- All notes of one level (header, one line, one part of the breakdown) are read together (ruling 82). If one ends in the
  middle of a sentence, negates or limits something, takes a note back, or speaks about tax without being clear, no note of the
  level is clear: NP. A clause on an everyday subject (`_EVERYDAY`) is no limit, unless it speaks about a note (ruling 103).

## Details that stand only in a text (rulings 53, 76, 84)
Read for BT-1, BT-2, BT-72, BT-31, BT-32 and BT-48. The text must hold a value of the right kind for the right party. The
detail is then free_text_only, NP, and shows that text as its source. A name, an address, a quantity or an amount that
stands only in a text is not recognised: it stays missing, NE.

## Extra checks (ruling 51)
Listed only when they fail; both are NP.

| key | when |
|---|---|
| file_complete | UNT, UNE or UNZ is missing or has a wrong count, an attachment is shorter or longer than announced (ruling 83), the file is cut off, or a part of it could not be read or stands outside a message |
| invoice_written | the EN 16931 invoice (UBL) could not be written |
