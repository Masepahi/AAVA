"""Persian text normalization for Whisper output.

The goal is orthographic consistency, never translation or transliteration:
* Arabic yeh/kaf/teh-marbuta are mapped to Persian letters (ی / ک / ه).
* Arabic-Indic digits are mapped to Persian digits; ASCII digits are preserved.
* ZWNJ (نیم‌فاصله, U+200C) is preserved and applied to common Persian verb
  prefixes and plural suffixes, including conversational forms.
* Persian punctuation is used around Persian words; Latin text, numbers,
  punctuation such as decimals and parentheses are otherwise preserved.
"""
from __future__ import annotations

import re
import unicodedata

ZWNJ = "\u200c"
_PERSIAN_CHAR = "\u0621-\u063A\u0641-\u064A\u066E-\u06D3\u06FA-\u06FF"
_WORD_BOUNDARY_BEFORE = rf"(?<![{_PERSIAN_CHAR}\u200c])"
_WORD_BOUNDARY_AFTER = rf"(?![{_PERSIAN_CHAR}\u200c])"

_CHAR_MAP = str.maketrans({
    "\u064a": "\u06cc",  # Arabic yeh -> Persian yeh
    "\u0649": "\u06cc",  # alef maksura -> Persian yeh
    "\u0643": "\u06a9",  # Arabic kaf -> Persian keheh
    "\u0629": "\u0647",  # teh marbuta -> heh
    "\u0640": "",        # tatweel (kashida)
    "\u200d": "",        # ZWJ is not used in Persian orthography
    "\u200e": "", "\u200f": "",
    "\u202a": "", "\u202b": "", "\u202c": "", "\u202d": "", "\u202e": "",
    "\u2066": "", "\u2067": "", "\u2068": "", "\u2069": "",
    "\ufeff": "",
    "\u0660": "\u06f0", "\u0661": "\u06f1", "\u0662": "\u06f2", "\u0663": "\u06f3",
    "\u0664": "\u06f4", "\u0665": "\u06f5", "\u0666": "\u06f6", "\u0667": "\u06f7",
    "\u0668": "\u06f8", "\u0669": "\u06f9",
    "\u00a0": " ", "\u2000": " ", "\u2001": " ", "\u2002": " ", "\u2003": " ",
    "\u2004": " ", "\u2005": " ", "\u2006": " ", "\u2007": " ", "\u2008": " ",
    "\u2009": " ", "\u200a": " ", "\u202f": " ", "\u205f": " ", "\u3000": " ",
    "\t": " ",
})

# Verb stems that take the present/imperfect prefixes می and نمی.
_PRESENT_STEMS = [
    "شود", "شوی", "شویم", "شوید", "شوند", "شوم", "شو",
    "کنم", "کنی", "کند", "کنیم", "کنید", "کنند", "کن",
    "روم", "روی", "رود", "رویم", "روید", "روند", "ره",
    "بینم", "بینی", "بیند", "بینیم", "بینید", "بینند", "بین",
    "دانم", "دانی", "داند", "دانیم", "دانید", "دانند",
    "خواهم", "خواهی", "خواهد", "خواهیم", "خواهید", "خواهند",
    "توانم", "توانی", "تواند", "توانیم", "توانید", "توانند",
    "آیم", "آیی", "آید", "آییم", "آیید", "آیند",
    "آورم", "آوری", "آورد", "آوریم", "آورید", "آورند",
    "دهم", "دهی", "دهد", "دهیم", "دهید", "دهند",
    "گیرم", "گیری", "گیرد", "گیریم", "گیرید", "گیرند",
    "گذارم", "گذاری", "گذارد", "گذاریم", "گذارید", "گذارند",
    "زنم", "زنی", "زند", "زنیم", "زنید", "زنند",
    "خورم", "خوری", "خورد", "خوریم", "خورید", "خورند",
    "برم", "بری", "برد", "بریم", "برید", "برند",
    "کشم", "کشی", "کشد", "کشیم", "کشید", "کشند",
    "مانم", "مانی", "ماند", "مانیم", "مانید", "مانند",
    "خوانم", "خوانی", "خواند", "خوانیم", "خوانید", "خوانند",
    "نویسم", "نویسی", "نویسد", "نویسیم", "نویسید", "نویسند",
    "ریزم", "ریزی", "ریزد", "ریزیم", "ریزید", "ریزند",
    "یابم", "یابی", "یابد", "یابیم", "یابید", "یابند",
    "سازم", "سازی", "سازد", "سازیم", "سازید", "سازند",
    "سوزم", "سوزی", "سوزد", "سوزیم", "سوزید", "سوزند",
    "فروشم", "فروشی", "فروشد", "فروشیم", "فروشید", "فروشند",
    "پذیرم", "پذیری", "پذیرد", "پذیریم", "پذیرید", "پذیرند",
    "پرسَم", "پرسی", "پرسد", "پرسیم", "پرسید", "پرسند",
    "بینم",
]

# Past stems combine with می / نمی and the personal endings.
_PAST_STEMS = [
    "رفت", "گفت", "دید", "آمد", "داد", "داشت", "کرد", "زد", "خورد", "برد",
    "شد", "کشید", "نوشت", "خواند", "گرفت", "گذاشت", "فهمید", "شنید", "فروخت",
    "خرید", "برگشت", "ماند", "افتاد", "فرستاد", "پرسید", "بست", "دوید",
    "خواست", "توانست", "دانست", "دید", "آمد",
]
_PAST_ENDINGS = ["", "م", "ی", "یم", "ید", "ند"]

# Common conversational forms whose stems are irregular.
_COLLOQUIAL_BASES = [
    "شه", "شم", "شی", "شیم", "شید", "شن", "شه",
    "تونم", "تونی", "تونه", "تونیم", "تونید", "تونن",
    "دونم", "دونی", "دونه", "دونیم", "دونید", "دونن",
    "گم", "گی", "گه", "گیم", "گید", "گن",
    "خوام", "خوای", "خواد", "خوایم", "خواید", "خوان",
    "رم", "ری", "ره", "ریم", "رید", "رن",
    "ذارم", "ذاری", "ذاره", "ذاریم", "ذارید", "ذارن",
    "یارم", "یاری", "یاره", "یاریم", "یارید", "یارن",
    "فهمم", "فهمی", "فهمه", "فهمیم", "فهمید", "فهمن",
    "بینم", "بینی", "بینه", "بینیم", "بینید", "بینن",
    "خورم", "خوری", "خوره", "خوریم", "خورید", "خورن",
    "زنم", "زنی", "زنه", "زنیم", "زنید", "زنن",
    "کشم", "کشی", "کشه", "کشیم", "کشید", "کشن",
]

# Colloquial "می‌آیم/می‌آیم" and similar forms (no ZWNJ-space variant clash).
_COLLOQUIAL_WORDS = [
    "میام", "میای", "میاد", "میایم", "میاید", "نمیام", "نمیاي", "نمیاد",
    "نمیایم", "نمیاید",
]


def _build_zwnj_map() -> dict[str, str]:
    mapping: dict[str, str] = {}

    def add(base: str, negated: bool = True) -> None:
        for prefix, correct_prefix in (("می", f"می{ZWNJ}"), ("نمی", f"نمی{ZWNJ}")):
            if prefix == "نمی" and not negated:
                continue
            correct = correct_prefix + base
            mapping[prefix + base] = correct
            mapping[prefix + " " + base] = correct

    for stem in _PRESENT_STEMS:
        add(stem)
    for stem in _PAST_STEMS:
        for ending in _PAST_ENDINGS:
            add(stem + ending)
    for base in _COLLOQUIAL_BASES:
        add(base)
    for word in _COLLOQUIAL_WORDS:
        mapping[word] = word
    mapping.pop("میان", None)
    return mapping


_ZWNJ_MAP = _build_zwnj_map()
_ZWNJ_RULES: list[tuple[re.Pattern[str], str]] = []
for _bad in sorted(_ZWNJ_MAP, key=len, reverse=True):
    _good = _ZWNJ_MAP[_bad]
    _ZWNJ_RULES.append(
        (re.compile(_WORD_BOUNDARY_BEFORE + re.escape(_bad) + _WORD_BOUNDARY_AFTER), _good)
    )

_PLURAL_RE = re.compile(
    rf"([{_PERSIAN_CHAR}])[ ]+(هایی|هایم|هایت|هایش|هایمان|هایتان|هایشان|هایید|هایند|های|ها)"
    rf"(?![{_PERSIAN_CHAR}\u200c])"
)
_ZWNJ_SPACING_RE = re.compile(rf"[ ]*{ZWNJ}[ ]*")
_COMMA_AFTER_PERSIAN_RE = re.compile(rf"(?<=[{_PERSIAN_CHAR}\u06f0-\u06f9]),")
_COMMA_BEFORE_PERSIAN_RE = re.compile(rf",(?=[{_PERSIAN_CHAR}])")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"[ ]+(?=[،؛؟!.,:؛])")
_MULTI_SPACE_RE = re.compile(r" {2,}")
_SPACE_AROUND_NEWLINE_RE = re.compile(r" *\n *")


def _join_plural(match: re.Match[str]) -> str:
    return match.group(1) + ZWNJ + match.group(2)


_COFFEE_PREV_CONTEXT_RE = re.compile(
    rf"(^|\s)(یه|یک|فنجان|پیاله|کافه|کافی)\s+قوه{_WORD_BOUNDARY_AFTER}"
)
_COFFEE_NEXT_CONTEXT_RE = re.compile(
    rf"{_WORD_BOUNDARY_BEFORE}قوه(?=\s+(?:تلخ|شیرین|ترکیبی|ترک|فرانسوی|فرانسه|اسپرسو|"
    rf"بخورم|می‌خورم|بخوریم|بگیرم|بگیر|لطفاً|لطفا|بخوام|می‌خوام|دوست دارم){_WORD_BOUNDARY_AFTER})"
)


def correct_persian_common_words(text: str) -> str:
    """Conservative context-aware fixes for frequent Persian ASR slips.

    Only clearly wrong forms (قحوه/غهوه) and «قوه» inside an unmistakable
    coffee/drink context become «قهوه». Legitimate uses such as «قوه عاقله»
    or «کوه» are left untouched.
    """
    if not text:
        return text
    s = re.sub(rf"{_WORD_BOUNDARY_BEFORE}(?:قحوه|غهوه){_WORD_BOUNDARY_AFTER}", "قهوه", text)
    s = _COFFEE_PREV_CONTEXT_RE.sub(r"\1\2 قهوه", s)
    s = _COFFEE_NEXT_CONTEXT_RE.sub("قهوه", s)
    return s


def normalize_persian_text(text: str | None) -> str:
    """Normalize Persian transcription output while preserving its meaning."""
    if not text:
        return ""
    s = unicodedata.normalize("NFC", str(text))
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = s.translate(_CHAR_MAP)

    # Apply longest phrases first; patterns only match whole Persian words.
    for pattern, replacement in _ZWNJ_RULES:
        s = pattern.sub(replacement, s)

    s = _PLURAL_RE.sub(_join_plural, s)
    s = _ZWNJ_SPACING_RE.sub(ZWNJ, s)
    s = re.sub(rf"{re.escape(ZWNJ)}{{2,}}", ZWNJ, s)

    # Persian punctuation for Persian context.
    s = s.replace("?", "؟").replace(";", "؛")
    s = _COMMA_AFTER_PERSIAN_RE.sub("،", s)
    s = _COMMA_BEFORE_PERSIAN_RE.sub("،", s)

    # Whitespace and spacing around punctuation.
    s = _SPACE_BEFORE_PUNCT_RE.sub("", s)
    s = _MULTI_SPACE_RE.sub(" ", s)
    s = _SPACE_AROUND_NEWLINE_RE.sub("\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    # Never start/end with a dangling space or ZWNJ.
    s = s.strip().strip(ZWNJ).strip()
    s = correct_persian_common_words(s)
    return s


def has_persian(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06ff" for ch in text or "")
