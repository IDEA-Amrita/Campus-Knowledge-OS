"""Basic question topic tagging seam for subsequent classifier integration."""
import re


def extract_unit_hint(text: str) -> int | None:
    match = re.search(r"\bunit\s+(\d+)\b", text, re.I)
    return int(match.group(1)) if match else None
