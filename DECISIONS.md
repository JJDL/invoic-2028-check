# Decisions
Format: **Ruling**: decision. *Why.* *Cost if wrong.*

## Verdict rules (from the project brief, fixed)
one_to_one and different_form pass. An absent alternative or a condition that does not apply is not_applicable.
A required detail missing or conflicting: not_extractable. Ambiguous, free_text_only, or a party given only by GLN: needs_person.
A coded FTX note whose target is itself a text field is different_form. If both occur, not_extractable wins.
The EN 16931 rule result is reported separately and never changes the verdict through a term VAT law does not require.

## Rulings
1. **Ruling**: The session lead runs on Opus, not Fable as the brief assumes; mapper, reviewer and verdict-challenger use Fable. *Why: that is the configured session model.* *Cost if wrong: planning decisions deserve one extra Fable review.*
2. **Ruling**: The EDIFACT directories are read from `vendor/` at run time, never copied. *Why: LGPL-3.0 and the brief.* *Cost: the tool needs the fetch script once.*
3. **Ruling**: Elements are addressed by data element number and occurrence, not by position. *Why: D.96A, D.01B and D.14B put the same element in different places (BGM 1004 is C106/1004 from D.01B on, but stands alone in D.96A).* *Cost: small; a wrong directory entry shifts values, so known faults are corrected in one list.*
4. **Ruling**: The directory source has faults that we correct in code with a reason: NAD C819 in D.01B lists only 3055 (D.14B: 3229, 1131, 3055, 3228); LIN C829 lists only 1082 in D.01B and D.14B (D.96A: 5495, 1082). *Why: the neighbouring directories show the full composite.* *Cost: a wrong region or sub-line number, both visible in the report.*
5. **Ruling**: A date in format 102 written as ISO is different_form; a number whose text is unchanged is one_to_one. *Why: status must be mechanical, not a matter of taste.* *Cost: none for the verdict, both pass.*
6. **Ruling**: Where the UBL twin differs from the EDIFACT sample, the difference is listed with both exact values and a reason; nothing is tolerated silently. *Why: the twins contain real differences (sample 1: H87 against EA, "PKAAS", a second bank account; sample 4: another e-mail).* *Cost: a mapping error could be explained away, so the reviewer checks each entry against the raw file.*
7. **Ruling**: Reverse charge cannot rest on tax category AE before D.14B, because the D.96A and D.01B code lists do not contain it. *Why: checked in codes.xml.* *Cost: AE in a D.01B file gives different_form with a warning, not a silent pass.*
8. **Ruling**: The legal list follows the KoSIT/FeRD table of 25 July 2025. *Why: the finance ministry recommends it (letter of 15 Oct 2026, para 8), and it quotes § 14(4) nos. 1-10 with no. 6a and § 14a.* *Cost: a later version may move a term; the table is data in one place.*
9. **Ruling**: MOA 77 counts as the gross total (BT-112) and MOA 125 without a TAX group as the net total (BT-109) in D.96A and D.01B, because codes 388 and 389 do not exist in D.96A; MOA 9 is the amount due. Totals must agree, or the term is conflicting. *Why: code definitions in codes.xml.* *Cost: a partner using 77 for net shows up as conflicting, not as a wrong value.*
10. **Ruling**: The second name part (3036#2) is the trading name (BT-28/45) in D.14B as in the official sample 5. In D.01B and D.96A it is joined to the name as different_form, since the directory gives it no meaning of its own. *Why: joining loses nothing; calling it a trading name would add meaning.* *Cost: a trading name inside the name; content is kept.*
11. **Ruling**: If BY and IV name different parties, the buyer is ambiguous (needs_person). *Why: only the contract shows who received the supply; the invoicee may be a head office or a payer.* *Cost: more manual checks for groups with central billing; a partner profile can settle it.*
12. **Ruling**: Stated tax against net x rate, commercially rounded: up to 0.02 difference passes; above that but inside the tolerance of the official rule is ambiguous; beyond it is conflicting. *Why: tax must be exact to the cent (letter of 15 Oct 2026, para 17), but line-wise rounding causes cent differences.* *Cost: the 0.02 threshold is ours; it is one constant.*
13. **Ruling**: BT-130 is ambiguous when a quantity has no unit; no default "piece". *Why: the unit is part of the quantity's meaning.* *Cost: needs_person for partners who omit it; one profile entry settles it.*
14. **Ruling**: Self-billing passes on type code 389 or 261 alone; the text "Gutschrift" is optional. *Why: the KoSIT/FeRD table gives BT-3 = 389 as the carrier and the note as additional text.* *Cost: if an auditor insists on the word, add it to the check.*
