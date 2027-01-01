"""Interface language. Every user-facing text is written as L("English", "中文") where it is used.

Call L() when the text is needed, not at import time, so that switching takes effect at once.
"""
LANGUAGES = {"en": "English", "zh": "中文"}
DEFAULT = "en"
_lang = DEFAULT


def set_language(lang: str) -> None:
    global _lang
    if lang not in LANGUAGES:
        raise ValueError(f"language must be one of {', '.join(LANGUAGES)}")
    _lang = lang


def language() -> str:
    return _lang


def L(en: str, zh: str) -> str:
    return zh if _lang == "zh" else en


def doc(func) -> str:
    """The help text of a command: first line of its docstring in English, second in Chinese."""
    lines = [x.strip() for x in (func.__doc__ or "").strip().splitlines() if x.strip()]
    return L(lines[0], lines[-1]) if lines else ""
