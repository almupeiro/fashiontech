"""Checks that compare an agent's free-text answer with facts computed by hand-written SQL.

They only check what can be checked without ambiguity: numbers next to names, and links.
Whether the answer reads well is left to a human.
"""
import re

LINK_RE = re.compile(r"https?://[^\s)\]>|\"'`]+")


def extract_links(text: str) -> set[str]:
    return {link.rstrip(".,;:") for link in LINK_RE.findall(text or "")}


def name_with_number(answer: str, name: str, number: int) -> bool:
    """True if `name` and `number` appear on the same line, number after the name.

    Works for table rows ("| Nike | 10 |") and sentences ("Nike appeared in 3 sources").
    """
    pattern = re.compile(
        # The number must stand alone: not part of 10, 1.5 or 1,200.
        rf"{re.escape(name)}[^\n]{{0,80}}?(?<![\d.,]){number}(?!\d|[.,]\d)", re.IGNORECASE
    )
    return bool(pattern.search(answer or ""))


def check_pairs(answer: str, expected: list[tuple[str, int]]) -> tuple[bool, str]:
    """Every (name, number) pair must appear in the answer."""
    missing = [f"{n}={v}" for n, v in expected if not name_with_number(answer, n, v)]
    if missing:
        return False, "missing or wrong: " + ", ".join(missing)
    return True, f"all {len(expected)} values found"


def check_links(answer: str, expected: set[str], known: set[str], min_recall: float) -> tuple[bool, str]:
    """No invented links, and at least min_recall of the expected links cited."""
    cited = extract_links(answer)
    invented = cited - known
    found = cited & expected
    recall = len(found) / len(expected) if expected else 1.0
    detail = f"cited {len(cited)}, expected {len(expected)}, recall {recall:.0%}, invented {len(invented)}"
    if invented:
        detail += " -> " + ", ".join(sorted(invented)[:3])
    return (not invented and recall >= min_recall), detail
