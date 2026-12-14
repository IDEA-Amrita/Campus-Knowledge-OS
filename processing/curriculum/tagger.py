"""Lightweight curriculum text tagging helpers."""
import re


def detect_units(text: str) -> list[str]:
    return re.findall(r"\b(?:unit|module|chapter)\s+[ivx\d]+\b", text, flags=re.I)
