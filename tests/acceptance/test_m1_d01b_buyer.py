"""M1-03: name and address of the buyer in D.01B (BT-44 to BT-46, BT-50 to BT-55, BT-163).

The cases shared with the seller are in tests/support/d01b_cases.py. BY, IV, DP: codes.xml:2957, 3205, 3069
below vendor/edifact-mapping/src/Mapping/D01B. Catches: a wrong party taken for the buyer, a lost address
part.
"""

from tests.support.d01b_cases import (
    AMB,
    BUYER,
    BUYER_VA,
    BY,
    MISS,
    NAME,
    NE,
    NP,
    OK,
    ONE,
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

KEY = BY.key


@params(party_cases(BY))
def test_buyer(case):
    run(case)


@params([
    # MAPPING.md, BG-7: IV if there is no BY
    Case("IV alone", edit((BUYER, BY.nad(code="IV"))),
         {**BY.keys(name=at(BY.name, ONE, (18, NAME + "1")), street=at(BY.street, ONE, (18, STREET + "1")),
                    id=at(BY.gln, ONE, (18, "C082/3039#1"))),
          "BG-7/BT-48": at("DE000056787", ONE, (19, "C506/1154#1"))}, {KEY: OK}, OK),
    # ruling 11
    Case("BY and another IV",
         edit(after(BUYER_VA, BY.nad(code="IV", id="", name="Phantasie Holding AG") + "\n")),
         BY.keys(name=at(None, AMB, (18, NAME + "1", BY.name), (20, NAME + "1", "Phantasie Holding AG"))),
         {KEY: NP}, NP),
    Case("BY and the same IV", edit(after(BUYER_VA, BY.nad(code="IV") + "\n")),
         BY.keys(name=at(BY.name, ONE), street=at(BY.street, ONE)), {KEY: OK}, OK),
    # the delivery party (NAD+DP, now segment 18) is not the buyer
    Case("only a delivery party", edit((BUYER + "\n" + BUYER_VA, "")),
         {**BY.keys(name=absent(MISS)), "BG-13/BT-70": at("Beispielhaus Lager Süd", ONE, (18, NAME + "1"))},
         {KEY: NE}, NE),
    Case("foreign buyer", edit((BUYER, BY.nad(country="FR"))), BY.keys(country=at("FR", ONE, (18, "3207"))),
         {KEY: OK}, OK),
])
def test_which_party_is_the_buyer(case):
    run(case)
