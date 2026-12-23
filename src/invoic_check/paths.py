"""Where the fetched third-party sources live (they are never copied into this repository)."""
import os
from pathlib import Path


def vendor_dir() -> Path:
    env = os.environ.get("INVOIC_VENDOR")
    root = Path(env) if env else Path(__file__).resolve().parents[2] / "vendor"
    if not root.is_dir():
        raise FileNotFoundError(f"{root} not found: run scripts/fetch_vendor.sh or set INVOIC_VENDOR")
    return root
