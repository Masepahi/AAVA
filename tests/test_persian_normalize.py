# -*- coding: utf-8 -*-
"""Persian normalization tests: letters, Yeh/Kaf, ZWNJ, digits, punctuation."""
from __future__ import annotations

import pytest

from aava.transcription.normalize import ZWNJ, has_persian, normalize_persian_text

PA = "پ"


def test_empty_and_whitespace_inputs():
    assert normalize_persian_text("") == ""
    assert normalize_persian_text(None) == ""
    assert normalize_persian_text("   \n\t  ") == ""
    assert normalize_persian_text(" \u200c ") == ""


def test_arabic_yeh_kaf_and_teh_marbuta_become_persian():
    source = "علي كتاب را خواند و به مدرسة رفت"
    out = normalize_persian_text(source)
    assert "ي" not in out and "ك" not in out and "ة" not in out
    assert "علی" in out
    assert "کتاب" in out
    assert "مدرسه" in out


def test_arabic_variants_with_zwnj_restoration():
    # Arabic yeh/kaf plus split verb prefixes should become Persian with ZWNJ.
    assert normalize_persian_text("مي شود كتاب را باز كرد") == f"می{ZWNJ}شود کتاب را باز کرد"
    assert normalize_persian_text("من نمي توانم بيايم") == f"من نمی{ZWNJ}توانم بیایم"
    assert normalize_persian_text("او كتاب ها را مي خواند") == f"او کتاب{ZWNJ}ها را می{ZWNJ}خواند"


def test_zwnj_preserved_and_spaces_around_it_removed():
    text = f"می {ZWNJ} شود و کتاب {ZWNJ} ها"
    assert normalize_persian_text(text) == f"می{ZWNJ}شود و کتاب{ZWNJ}ها"
    already = f"می{ZWNJ}شود لطفاً کمکم کنید"
    assert normalize_persian_text(already) == already


@pytest.mark.parametrize(
    "source,expected",
    [
        ("می شود", f"می{ZWNJ}شود"),
        ("نمی شود", f"نمی{ZWNJ}شود"),
        ("می روم", f"می{ZWNJ}روم"),
        ("نمی روم", f"نمی{ZWNJ}روم"),
        ("می خوام", f"می{ZWNJ}خوام"),
        ("نمی خوام", f"نمی{ZWNJ}خوام"),
        ("می تونم", f"می{ZWNJ}تونم"),
        ("نمی دونم", f"نمی{ZWNJ}دونم"),
        ("میگم", f"می{ZWNJ}گم"),
        ("میره", f"می{ZWNJ}ره"),
        ("میشد", f"می{ZWNJ}شد"),
        ("نمی شد", f"نمی{ZWNJ}شد"),
        ("میروم", f"می{ZWNJ}روم"),
        ("می رفتم", f"می{ZWNJ}رفتم"),
    ],
)
def test_common_conversational_verbs_join_with_zwnj(source, expected):
    assert normalize_persian_text(source) == expected
    # normalization is idempotent
    assert normalize_persian_text(expected) == expected


@pytest.mark.parametrize(
    "word",
    ["میدان", "میوه", "میان", "میز", "میراث", "میمون", "میل", "میکا", "کهگیلویه", "بویراحمد"],
)
def test_words_starting_with_mi_are_not_corrupted(word):
    assert normalize_persian_text(word) == word
    assert normalize_persian_text(f"{word} ها") in (f"{word}{ZWNJ}ها",)


def test_midan_sentence_not_corrupted_while_verb_is_fixed():
    text = "میدان انقلاب پر از جمعیت بود و میوه ها تازه بودند"
    out = normalize_persian_text(text)
    assert out.startswith("میدان انقلاب")
    assert f"میوه{ZWNJ}ها" in out


@pytest.mark.parametrize(
    "source,expected",
    [
        ("کتاب ها", f"کتاب{ZWNJ}ها"),
        ("خانه ها", f"خانه{ZWNJ}ها"),
        ("کتاب های من", f"کتاب{ZWNJ}های من"),
        ("دست هایشان", f"دست{ZWNJ}هایشان"),
        ("آن ها", f"آن{ZWNJ}ها"),
    ],
)
def test_plural_ha_suffix_gets_zwnj(source, expected):
    assert normalize_persian_text(source) == expected


def test_plural_suffix_with_punctuation():
    out = normalize_persian_text("کتاب ها، دفتر ها و میز ها.")
    assert out == f"کتاب{ZWNJ}ها، دفتر{ZWNJ}ها و میز{ZWNJ}ها."


def test_digits_preserved_and_arabic_indic_converted():
    text = "سال ۱۴۰۵ و 2026، عدد ١٢٣٤ و ١٢٣ و نرخ 12,500 تومان"
    out = normalize_persian_text(text)
    assert "۱۴۰۵" in out
    assert "2026" in out
    assert "۱۲۳۴" in out and "۱۲۳" in out
    assert "12,500" in out  # ASCII thousands separator inside a number stays
    assert "١" not in out and "٢" not in out


def test_decimal_dot_and_slash_preserved():
    out = normalize_persian_text("قیمت ۱۲٫۵ درصد و تاریخ ۱۴۰۵/۰۹/۱۲ و عدد 3.14 است")
    assert "۱۲٫۵" in out
    assert "۱۴۰۵/۰۹/۱۲" in out
    assert "3.14" in out


def test_persian_punctuation_and_question_mark():
    assert normalize_persian_text("حالت چطوره?") == "حالت چطوره؟"
    assert normalize_persian_text("خوبم; تو چطوری?") == "خوبم؛ تو چطوری؟"
    assert normalize_persian_text("سلام, حال شما چطور است?") == "سلام، حال شما چطور است؟"
    # Latin comma stays Latin when it is not in a Persian context.
    assert normalize_persian_text("Hello, world") == "Hello, world"


def test_spaces_before_punctuation_removed_and_spaces_collapsed():
    out = normalize_persian_text("سلام   دنیا  ،   حال شما   خوب است ؟!")
    assert out == "سلام دنیا، حال شما خوب است؟!"
    assert "  " not in out


def test_full_conversational_paragraph():
    source = (
        "سلام، حال شما چطوره؟ من امروز می رم بازار و می خوام نون بخرم. "
        "اگه بتونم زود برمی گردم و کتاب ها رو هم میارم."
    )
    expected = (
        f"سلام، حال شما چطوره؟ من امروز می{ZWNJ}رم بازار و می{ZWNJ}خوام نون بخرم. "
        f"اگه بتونم زود برمی گردم و کتاب{ZWNJ}ها رو هم میارم."
    )
    result = normalize_persian_text(source)
    assert result == expected
    assert f"می{ZWNJ}رم" in result
    assert f"می{ZWNJ}خوام" in result
    assert f"کتاب{ZWNJ}ها" in result
    assert "حال شما چطوره؟" in result


def test_latin_text_and_mixed_terms_are_not_translated():
    text = "امروز با Python و VS Code کد نوشتم و API را تست کردم."
    out = normalize_persian_text(text)
    assert "Python" in out and "VS Code" in out and "API" in out
    assert "امروز" in out


def test_bidi_controls_tatweel_zwj_removed_but_zwnj_kept():
    source = "\u200fسلام\u200e \u202bدنیا\u202c \ufeffکـــتاب\u200d می\u200cشود"
    out = normalize_persian_text(source)
    for forbidden in ("\u200e", "\u200f", "\u202a", "\u202b", "\u202c", "\ufeff", "\u0640", "\u200d"):
        assert forbidden not in out
    assert f"می{ZWNJ}شود" in out
    assert "کتاب" in out


def test_newlines_tabs_unicode_spaces_and_trimming():
    source = "  سلام\tدنیا\u00a0چطوری؟\r\n\r\n\r\nخوبم  \n"
    out = normalize_persian_text(source)
    assert out == "سلام دنیا چطوری؟\n\nخوبم"


def test_nfc_and_arabic_ligature_handling_is_stable():
    text = "می‌شود"
    result = normalize_persian_text(text)
    assert result == text
    assert normalize_persian_text(result) == result


def test_has_persian_helper():
    assert has_persian("سلام")
    assert has_persian("hello سلام")
    assert not has_persian("hello 123")
    assert not has_persian("")


@pytest.mark.parametrize(
    "source,expected",
    [
        ("یه قوه تلخ لطفاً", "یه قهوه تلخ لطفاً"),
        ("یه قوه بگیرم", "یه قهوه بگیرم"),
        ("قوه ترکیبی بخورم", "قهوه ترکیبی بخورم"),
        ("فنجان قوه", "فنجان قهوه"),
        ("کافه قوه", "کافه قهوه"),
        ("قوه می‌خورم", "قهوه می‌خورم"),
        ("قوه می خورم", "قهوه می‌خورم"),
        ("قحوه تلخ", "قهوه تلخ"),
        ("غهوه", "قهوه"),
        ("قهوه", "قهوه"),
    ],
)
def test_coffee_context_correction(source, expected):
    assert normalize_persian_text(source) == expected


@pytest.mark.parametrize(
    "text",
    ["قوه عاقله", "قوه قضائیه", "قوه مجریه", "کوه بلند", "کوه‌ها", "قوهٔ عاقله"],
)
def test_coffee_correction_does_not_touch_legitimate_words(text):
    assert normalize_persian_text(text) == text
