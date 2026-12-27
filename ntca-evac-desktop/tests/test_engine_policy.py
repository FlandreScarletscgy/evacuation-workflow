from __future__ import annotations

import pytest

from ntca_evac_desktop.algorithm.policy import (
    DEFAULT_ENGINE,
    VISIBLE_ENGINE_VALUES,
    normalize_engine,
    to_c_engine_id,
)


def test_visible_engines_are_c_only() -> None:
    assert VISIBLE_ENGINE_VALUES == ("C-NTCA", "C-传统CA")
    assert DEFAULT_ENGINE == "C-NTCA"
    assert "Python" not in VISIBLE_ENGINE_VALUES


def test_normalize_engine_accepts_c_aliases_without_exposing_python() -> None:
    assert normalize_engine("C") == "C-NTCA"
    assert normalize_engine("ntca") == "C-NTCA"
    assert normalize_engine("C-NTCA") == "C-NTCA"
    assert normalize_engine("traditional") == "C-传统CA"
    assert normalize_engine("C-traditional") == "C-传统CA"
    assert normalize_engine("C-传统CA") == "C-传统CA"


def test_python_engine_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported simulation engine"):
        normalize_engine("Python")


def test_c_runner_engine_ids_are_explicit() -> None:
    assert to_c_engine_id("C-NTCA") == "ntca"
    assert to_c_engine_id("C-传统CA") == "traditional"
    assert to_c_engine_id("C") == "ntca"
