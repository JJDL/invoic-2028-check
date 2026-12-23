"""M1-02: name and address of the seller in D.01B (BT-27 to BT-29, BT-35 to BT-40, BT-162).

The cases shared with the buyer are in tests/support/d01b_cases.py. NAD: segments.xml:1346-1380 below
vendor/edifact-mapping/src/Mapping/D01B; SE, SU, II: codes.xml:3317, 3327, 3193.
Catches: a name part taken for a trading name, a party taken from the wrong NAD, a lost address part.
"""

from tests.support.d01b_cases import (
    AMB,
    CONF,
    MISS,
    NAME,
    NE,
    NP,
    OK,
    ONE,
    SE,
    SELLER,
    SELLER_END,
    SELLER_GROUP,
    STREET,
    Case,
    absent,
    after,
    at,
    edit,
    params,
    party_cases,
    run,
)

KEY = SE.key
OTHER = SE.nad(code="SU", id="", name="Erfundene Lieferanten AG")


@params(party_cases(SE))
def test_seller(case):
    run(case)


@params([
    # MAPPING.md, BG-4: SU if there is no SE
    Case("SU alone", edit((SELLER, SE.nad(code="SU"))),
         {**SE.keys(name=at(SE.name, ONE, (11, NAME + "1")), street=at(SE.street, ONE, (11, STREET + "1")),
                    zip=at(SE.zip, ONE, (11, "3251")), id=at(SE.gln, ONE, (11, "C082/3039#1"))),
          "BG-4/BT-31": at("DE000012342", ONE, (13, "C506/1154#1"))}, {KEY: OK, "seller_tax_id": OK}, OK),
    # MAPPING.md, BG-4: both with different names are conflicting
    Case("SE and another SU", edit(after(SELLER_END, OTHER + "\n")),
         SE.keys(name=at(None, CONF, (11, NAME + "1", SE.name),
                         (18, NAME + "1", "Erfundene Lieferanten AG"))),
         {KEY: NE}, NE),
    Case("SE and the same SU", edit(after(SELLER_END, SE.nad(code="SU") + "\n")),
         SE.keys(name=at(SE.name, ONE), street=at(SE.street, ONE)), {KEY: OK}, OK),
    # ruling 65
    Case("II alone", edit((SELLER, SE.nad(code="II"))),
         SE.keys(name=at(None, AMB, (11, NAME + "1", SE.name))), {KEY: NP, "seller_tax_id": NP}, NP),
    Case("SE and II", edit(after(SELLER_END, SE.nad(code="II", id="", name="Abrechnung Muster AG") + "\n")),
         SE.keys(name=at(SE.name, ONE, (11, NAME + "1"))), {KEY: OK}, OK, warned=(18,)),
    Case("none", edit((SELLER_GROUP, "")), SE.keys(name=absent(MISS)), {KEY: NE, "seller_tax_id": NE}, NE),
])
def test_which_party_is_the_seller(case):
    run(case)
