"""Invented invoices built by hand, without parser or mapper."""
from invoic_check.model import Finding, MappedInvoice, Source, Status

BASE = {
    "BT-1": "R-1", "BT-2": "2027-03-01", "BT-3": "380", "BT-5": "EUR",
    "BG-4/BT-27": "Muster GmbH", "BG-4/BT-31": "DE123456789", "BG-4/BG-5/BT-35": "Weg 1",
    "BG-4/BG-5/BT-37": "Bonn", "BG-4/BG-5/BT-38": "53111", "BG-4/BG-5/BT-40": "DE",
    "BG-7/BT-44": "Beispiel AG", "BG-7/BG-8/BT-50": "Allee 2", "BG-7/BG-8/BT-52": "Ulm",
    "BG-7/BG-8/BT-53": "89073", "BG-7/BG-8/BT-55": "DE", "BG-13/BT-72": "2027-02-27",
    "BG-22/BT-106": "300.00", "BG-22/BT-109": "300.00", "BG-22/BT-110": "45.00", "BG-22/BT-112": "345.00",
    "BG-23[1]/BT-116": "200.00", "BG-23[1]/BT-117": "38.00", "BG-23[1]/BT-118": "S", "BG-23[1]/BT-119": "19",
    "BG-23[2]/BT-116": "100.00", "BG-23[2]/BT-117": "7.00", "BG-23[2]/BT-118": "S", "BG-23[2]/BT-119": "7",
    "BG-25[1]/BT-126": "1", "BG-25[1]/BT-129": "2", "BG-25[1]/BT-130": "H87", "BG-25[1]/BT-131": "200.00",
    "BG-25[1]/BG-30/BT-151": "S", "BG-25[1]/BG-30/BT-152": "19", "BG-25[1]/BG-31/BT-153": "Schraube",
    "BG-25[2]/BT-126": "2", "BG-25[2]/BT-129": "5", "BG-25[2]/BT-130": "KGM", "BG-25[2]/BT-131": "100.00",
    "BG-25[2]/BG-30/BT-151": "S", "BG-25[2]/BG-30/BT-152": "7.0", "BG-25[2]/BG-31/BT-153": "Mehl",
}
ONE_RATE = {
    **{k: v for k, v in BASE.items() if not k.startswith(("BG-25[2]", "BG-23"))},
    "BG-22/BT-106": "200.00",
    "BG-22/BT-109": "200.00",
    "BG-22/BT-110": "38.00",
    "BG-22/BT-112": "238.00",
}


def finding(path, value):
    """value: text, a Status, or (Status, raw text)."""
    term = path.rsplit("/", 1)[-1].split("[")[0]
    status, raw = value if isinstance(value, tuple) else (value, "?")
    if isinstance(status, Status):
        return Finding(term, path, status, None, [Source(9, "FTX", "", "C108/4440#1", raw)], note="see file")
    return Finding(term, path, Status.ONE_TO_ONE, value, [Source(7, "NAD", "SG2[1]", "C080/3036#1", value)])


def invoice(changes=None, base=BASE, drop=()):
    """base with changes; None removes a value, drop removes groups."""
    values = {
        k: v
        for k, v in {**base, **(changes or {})}.items()
        if v is not None and not k.startswith(tuple(drop))
    }
    return MappedInvoice("1", "D01B", [finding(path, value) for path, value in values.items()])
