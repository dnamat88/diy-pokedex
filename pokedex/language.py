"""The supported Languages, in the order a Hold cycles through them."""

from enum import StrEnum


class Language(StrEnum):
    EN = "en"
    FR = "fr"
    IT = "it"


def next_language(language: Language) -> Language:
    """The Language a Hold switches to: EN → FR → IT → EN."""
    cycle = list(Language)
    return cycle[(cycle.index(language) + 1) % len(cycle)]
