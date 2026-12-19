"""NF Core v2.0.0 (preserved fixture bytes).

v2 folds letter case in normalize_title and uses a double colon separator in
build_fingerprint. The v1 file stays archived untouched next to this one.
"""
VERSION = "2.0.0"


def normalize_title(text: str) -> str:
    """v2: trim, collapse whitespace and casefold for stable comparisons."""
    return " ".join(str(text).split()).casefold()


def build_fingerprint(title: str, body: str) -> str:
    """v2 fingerprint: <normalized title>::<len(body)>."""
    return normalize_title(title) + "::" + str(len(body))
