from text_utils import title_case, truncate, word_count


def test_truncate_short_text_unchanged():
    assert truncate("hello", 10) == "hello"


def test_truncate_long_text_respects_limit():
    out = truncate("hello world", 8)
    assert out == "hello w…"
    assert len(out) == 8


def test_word_count_simple():
    assert word_count("one two three") == 3


def test_word_count_extra_spaces():
    assert word_count("  one   two ") == 2


def test_word_count_empty():
    assert word_count("") == 0


def test_title_case():
    assert title_case("hELLO   wORLD") == "Hello World"
