"""
tests/test_config_loader.py
────────────────────────────
Unit tests for src/config_loader.py.

Config loading reads a YAML file and uses the real config/config.yaml in the
workspace, so most tests are pure-unit tests against _substitute_env.
"""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest


# ── _substitute_env ───────────────────────────────────────────────────────────

class TestSubstituteEnv:
    """Direct tests for the env-var substitution helper."""

    def _sub(self, obj, env: dict | None = None):
        from src.config_loader import _substitute_env
        overrides = env or {}
        with patch.dict(os.environ, overrides, clear=False):
            return _substitute_env(obj)

    def test_plain_string_unchanged(self):
        assert self._sub("hello") == "hello"

    def test_known_env_var_substituted(self):
        result = self._sub("${MY_VAR}", env={"MY_VAR": "secret"})
        assert result == "secret"

    def test_missing_env_var_replaced_with_empty_string(self):
        """Absent env vars must become '' not crash."""
        # Ensure the var is not set
        env_without = {k: v for k, v in os.environ.items() if k != "NONEXISTENT_VAR_XYZ"}
        with patch.dict(os.environ, {}, clear=True):
            from src.config_loader import _substitute_env
            result = _substitute_env("${NONEXISTENT_VAR_XYZ}")
        assert result == ""

    def test_substitution_in_nested_dict(self):
        result = self._sub(
            {"key": "${VAL}"},
            env={"VAL": "injected"},
        )
        assert result == {"key": "injected"}

    def test_substitution_in_list(self):
        result = self._sub(["${A}", "${B}"], env={"A": "x", "B": "y"})
        assert result == ["x", "y"]

    def test_non_string_values_pass_through(self):
        assert self._sub(42) == 42
        assert self._sub(3.14) == pytest.approx(3.14)
        assert self._sub(True) is True
        assert self._sub(None) is None

    def test_multiple_vars_in_one_string(self):
        result = self._sub(
            "${HOST}:${PORT}",
            env={"HOST": "localhost", "PORT": "5432"},
        )
        assert result == "localhost:5432"

    def test_no_placeholder_in_string_unchanged(self):
        assert self._sub("plain text") == "plain text"


# ── load_config ───────────────────────────────────────────────────────────────

class TestLoadConfig:
    def test_returns_dict(self):
        from src.config_loader import load_config
        cfg = load_config()
        assert isinstance(cfg, dict)

    def test_required_top_level_keys_present(self):
        from src.config_loader import load_config
        cfg = load_config()
        for key in ("app", "google", "sheets", "email", "screening", "roles"):
            assert key in cfg, f"Missing top-level key: {key}"

    def test_screening_section_has_thresholds(self):
        from src.config_loader import load_config
        screening = load_config()["screening"]
        assert "pass_threshold" in screening
        assert "rejection_threshold" in screening

    def test_app_section_has_name(self):
        from src.config_loader import load_config
        app = load_config()["app"]
        assert "name" in app
        assert len(app["name"]) > 0

    def test_use_spacy_is_false_for_local_dev(self):
        """config.yaml should have use_spacy: false for local dev compatibility."""
        from src.config_loader import load_config
        cfg = load_config()
        assert cfg["screening"]["use_spacy"] is False


# ── CONFIG singleton ──────────────────────────────────────────────────────────

class TestCONFIGSingleton:
    def test_config_is_same_object_across_imports(self):
        from src.config_loader import CONFIG as cfg1
        from src.config_loader import CONFIG as cfg2
        assert cfg1 is cfg2

    def test_config_is_dict(self):
        from src.config_loader import CONFIG
        assert isinstance(CONFIG, dict)
