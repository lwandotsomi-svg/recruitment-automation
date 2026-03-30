"""
test_scorer.py
───────────────
Unit tests for the CVScorer module.
"""

import pytest
from src.screening.scorer import CVScorer, ScoreResult


@pytest.fixture
def screening_cfg():
    return {
        "pass_threshold": 60,
        "rejection_threshold": 30,
        "use_spacy": False,
    }


@pytest.fixture
def role_cfg():
    return {
        "must_have": ["Python", "software development", "version control"],
        "nice_to_have": ["Docker", "AWS", "REST API", "CI/CD", "Django"],
        "min_experience_years": 3,
    }


@pytest.fixture
def scorer(screening_cfg, role_cfg):
    return CVScorer(screening_cfg, role_cfg)


class TestScoreDecision:
    def test_high_score_returns_pass(self, scorer):
        cv = (
            "Python developer with 5 years of experience in software development. "
            "Expert in version control (Git), Docker, AWS, REST API, CI/CD pipelines, Django."
        )
        result = scorer.score(cv)
        assert result.decision == "pass"
        assert result.score >= 60

    def test_low_score_returns_reject(self, scorer):
        cv = "I like cooking and gardening. Looking for a career change."
        result = scorer.score(cv)
        assert result.decision == "reject"
        assert result.score < 30

    def test_mid_score_returns_manual_review(self, scorer):
        cv = "Python developer, some version control knowledge. 1 year experience."
        result = scorer.score(cv)
        assert result.decision == "manual_review"


class TestMustHaveMatching:
    def test_all_must_have_found(self, scorer):
        cv = "Python expert in software development with version control (Git)."
        result = scorer.score(cv)
        assert len(result.must_have_missing) == 0

    def test_missing_must_have_penalises_score(self, scorer, screening_cfg, role_cfg):
        good_cv = "Python expert in software development with version control (Git)."
        bad_cv = "General manager with leadership experience."
        good = scorer.score(good_cv)
        bad = scorer.score(bad_cv)
        assert good.score > bad.score

    def test_must_have_found_list_populated(self, scorer):
        cv = "Proficient in Python and version control systems."
        result = scorer.score(cv)
        assert "Python" in result.must_have_found


class TestNiceToHaveMatching:
    def test_more_nice_to_have_increases_score(self, scorer):
        basic_cv = "Python engineer with software development and version control. 5 years of experience."
        rich_cv = (
            "Python engineer with software development and version control. "
            "5 years of experience. Works with Docker, AWS, REST API, CI/CD, Django."
        )
        basic = scorer.score(basic_cv)
        rich = scorer.score(rich_cv)
        assert rich.score >= basic.score


class TestExperienceExtraction:
    @pytest.mark.parametrize("text,expected", [
        ("5 years of experience in Python", 5.0),
        ("3+ years experience in software development", 3.0),
        ("experience of 7 years in the industry", 7.0),
        ("2.5 years professional experience", 2.5),
    ])
    def test_extracts_years(self, scorer, text, expected):
        years = scorer._extract_experience_years(text)
        assert years == expected

    def test_no_experience_returns_none(self, scorer):
        years = scorer._extract_experience_years("Python developer.")
        assert years is None

    def test_experience_above_min_scores_full_exp_points(self, scorer):
        cv = "Python software development version control 10 years of experience. Docker AWS"
        result = scorer.score(cv)
        assert result.breakdown["experience"] == pytest.approx(15.0, abs=0.1)

    def test_experience_below_min_reduces_score(self, scorer):
        cv_senior = "Python software development version control 5 years of experience."
        cv_junior = "Python software development version control 1 year of experience."
        senior = scorer.score(cv_senior)
        junior = scorer.score(cv_junior)
        assert senior.breakdown["experience"] >= junior.breakdown["experience"]


class TestBreakdown:
    def test_breakdown_sums_to_total(self, scorer):
        cv = "Python developer with 4 years of experience. software development version control. Docker AWS."
        result = scorer.score(cv)
        total_from_breakdown = sum(result.breakdown.values())
        assert abs(total_from_breakdown - result.score) < 0.01

    def test_score_bounded_0_100(self, scorer):
        cv = " ".join(["Python " * 100, "software development " * 50, "10 years of experience"])
        result = scorer.score(cv)
        assert 0 <= result.score <= 100
