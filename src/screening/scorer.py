"""
scorer.py
─────────
Author: Lwando Tsomi

CV screening & scoring engine.

Scoring algorithm (0-100):
  1. Must-have keywords   – each missing must-have is heavily penalised.
  2. Nice-to-have keywords – each match adds weighted points.
  3. Years-of-experience  – detected via regex, compared to role minimum.

Two backends:
  • spaCy  (use_spacy=True)  – lemmatises tokens for better matching.
  • Plain  (use_spacy=False) – fast case-insensitive substring matching.

Usage
-----
    from src.screening.scorer import CVScorer, ScoreResult
    from src.config_loader import CONFIG

    role_cfg = CONFIG["roles"]["software_engineer"]
    scorer = CVScorer(CONFIG["screening"], role_cfg)
    result = scorer.score(cv_text)
    print(result.score, result.decision)   # e.g. 74, "pass"
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Literal

logger = logging.getLogger(__name__)

Decision = Literal["pass", "manual_review", "reject"]


@dataclass
class ScoreResult:
    score: float                                    # 0-100
    decision: Decision
    must_have_found: list[str] = field(default_factory=list)
    must_have_missing: list[str] = field(default_factory=list)
    nice_to_have_found: list[str] = field(default_factory=list)
    experience_years: float | None = None
    breakdown: dict[str, float] = field(default_factory=dict)


class CVScorer:
    """Score a CV text string against a role configuration."""

    # Regex patterns for experience extraction
    _EXP_PATTERNS = [
        re.compile(
            r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:work\s+)?experience",
            re.IGNORECASE,
        ),
        re.compile(
            r"experience\s*(?:of\s+)?(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)",
            re.IGNORECASE,
        ),
        re.compile(
            r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+(?:professional|industry|working)",
            re.IGNORECASE,
        ),
    ]

    def __init__(self, screening_cfg: dict, role_cfg: dict):
        self._cfg = screening_cfg
        self._role = role_cfg
        self._pass_threshold: float = float(screening_cfg.get("pass_threshold", 60))
        self._reject_threshold: float = float(
            screening_cfg.get("rejection_threshold", 30)
        )
        self._use_spacy: bool = screening_cfg.get("use_spacy", False)
        self._nlp = None

        if self._pass_threshold <= self._reject_threshold:
            raise ValueError(
                f"pass_threshold ({self._pass_threshold}) must be greater than "
                f"rejection_threshold ({self._reject_threshold})."
            )

        if self._use_spacy:
            self._nlp = self._load_spacy(screening_cfg.get("spacy_model", "en_core_web_sm"))

    # ── Public API ────────────────────────────────────────────────────────

    def score(self, cv_text: str) -> ScoreResult:
        """Score plain CV text and return a ScoreResult."""
        text_lower = cv_text.lower()
        tokens = self._tokenise(cv_text)

        must_have: list[str] = self._role.get("must_have", [])
        nice_to_have: list[str] = self._role.get("nice_to_have", [])
        min_exp: float = float(self._role.get("min_experience_years", 0))

        # ── 1. Must-have matching (max 50 points) ──────────────────────
        must_found, must_missing = self._match_keywords(tokens, text_lower, must_have)
        must_score = (len(must_found) / max(len(must_have), 1)) * 50

        # ── 2. Nice-to-have matching (max 35 points) ───────────────────
        nice_found, _ = self._match_keywords(tokens, text_lower, nice_to_have)
        nice_score = min((len(nice_found) / max(len(nice_to_have), 1)) * 35, 35)

        # ── 3. Experience (max 15 points) ─────────────────────────────
        exp_years = self._extract_experience_years(cv_text)
        exp_score = 0.0
        if min_exp > 0 and exp_years is not None:
            exp_score = min((exp_years / min_exp) * 15, 15)
        elif exp_years is not None:
            exp_score = 10.0  # bonus if experience found but no minimum set

        total = round(must_score + nice_score + exp_score, 1)

        decision = self._decide(total)

        return ScoreResult(
            score=total,
            decision=decision,
            must_have_found=must_found,
            must_have_missing=must_missing,
            nice_to_have_found=nice_found,
            experience_years=exp_years,
            breakdown={
                "must_have": round(must_score, 1),
                "nice_to_have": round(nice_score, 1),
                "experience": round(exp_score, 1),
            },
        )

    # ── Private helpers ───────────────────────────────────────────────────

    def _decide(self, score: float) -> Decision:
        if score >= self._pass_threshold:
            return "pass"
        if score >= self._reject_threshold:
            return "manual_review"
        return "reject"

    def _tokenise(self, text: str) -> set[str]:
        """Return a set of normalised tokens using spaCy or simple splitting."""
        if self._nlp:
            doc = self._nlp(text)
            return {
                token.lemma_.lower()
                for token in doc
                if not token.is_stop and not token.is_punct and token.is_alpha
            }
        # Plain fallback: lower-case word tokens
        return set(re.findall(r"[a-z]+", text.lower()))

    def _match_keywords(
        self,
        tokens: set[str],
        text_lower: str,
        keywords: list[str],
    ) -> tuple[list[str], list[str]]:
        """
        Match each keyword against the CV using:
          - exact multi-word substring match on text_lower, OR
          - lemmatised single-word token membership.
        """
        found: list[str] = []
        missing: list[str] = []

        for kw in keywords:
            kw_lower = kw.lower()
            words = kw_lower.split()

            if len(words) == 1:
                # Single word: try lemma match first, then substring
                matched = (
                    kw_lower in tokens
                    or kw_lower in text_lower
                )
            else:
                # Multi-word phrase: substring match
                matched = kw_lower in text_lower

            (found if matched else missing).append(kw)

        return found, missing

    @staticmethod
    def _extract_experience_years(text: str) -> float | None:
        """Return the maximum years of experience detected, or None."""
        years_found: list[float] = []
        for pattern in CVScorer._EXP_PATTERNS:
            for match in pattern.finditer(text):
                try:
                    years_found.append(float(match.group(1)))
                except (ValueError, IndexError):
                    pass
        return max(years_found) if years_found else None

    @staticmethod
    def _load_spacy(model_name: str):
        """Load a spaCy model with a helpful error if not installed."""
        try:
            import spacy
            return spacy.load(model_name)
        except ImportError:
            logger.warning("spaCy not installed – falling back to plain matching.")
        except OSError:
            logger.warning(
                "spaCy model '%s' not found. Run: python -m spacy download %s",
                model_name, model_name,
            )
        return None
