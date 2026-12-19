"""NF Core v2.1.0 (preserved fixture bytes).

v2.1 keeps the v2 normalization and prefixes the fingerprint with "nf2:".
This file is appended as its own archive pack in the V7-51 fixture.
"""
VERSION = "2.1.0"


def normalize_title(text: str) -> str:
    """v2.1: trim, collapse whitespace and casefold."""
    return " ".join(str(text).split()).casefold()


def build_fingerprint(title: str, body: str) -> str:
    """v2.1 fingerprint: nf2:<normalized title>::<len(body)>."""
    return "nf2:" + normalize_title(title) + "::" + str(len(body))
