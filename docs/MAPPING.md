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
| BT-2 | DTM 137 | formats 102, 203, 204, 101, 2; other formats ambiguous |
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
| BG-4 | NAD SE; SU if there is no SE | both with different names: conflicting |
| BG-7 | NAD BY; IV if there is no BY | BY and IV different: BT-44 follows ruling 11 |
| BT-29/46/60/71 | NAD C082/3039, scheme from 1131 when it is an ICD code, or 3055=9 -> 0088 | |
| BT-27/44 | C080/3036#1; #2 is BT-28/45 (trading name) as in sample 5 | D.01B and D.96A use #2 often as continuation: ruling 10 |
| BT-35/36/162 | C059/3042#1-3 | #4 is appended to #3 with a note |
| BT-37/38/40 | 3164 / 3251 / 3207 | |
| BT-39 | C819/3228, D.96A 3229 | |
| BT-30/47 | RFF GN, XA | |
| BT-31/48/63 | RFF VA | |
| BT-32 | RFF AHP, FC | |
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
