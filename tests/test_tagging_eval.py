"""Tests for the tagging evaluation: label parsing, brand matching, metrics."""
from evals.tagging_eval import brand_scores, check_labels, evaluate, norm_brand, parse_label, wilson


def label(aid, fashion, news_type="", brands=""):
    return parse_label({"article_id": aid, "title": aid, "is_fashion": fashion,
                        "news_type": news_type, "brands": brands})


def test_parse_label_accepts_spanish_and_cleans_brands():
    g = label("a", "Sí", " Business ", "Kering,  Willy Chavarria, ")
    assert g["is_fashion"] is True and g["news_type"] == "business"
    assert g["brands"] == ["Kering", "Willy Chavarria"]
    assert label("b", "no")["is_fashion"] is False
    assert label("c", "maybe")["is_fashion"] is None


def test_check_labels_reports_missing_and_unknown_values():
    problems = check_labels([label("a", "si"), label("b", "x"), label("c", "si", "drop")])
    assert len(problems) == 3          # no news_type, bad is_fashion, unknown news_type
    assert check_labels([label("d", "no"), label("e", "si", "sale")]) == []


def test_norm_brand_ignores_case_punctuation_and_ampersand():
    assert norm_brand("J.Crew") == norm_brand("JCrew")
    assert norm_brand("66°North") == norm_brand("66north")
    assert norm_brand("U.S. Ski & Snowboard") == norm_brand("USSkiandSnowboard")
    assert norm_brand("Tendam Group") == norm_brand("Tendam")
    assert norm_brand("Group Lotus") != norm_brand("Lotus")   # only a trailing "Group" goes
    assert norm_brand("Nike") != norm_brand("Nike SB")


def test_wilson_interval_stays_in_range_and_is_wide_for_small_n():
    low, high = wilson(30, 30)
    assert high == 1.0 and 0.88 < low < 0.89      # 30/30 does not prove 100%
    low, high = wilson(15, 30)
    assert 0.33 < low < 0.34 and 0.66 < high < 0.67


def test_brand_scores_are_micro_averaged():
    s = brand_scores([(["Nike", "Sacai"], ["nike"]), (["Kering"], ["Kering", "Gucci"])])
    assert (s["true_pos"], s["false_pos"], s["false_neg"]) == (2, 1, 1)
    assert s["precision"] == s["recall"] == 2 / 3


def test_evaluate_scores_news_type_and_brands_only_on_gold_fashion():
    labels = [label("a", "si", "launch", "Nike"), label("b", "si", "business", "Kering"),
              label("c", "no"), label("d", "si", "sale")]
    model = {"a": {"is_fashion": True, "news_type": "launch", "brands": ["NIKE"]},
             "b": {"is_fashion": True, "news_type": "launch", "brands": []},
             "c": {"is_fashion": True, "news_type": "other", "brands": ["LEGO"]}}
    r = evaluate(labels, model)
    assert r["missing_in_model"] == ["d"]
    assert r["is_fashion"]["correct"] == 2 and r["is_fashion"]["errors"] == {"model_yes_gold_no": 1}
    assert r["news_type"]["n"] == 2 and r["news_type"]["correct"] == 1   # c is not fashion
    assert r["news_type"]["confusion"] == {"business": {"launch": 1}, "launch": {"launch": 1}}
    assert r["brands"]["false_pos"] == 0                                 # LEGO on c is not counted
    assert [d["article_id"] for d in r["disagreements"]] == ["b", "c"]
