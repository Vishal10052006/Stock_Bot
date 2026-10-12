from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.validate_phase9_sector_membership import (
    load_manifest,
    load_symbols,
    validate_manifest_provenance,
)


def test_load_symbols_rejects_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "symbols.txt"
    path.write_text(
        "RELIANCE\nRELIANCE\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate symbols"):
        load_symbols(path)


def test_load_symbols_normalizes_symbols(tmp_path: Path) -> None:
    path = tmp_path / "symbols.txt"
    path.write_text(
        " reliance \nTCS\n",
        encoding="utf-8",
    )

    assert load_symbols(path) == ("RELIANCE", "TCS")


def test_manifest_requires_object(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(
        json.dumps(["invalid"]),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="JSON object"):
        load_manifest(path)


def test_manifest_requires_schema_version(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "2.0",
                "snapshots": [],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="schema_version",
    ):
        load_manifest(path)


def test_mapping_file_requires_provenance(tmp_path: Path) -> None:
    mapping = tmp_path / "sector_membership.csv"
    mapping.write_text(
        "symbol,sector_index_symbol,effective_from,effective_to\n"
        "RELIANCE,NIFTY_OIL_AND_GAS,2026-01-01,\n",
        encoding="utf-8",
    )

    manifest = {
        "schema_version": "1.0",
        "snapshots": [],
    }

    with pytest.raises(
        ValueError,
        match="manifest.snapshots is empty",
    ):
        validate_manifest_provenance(
            manifest,
            mapping,
        )


def test_manifest_supports_schema_1_1(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "1.1",
                "evidence": [
                    {
                        "effective_from": "2026-03-30",
                        "source": "NSE sector review",
                        "url": "https://example.com/press.pdf",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    manifest = load_manifest(path)
    assert manifest["schema_version"] == "1.1"
    assert len(manifest["evidence"]) == 1


def test_mapping_file_requires_provenance_schema_1_1(tmp_path: Path) -> None:
    mapping = tmp_path / "sector_membership.csv"
    mapping.write_text(
        "symbol,sector_index_symbol,effective_from,effective_to\n"
        "RELIANCE,NIFTY_OIL_AND_GAS,2026-01-01,\n",
        encoding="utf-8",
    )

    manifest_empty = {
        "schema_version": "1.1",
        "evidence": [],
    }

    with pytest.raises(
        ValueError,
        match="manifest.evidence is empty",
    ):
        validate_manifest_provenance(
            manifest_empty,
            mapping,
        )

    manifest_valid = {
        "schema_version": "1.1",
        "evidence": [
            {
                "effective_from": "2026-01-01",
                "source": "NSE review",
                "url": "https://example.com",
            }
        ],
    }
    # Should not raise
    validate_manifest_provenance(manifest_valid, mapping)
