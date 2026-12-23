# Mapping decisions
Basis for D.14B: the official bindings in vendor/en16931/edifact/schematron/EDIFACT and the nine sample pairs. Code meanings: vendor/edifact-mapping codes.xml.
Group numbers are directory-specific; the engine uses roles:

| role | D.96A | D.01B | D.14B |
|---|---|---|---|
| reference (header) | SG1 | SG1 | SG1 |
| party / its references / contacts | SG2 / SG3 / SG5 | SG2 / SG3 / SG5 | SG2 / SG3 / SG5 |
| currency | SG7 | SG7 | SG7 |
| payment terms | SG8 PAT | SG8 PAT | SG8 PYT |
| allowance or charge / percent / amount / tax | SG15 / SG18 / SG19 / SG21 | SG16 / SG19 / SG20 / SG22 | same as D.01B |
| line | SG25 | SG26 | SG27 |
| line amount / price / reference / tax | SG26 / SG28 / SG29 / SG33 | SG27 / SG29 / SG30 / SG34 | SG28 / SG30 / SG31 / SG35 |
| line allowance or charge / percent / amount | SG38 / SG40 / SG41 | SG39 / SG41 / SG42 | SG40 / SG42 / SG43 |
| totals / tax summary | SG48 / SG50 | SG50 / SG52 | SG52 / SG54 |

## Terms needed for M0
| term | source | notes |
|---|---|---|
| BT-1 | BGM C106/1004, D.96A 1004 | |
| BT-2 | DTM 137 | every format that names a day, see below; DTM 3 alone is ambiguous |
| BT-3 | BGM C002/1001 | same code list (UNTDID 1001) |
| BT-5 | CUX 6347=2, 6345 | |
| BT-6 | CUX 6347=6 only with a second tax total | sample 5 |
| BT-9 | payment terms group DTM 13 (also 140) | |
| BT-10 | open for the mapper | |
| BT-13 / BT-14 / BT-12 / BT-16 / BT-15 / BT-17 / BT-11 | RFF ON / VN / CT / AAK / ALO / GC / AEP | |
| BG-1: BT-21, BT-22 | FTX header 4451, C108/4440#1-5 joined | not DOC (BT-23/24), not AAB (BT-20), not AGM (BT-120) |
| BT-23, BT-24 | FTX DOC C107/4441, C108/4440 | BT-24 absent: "urn:cen.eu:en16931:2017", added_by_tool |
| BT-20 | FTX AAB | |
| BT-25, BT-26 | RFF OI (also IV when the type is a credit note or correction), DTM 384 or 171 | |
| BG-4 | NAD SE; SU if there is no SE; II alone is ambiguous | SE and SU with different names: conflicting |
| BG-7 | NAD BY; IV if there is no BY | BY and IV different: BT-44 follows ruling 11 |
| BT-29/46/60/71 | NAD C082/3039, scheme from 1131 when it is an ICD code, or 3055=9 -> 0088 | |
| BT-27/44 | C080/3036#1; #2 is BT-28/45 (trading name) as in sample 5 | D.01B and D.96A use #2 often as continuation: ruling 10 |
| BT-35/36/162 | C059/3042#1-3 | #4 is appended to #3 with a note |
| BT-37/38/40 | 3164 / 3251 / 3207 | |
| BT-39 | C819/3228; C819/3229, D.96A 3229 | a code (3229) is different_form |
| BT-30/47/61 | RFF XA, else GN | see below |
| BT-31/48/63 | RFF VA | |
| BT-32 | RFF AHP, FC | neither VA nor these: a number with ZZZ or no qualifier is ambiguous on BT-31 and BT-32 |
| BT-41/42/43 | CTA C056/3412, COM TE, EM | |
| BG-13 | NAD DP, DTM 35 | |
| BT-73/74 | DTM 167/168, 263 in format 718, 194/206 | |
| BT-81, BT-83, BT-84, BT-85, BT-86 | PAI C534/4461; RFF PQ; FII RB C078/3194, 3192, C088/3433 | equal FII segments are one account |
| BT-106, 107, 108, 109, 110, 112, 113, 114, 115 | MOA 79, 260, 259, 389, 176, 388, 113, 366, 9 | before D.14B also 125 (total net) and 77 or 86 (total gross): see ruling 9 |
| BG-23 | summary TAX 7 VAT: 5305 = BT-118, C243/5278 = BT-119, MOA 125 = BT-116, 124 = BT-117 | |
| BT-126 | LIN 1082 | |
| BT-153, BT-154 | IMD F C273/7008#1+#2; IMD A | |
| BT-155, BT-156, BT-157 | PIA 5 SA; IN or BP; LIN C212 7143 SRV or EN (scheme 0160) | |
| BT-129, BT-130 | QTY 47 6060, 6411 | |
| BT-131 | MOA 203 | |
| BT-146, 147, 148, 149, 150 | PRI AAA 5118; MOA 509; PRI AAB; 5284; 6411 | |
| BT-151, BT-152 | line TAX 7 VAT 5305, 5278 | |
| BT-134/135 | line DTM 167/168 | |

## Header, parties and dates in D.01B (M1-01 to M1-05)
Lines refer to `D01B/codes.xml` in vendor/edifact-mapping/src/Mapping unless another file is named. "Ruling" is
a number in DECISIONS.md.

| term | reading | source |
|---|---|---|
| BT-1, BT-3 | an identical BGM directly after its twin counts once; another content is conflicting | rulings 45, 80 |
| BT-3 | a code that only D.14B lists: different_form with a warning; one that no list has: ambiguous | list 1001 from line 3; rulings 58, 60 |
| BT-3, BT-5 | `missing` when absent. CUX 6347 = 3 and 6 are no invoice currency | 8436 to 8440; ruling 74 |
| dates | 2379 = 2, 3, 4, 5, 101, 102, 105, 201 to 205, 301 to 304; time and zone left out, YY read as 20YY. 103 and every week, month or time format: ambiguous | from 2763; rulings 34, 75 |
| BT-2 | DTM 3 with a date is only a possible issue date, and only without DTM 137 | 1887, 2011; ruling 77 |
| BT-8 | DTM 3, 35 or 432 without a date: different_form with a warning; RFF CAX is not read | EN16931-EDIFACT-syntax.sch:30, 36; 1439; rulings 60, 78 |
| BG-4 | NAD II alone: every value ambiguous; beside SE or SU: warning | 3193; ruling 65 |
| BT-40, 55, 69, 80, 159 | a value outside ISO 3166-1: ambiguous. The list includes XI and 1A | BR-CL-14 in EN16931-UBL-codes.sch:76; ruling 83 |
| BT-30, 47, 61 | XA before GN, a different GN is a warning; GN alone is a convention of D.14B: different_form with a warning | 1609, 1499; EN16931-EDIFACT-model.sch:121; rulings 60, 79 |
| BT-31, BT-32 | RFF ZZZ or without a qualifier, if there is no VA, AHP or FC | 1612; ruling 60 |
| BT-72 | DTM 35. If it and every period are missing, these are ambiguous candidates: DTM 1, 11, 17, 50, and DTM 171 under RFF DQ or AAK | 1909; 1885, 1895, 1901, 1924, 2045, 1471, 863; rulings 62, 77 |
| BT-73/74, BT-134/135 | one end without the other: the other is missing; an end before the start: both conflicting | 2041, 2042, 2068, 2080, 2137; ruling 77 |
| BT-134/135 | a line date (DTM 35) that differs from the header date, or lies outside the header period: warning | backlog M1-27 |
| all codes and numbers | a tab makes them ambiguous; in names, streets, places and free text it does not | backlog M1-27 |
