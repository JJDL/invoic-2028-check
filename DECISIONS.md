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
8. **Ruling**: A byte the declared charset does not define becomes U+FFFD, with a problem naming the byte, its offset and its Windows-1252 reading; that reading is never used as the value. *Why: sample 8 declares UTF-8 but holds 0x92; choosing a charset would be a guess.* *Cost if wrong: files that declare UNOA but contain umlauts need a person or a partner fix.*
9. **Ruling**: Segments that are too many or out of order stay in the innermost open group that knows them; those that fit nowhere go into a group named UNPLACED. Both are listed as problems. *Why: nothing may be dropped, and a stray DTM must not look like an invoice date.* *Cost if wrong: a value read from a badly ordered file; the problem names the segment.*
10. **Ruling**: Further corrections to the directory source: MEA C502 in D.01B and D.14B, COM C076 (three times) in D.14B. *Why: the CEN schema INVOIC_D14B_ISO20625.xsd; for MEA also D.96A and the unused 6155 code list.* *Cost: none known; COM in D.01B is left as it is because nothing here proves it, and a second C076 there is reported as unknown_element.*
