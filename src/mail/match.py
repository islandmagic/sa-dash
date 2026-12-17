"""Match county releases that arrive by email and also appear on kauai.gov.

NR numbers ("NR 12-16-26") are dates, not unique ids: the county reuses one for
every release sent that day. A match therefore needs the same date and a similar
title. When in doubt the two stay separate; a duplicate is harmless, a hidden
alert is not.
"""

from __future__ import annotations

import datetime as dt
import difflib
import re
import unicodedata

HST = dt.timezone(dt.timedelta(hours=-10))

MIN_OVERLAP = 0.8
MIN_RATIO = 0.6

_NR_DATE_RE = re.compile(r"(?<![\d-])(\d{2})-(\d{2})-(\d{4}|\d{2})(?![\d-])")
_NR_LINE_RE = re.compile(
    r"(?:DOW\s+)?NR\s+(\d{2}-\d{2}-(?:\d{4}|\d{2}))\s*\((.+)\)\s*$", re.I | re.S
)
_PREFIX_RE = re.compile(
    r"^\s*(?:reminder|updated?|revis(?:ed|ion)|correction|traffic advisory)\s*:\s*", re.I
)
_CLOCK = r"\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?"
_DATELINE_RE = re.compile(
    rf"^\s*(?:{_CLOCK}\s*(?:update)?\s*[:,]\s*)?"
    r"(?:(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\s*,\s*)?"
    rf"(?:{_CLOCK}\s*,\s*)?",
    re.I,
)
_APOSTROPHES = str.maketrans("", "", "ʻʼ‘’'`")
_ALIASES = {"rd": "road", "hwy": "highway", "st": "street", "cancelled": "canceled"}
_FILLER = {"and", "the", "a", "of", "in", "on", "for", "to"}

# Words that change what a notice means; a mismatch always blocks a match.
_ENDED = {"canceled", "lifted", "expired", "ended", "resolved", "restored"}
_OPEN = {"open", "opens", "opened", "reopen", "reopens", "reopened"}
_PLACES = {
    "anahola", "anini", "eleele", "haena", "hanalei", "hanamaulu", "hanapepe",
    "kalaheo", "kalihiwai", "kapaa", "kapahi", "kaumakani", "kekaha", "kilauea",
    "koloa", "lawai", "lihue", "makaweli", "moloaa", "niihau", "omao", "poipu",
    "princeville", "puhi", "waimea", "wainiha", "wailua", "waipouli", "wanini",
}  # fmt: skip


def release_date(text: str) -> str:
    """ISO date from an NR number such as 'NR 12-14-26' or 'DOW NR 12-14-2026'."""
    match = _NR_DATE_RE.search(text or "")
    if not match:
        return ""
    month, day, year = (int(part) for part in match.groups())
    try:
        return dt.date(year + 2000 if year < 100 else year, month, day).isoformat()
    except ValueError:
        return ""


def release_title(subject: str) -> str:
    """Title without the NR number: 'NR 12-14-26 (Title)' becomes 'Title'."""
    subject = re.sub(r"\s+", " ", subject or "").strip()
    match = re.match(
        r"^(?P<prefix>[A-Za-z]+:\s*)?(?:(?:DOW\s+)?NR\s+)?\d{2}-\d{2}-\d{2,4}\s*\((?P<title>.+?)\)?$",
        subject,
        re.I,
    )
    if not match:
        # Some subjects leave out the parentheses: "NR 12-16-26 Title"
        return re.sub(r"^(?:DOW\s+)?NR\s+\d{2}-\d{2}-\d{2,4}\s+(?=\S)", "", subject, flags=re.I)
    prefix = match.group("prefix") or ""
    return f"{prefix}{match.group('title')}".strip()


def nr_line(body: str) -> tuple[str, str]:
    """(date, full title) from the 'NR 12-16-26 (Title)' line closing a web release."""
    match = _NR_LINE_RE.search((body or "").strip())
    if not match:
        return "", ""
    return release_date(match.group(1)), re.sub(r"\s+", " ", match.group(2)).strip()


def title_words(title: str) -> list[str]:
    """Comparable words: no okina, accents, case, or REMINDER/date prefixes."""
    text = _DATELINE_RE.sub("", _PREFIX_RE.sub("", title or ""))
    text = unicodedata.normalize("NFKD", text.translate(_APOSTROPHES))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    words = (_ALIASES.get(word, word) for word in re.findall(r"[a-z0-9]+", text))
    return [word for word in words if word not in _FILLER]


def same_title(a: str, b: str) -> bool:
    """True when titles use exactly the same words, as a reminder or revision does."""
    words = set(title_words(a))
    return bool(words) and words == set(title_words(b))


def title_score(a: str, b: str) -> float:
    """Similarity from 0 to 1; 0 when the titles must not be merged."""
    words_a, words_b = title_words(a), title_words(b)
    set_a, set_b = set(words_a), set(words_b)
    if not set_a or not set_b:
        return 0.0
    for group in (_ENDED, _OPEN):
        if bool(set_a & group) != bool(set_b & group):
            return 0.0
    places_a, places_b = set_a & _PLACES, set_b & _PLACES
    if places_a and places_b and not (places_a <= places_b or places_b <= places_a):
        return 0.0
    overlap = len(set_a & set_b) / min(len(set_a), len(set_b))
    ratio = difflib.SequenceMatcher(None, " ".join(words_a), " ".join(words_b)).ratio()
    if overlap < MIN_OVERLAP or ratio < MIN_RATIO:
        return 0.0
    return ratio
