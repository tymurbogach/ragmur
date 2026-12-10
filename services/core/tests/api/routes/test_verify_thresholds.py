"""Umbrales del verificador multilingüe según el tipo de modelo (sin base de datos)."""

import math
from typing import Any

from ragmur.api.routes.verify import multilingual_thresholds
from ragmur.core.config import Settings


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": "postgresql+asyncpg://localhost/db",
        "api_key_hmac_secret": "test-secret",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_binary_model_never_contradicts() -> None:
    limits = multilingual_thresholds(_settings(), "binary")
    assert math.isinf(limits.contradiction)
    assert limits.supported == 0.80116
    assert limits.weak == 0.52055


def test_three_way_model_keeps_contradiction_threshold() -> None:
    limits = multilingual_thresholds(_settings(verify_contradiction_threshold=0.7), "three-way")
    assert limits.contradiction == 0.7
