# Path convention
A path names one business term in one place of the invoice: the chain of its groups, then the term.
Findings, reports, tests and `tests/support/ubl_reader.py` all use it.

1. Nested groups are written in full: `BG-4/BG-5/BT-35`, not `BG-5/BT-35`.
2. An index `[n]`, from 1, stands only on groups and terms that may repeat, and there always, also when there is only one:
   `BG-1 BG-3 BG-17 BG-20 BG-21 BG-23 BG-24 BG-25 BG-27 BG-28 BG-32` and `BT-29 BT-158`.
3. The index counts the order in the source file without gaps. It is not the line number: that is `BG-25[n]/BT-126`.
4. Terms without a group stand alone: `BT-1`.

| place | paths |
|---|---|
| document | `BT-1 BT-2 BT-3 BT-5 BT-6 BT-7 BT-8 BT-9 BT-10 BT-11 BT-12 BT-13 BT-14 BT-15 BT-16 BT-17 BT-18 BT-19 BT-20` |
| note | `BG-1[n]/` BT-21, BT-22 |
| process | `BG-2/` BT-23, BT-24 |
| preceding invoice | `BG-3[n]/` BT-25, BT-26 |
| seller | `BG-4/` BT-27, BT-28, `BT-29[n]`, BT-30 to BT-34; `BG-4/BG-5/` BT-35, BT-36, BT-162, BT-37 to BT-40; `BG-4/BG-6/` BT-41 to BT-43 |
| buyer | `BG-7/` BT-44 to BT-49; `BG-7/BG-8/` BT-50, BT-51, BT-163, BT-52 to BT-55; `BG-7/BG-9/` BT-56 to BT-58 |
| payee | `BG-10/` BT-59 to BT-61 |
| tax representative | `BG-11/` BT-62, BT-63; `BG-11/BG-12/` BT-64, BT-65, BT-164, BT-66 to BT-69 |
| delivery | `BG-13/` BT-70 to BT-72; `BG-13/BG-14/` BT-73, BT-74; `BG-13/BG-15/` BT-75, BT-76, BT-165, BT-77 to BT-80 |
| payment | `BG-16/` BT-81 to BT-83; `BG-16/BG-17[n]/` BT-84 to BT-86; `BG-16/BG-18/` BT-87, BT-88; `BG-16/BG-19/` BT-89 to BT-91 |
| allowance, charge | `BG-20[n]/` BT-92 to BT-98; `BG-21[n]/` BT-99 to BT-105 |
| totals | `BG-22/` BT-106 to BT-115 |
| VAT breakdown | `BG-23[n]/` BT-116 to BT-121 |
| documents | `BG-24[n]/` BT-122 to BT-125 |
| line | `BG-25[n]/` BT-126 to BT-133; `BG-25[n]/BG-26/` BT-134, BT-135 |
| line allowance, charge | `BG-25[n]/BG-27[m]/` BT-136 to BT-140; `BG-25[n]/BG-28[m]/` BT-141 to BT-145 |
| price | `BG-25[n]/BG-29/` BT-146 to BT-150 |
| line VAT | `BG-25[n]/BG-30/` BT-151, BT-152 |
| item | `BG-25[n]/BG-31/` BT-153 to BT-157, `BT-158[m]`, BT-159; `BG-25[n]/BG-31/BG-32[m]/` BT-160, BT-161 |

## Attributes
`scheme` (UBL `schemeID`, for BT-158 `listID`), `version` (BT-158), `mime` and `filename` (BT-125).
Units are terms of their own (BT-130, BT-150), not attributes. `currency` is optional on a finding: the currency of
every amount is BT-5, for BT-111 it is BT-6, and the reader raises an error if a UBL amount says otherwise.

## UBL notation to know when comparing
- BT-21 has no element of its own. It stands before the note text: `<cbc:Note>#AAR#text</cbc:Note>`.
- Several `PaymentMeans` are one BG-16 with several BG-17; code and payment reference must be the same in each.
- BT-90 is the `PartyIdentification` with `schemeID="SEPA"` of the seller or payee.
- In a credit note BT-9 is `PaymentMeans/PaymentDueDate` and BT-11 an `AdditionalDocumentReference` of type 50.
- BT-8 has other codes in UBL (3, 35, 432) than in the semantic model; the reader returns the code as written.
