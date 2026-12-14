"""Compare notice text versions with a deterministic content fingerprint."""
import hashlib


def fingerprint(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()
