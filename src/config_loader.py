"""Shared configuration loader – reads config.yaml and injects .env values.

Author: Lwando Tsomi
"""

import logging
import os
import re
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent
_CONFIG_PATH = _ROOT / "config" / "config.yaml"
_ENV_PATTERN = re.compile(r"\$\{(\w+)\}")


def _substitute_env(obj):
    """Recursively replace ${VAR} placeholders with environment variable values."""
    if isinstance(obj, dict):
        return {k: _substitute_env(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_substitute_env(item) for item in obj]
    if isinstance(obj, str):
        def replacer(match):
            var_name = match.group(1)
            env_val = os.getenv(var_name)
            if env_val is None:
                logger.warning(
                    "Environment variable '%s' is not set – substituting empty string.",
                    var_name,
                )
                return ""
            return env_val
        return _ENV_PATTERN.sub(replacer, obj)
    return obj


def load_config() -> dict:
    with open(_CONFIG_PATH, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return _substitute_env(raw)


# Module-level singleton so all imports share the same object
CONFIG: dict = load_config()
