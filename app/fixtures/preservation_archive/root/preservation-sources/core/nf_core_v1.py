"""NF Core v1.0.0 (preserved fixture bytes).

A tiny dependency-free core module kept as a real source file so the long-term
preservation archive can freeze its exact bytes.
"""
VERSION = "1.0.0"


def normalize_title(text: str) -> str:
    """v1: trim and collapse whitespace; does not touch letter case."""
    return " ".join(str(text).split())


def build_fingerprint(title: str, body: str) -> str:
    """v1 fingerprint: <normalized title>|<len(body)>."""
    return normalize_title(title) + "|" + str(len(body))
