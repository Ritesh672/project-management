"""The design tokens' contrast check (scripts/check_contrast.py), run by verify.py."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location(
        "check_contrast", ROOT / "scripts" / "check_contrast.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


contrast_check = _load()


def test_known_ratios() -> None:
    assert round(contrast_check.contrast("#000000", "#ffffff"), 1) == 21.0
    assert round(contrast_check.contrast("#ffffff", "#ffffff"), 1) == 1.0
    assert round(contrast_check.contrast("#767676", "#ffffff"), 2) == 4.54  # the classic AA grey


def test_reads_hex_tokens_only() -> None:
    css = (
        ":root {\n  --ink: #172033;\n  --gap: 8px;\n  --Brand: #ABCDEF;\n"
        "  --shadow: 0 1px rgb(0 0 0 / 10%);\n}"
    )
    assert contrast_check.read_tokens(css) == {"ink": "#172033"}


def test_a_low_pairing_and_a_missing_token_are_reported() -> None:
    tokens = {"ink": "#999999", "surface": "#ffffff"}
    pairs = [("ink", "surface", 4.5, "body text"), ("brand", "surface", 4.5, "links")]

    problems = contrast_check.check(tokens, pairs)

    assert problems == [
        "body text: --ink on --surface is 2.85:1, needs 4.5:1",
        "links: token brand is not defined in tokens.css",
    ]


def test_the_real_tokens_pass() -> None:
    tokens = contrast_check.read_tokens(contrast_check.TOKENS.read_text(encoding="utf-8"))
    assert contrast_check.check(tokens, contrast_check.PAIRS) == []
