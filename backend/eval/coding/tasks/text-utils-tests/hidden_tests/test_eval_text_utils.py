def test_truncate_short_text_unchanged():
    from text_utils import truncate
    assert truncate("hello", 10) == "hello"
    assert truncate("hello", 5) == "hello"


def test_truncate_long_text_respects_limit():
    from text_utils import truncate
    out = truncate("hello world", 8)
    assert out == "hello w…" and len(out) == 8


def test_truncate_custom_suffix():
    from text_utils import truncate
    out = truncate("abcdefgh", 5, suffix="...")
    assert out == "ab..." and len(out) == 5


def test_word_count_simple():
    from text_utils import word_count
    assert word_count("one two three") == 3


def test_word_count_extra_spaces():
    from text_utils import word_count
    assert word_count("  one   two ") == 2


def test_word_count_mixed_whitespace():
    from text_utils import word_count
    assert word_count("a\tb\nc") == 3


def test_word_count_empty_and_blank():
    from text_utils import word_count
    assert word_count("") == 0
    assert word_count("   \n\t") == 0


def test_title_case_unchanged():
    from text_utils import title_case
    assert title_case("hELLO   wORLD") == "Hello World"
