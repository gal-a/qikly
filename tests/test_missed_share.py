"""When a score may speak about the share of all possible faults, and when it must stay silent."""

import math

import pytest

from qikly import mutation_score


def _result(caught=57, missed=3, **over):
    result = {
        "baseline": True,
        "caught": [{}] * caught,
        "missed": [{}] * missed,
        "total": caught + missed,
        "attempted": caught + missed,
        "sites": 400,
        "unscorable": 0,
        "unrelated": [],
        "unverified": False,
    }
    result.update(over)
    return result


def test_a_random_sample_gets_a_one_sided_upper_bound():
    share = mutation_score.missed_share(_result())
    assert share["planted"] == 60
    assert share["missed"] == 3
    assert share["possible"] == 400
    assert share["upper"] > 3 / 60
    assert share["confidence"] == 0.95
    assert share["sided"] == "one"


def test_no_misses_gives_the_exact_bound_for_a_draw_without_replacement():
    """60 planted of 400 possible, none missed: the largest M whose chance of drawing no miss is above 5%."""
    share = mutation_score.missed_share(_result(caught=60, missed=0))
    big_n, n = 400, 60
    largest = max(
        m for m in range(big_n + 1) if math.comb(big_n - m, n) / math.comb(big_n, n) > 0.05
    )
    assert share["upper"] == pytest.approx(largest / big_n)
    assert share["upper"] < 1 - 0.05 ** (1 / n)  # below the with-replacement closed form
    assert share["method"] == "exact (hypergeometric)"


def test_every_fault_missed_gives_no_bound_because_it_would_say_nothing():
    assert mutation_score.missed_share(_result(caught=0, missed=60)) is None


@pytest.mark.parametrize(
    "over",
    [
        {"sites": 60},  # every possible fault was planted: nothing was sampled
        {"sites": 40},  # more planted than possible cannot be a sample either
        {"unscorable": 2},  # dropped after the draw
        {"unrelated": [{"exit_code": 5}]},  # dropped after the draw
        {"unverified": True},  # could not confirm the suite ran this code
        {"baseline": False},
        {"sites": None},
        {"attempted": None},
        {"attempted": 70},  # the totals are not the draw
    ],
)
def test_it_stays_silent_when_the_planted_faults_are_not_a_sample(over):
    assert mutation_score.missed_share(_result(**over)) is None


def test_nothing_scored_gives_nothing():
    assert mutation_score.missed_share(_result(caught=0, missed=0)) is None


def test_faults_marked_to_skip_do_not_silence_it():
    # They leave the population before the draw, so the sample is still a sample.
    assert mutation_score.missed_share(_result(skipped=4)) is not None


def test_extra_faults_of_the_users_own_play_no_part():
    share = mutation_score.missed_share(_result(extra={"caught": 9, "missed": 9}))
    assert share["planted"] == 60
    assert share["missed"] == 3


def _sample(missed, planted=60, possible=180, **over):
    return _result(caught=planted - missed, missed=missed, sites=possible, **over)


def test_the_sentence_names_the_population_the_bound_and_what_it_does_not_cover():
    result = _sample(0)
    result["caught"] = [{"path": "/p/parser.py"}] * 60
    sentence = mutation_score.bound_sentence(result)
    assert "Of all 180 possible faults of these kinds in parser.py" in sentence
    assert "miss at most 3.9%, at 95% confidence" in sentence
    assert "not bugs in general" in sentence
    assert "only until tests are written against this sample" in sentence
    assert "--score-seed" in sentence


def test_the_place_is_the_changed_lines_when_there_is_a_tag():
    sentence = mutation_score.bound_sentence(_sample(21, changed_since="v0.6.4"))
    assert "on the lines changed since v0.6.4" in sentence
    assert "miss at most 44%" in sentence


def test_the_place_is_the_file_count_for_a_folder():
    result = _sample(3, site_files=4)
    assert "in 4 files" in mutation_score.bound_sentence(result)


def test_a_folder_sample_that_fell_in_one_file_still_names_the_folder():
    # The 180 possible faults are spread over 3 files; the sample is not.
    result = _sample(1, site_files=3)
    result["caught"] = [{"path": "/p/pkg/parser.py"}] * 59
    result["missed"] = [{"path": "/p/pkg/parser.py"}]
    sentence = mutation_score.bound_sentence(result)
    assert "in 3 files" in sentence
    assert "parser.py" not in sentence


def test_the_changed_lines_win_over_a_single_file_name():
    result = _sample(21, changed_since="v0.6.4", site_files=1)
    result["caught"] = [{"path": "/p/parser.py"}] * 39
    result["missed"] = [{"path": "/p/parser.py"}] * 21
    sentence = mutation_score.bound_sentence(result)
    assert "on the lines changed since v0.6.4" in sentence
    assert "parser.py" not in sentence


def test_two_files_with_one_name_are_two_files():
    result = _sample(1, site_files=0)
    result["caught"] = [{"path": "/p/pkg/a/util.py"}] * 59
    result["missed"] = [{"path": "/p/pkg/b/util.py"}]
    assert "in 2 files" in mutation_score.bound_sentence(result)


@pytest.mark.parametrize("over", [{"possible": 60}, {"unscorable": 1}, {"unverified": True}])
def test_the_sentence_is_empty_when_there_is_no_bound(over):
    assert mutation_score.bound_sentence(_sample(0, **over)) == ""


def test_the_sentence_never_says_safe_and_has_no_em_dash():
    sentence = mutation_score.bound_sentence(_sample(0))
    assert "safe" not in sentence.lower()
    assert "\u2014" not in sentence and "\u2013" not in sentence


@pytest.mark.parametrize(
    "share, text",
    [
        (0.0487, "4.9%"),
        (0.0490, "4.9%"),
        (0.04901, "5.0%"),
        (0.0999, "10%"),
        (0.4636, "47%"),
        (0.10, "10%"),
        (0.1001, "11%"),
    ],
)
def test_the_percentage_is_rounded_up_and_loses_its_decimal_from_ten_percent(share, text):
    from qikly import bounds

    assert bounds.percent_text(share) == text


def test_the_escape_rate_is_the_rate_with_a_two_sided_interval_for_all_faults():
    rate = mutation_score.escape_rate(_sample(9, planted=40, possible=200))
    assert rate["planted"] == 40 and rate["missed"] == 9 and rate["possible"] == 200
    assert rate["rate"] == pytest.approx(9 / 40)
    assert rate["low"] < rate["rate"] < rate["high"]
    assert rate["low"] >= 9 / 200  # the nine already seen are part of all faults
    assert rate["sided"] == "two" and rate["confidence"] == 0.95
    assert rate["method"] == "exact (hypergeometric)"


def test_the_escape_rate_stays_silent_whenever_the_bound_does():
    for over in ({"sites": 60}, {"unscorable": 2}, {"unverified": True}, {"baseline": False}):
        assert mutation_score.escape_rate(_result(**over)) is None
    assert mutation_score.escape_rate(_result(caught=0, missed=60)) is None
