from __future__ import annotations


VISIBLE_ENGINE_VALUES = ("C-NTCA", "C-传统CA")
DEFAULT_ENGINE = "C-NTCA"

_ALIASES = {
    "c": "C-NTCA",
    "ntca": "C-NTCA",
    "c-ntca": "C-NTCA",
    "c_ntca": "C-NTCA",
    "traditional": "C-传统CA",
    "c-traditional": "C-传统CA",
    "c_traditional": "C-传统CA",
    "c-traditional-ca": "C-传统CA",
    "c_traditional_ca": "C-传统CA",
    "c-传统ca": "C-传统CA",
    "c-传统CA": "C-传统CA",
}


def normalize_engine(engine: object) -> str:
    text = str(engine or "").strip()
    if text in VISIBLE_ENGINE_VALUES:
        return text
    normalized = text.lower()
    if normalized in _ALIASES:
        return _ALIASES[normalized]
    raise ValueError(f"Unsupported simulation engine: {engine}")


def to_c_engine_id(engine: object) -> str:
    visible = normalize_engine(engine)
    return "traditional" if visible == "C-传统CA" else "ntca"
