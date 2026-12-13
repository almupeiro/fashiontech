"""Tests for evals/checks.py: the checks must be right before we trust them to judge the agent."""
from evals.checks import check_links, check_pairs, extract_links, name_with_number


def test_number_in_table_row():
    assert name_with_number("| Nike | 10 |", "Nike", 10)


def test_number_in_sentence_case_insensitive():
    assert name_with_number("nike appeared in 3 different sources.", "Nike", 3)


def test_number_must_stand_alone():
    assert not name_with_number("| Nike | 10 |", "Nike", 1)
    assert not name_with_number("| Nike | 1.5 |", "Nike", 1)
    assert not name_with_number("| Nike | 1,200 |", "Nike", 1)
    assert not name_with_number("| Nike | 21 |", "Nike", 1)


def test_number_on_another_line_does_not_count():
    assert not name_with_number("Nike\n\n10 articles in total", "Nike", 10)


def test_wrong_number_fails():
    assert not name_with_number("Nike appeared in 6 sources", "Nike", 3)


def test_check_pairs_reports_missing():
    ok, detail = check_pairs("| Nike | 10 |\n| Adidas | 7 |", [("Nike", 10), ("Adidas", 8)])
    assert not ok and "Adidas=8" in detail


def test_extract_links_from_markdown():
    text = "See [the story](https://wwd.com/a/b/). Also https://hypebeast.com/x, and more."
    assert extract_links(text) == {"https://wwd.com/a/b/", "https://hypebeast.com/x"}


def test_check_links_recall_and_invented():
    known = {"https://a.com/1", "https://a.com/2", "https://a.com/3"}
    expected = {"https://a.com/1", "https://a.com/2"}
    ok, _ = check_links("https://a.com/1 https://a.com/2", expected, known, min_recall=0.9)
    assert ok
    ok, detail = check_links("https://a.com/1", expected, known, min_recall=0.9)
    assert not ok and "recall 50%" in detail
    ok, detail = check_links("https://a.com/1 https://a.com/2 https://fake.com/x", expected, known, 0.9)
    assert not ok and "invented 1" in detail
