"""正样例：app/fixtures/schema/valid/<schema>/*.json 必须通过对应 schema。"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

VALID_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "schema" / "valid"
SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"


def _cases() -> list[tuple[str, Path]]:
    cases: list[tuple[str, Path]] = []
    for schema_dir in sorted(p for p in VALID_DIR.iterdir() if p.is_dir()):
        for doc in sorted(schema_dir.glob("*.json")):
            cases.append((schema_dir.name, doc))
    return cases


CASES = _cases()


def _validator(stem: str) -> jsonschema.Draft202012Validator:
    schema = json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


@pytest.mark.parametrize("stem,path", CASES, ids=[f"{s}/{p.name}" for s, p in CASES])
def test_valid_fixture_passes_schema(stem: str, path: Path) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))
    errors = sorted(_validator(stem).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errors == [], f"{path.name} 应通过 {stem} schema，实际错误: {[e.message for e in errors]}"


def test_every_schema_has_valid_fixture() -> None:
    stems = sorted(p.name[: -len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 376, stems  # + V6-49 nf-constraint-* (5)  # + V6-47 nf-ai-doc/nf-ai-action/nf-action-* (8)  # + V6-46 nf-candidate-* (8)  # + V6-42 nf-regression-* (9)  # + V6-41 nf-environment-fingerprint/diff/list/save (4) + V6-40 nf-change-impact/impact-rebuild-result/report-save/report-verify/report-list (5) + V6-39 nf-rebuild-report/verify/save/report-list (4) + + V6-37 nf-form-preview/verify/source (3) + V6-36 nf-start-state (1) + V6-35 nf-projection-spec (1) + V6-34 nf-form-template/sample (2) + V6-33 nf-consistency-policy/report (2)  # + V6-25 length budget/check/verify/operation (4) + V6-24 data stale (3) + V6-23 computed number (6) + V6-22 dataset slot (12) + V6-21 object type modeler (12) + V6-20 offline package source (9) + V6-19 reference impact (4) + V6-18 recipe upgrade (3): nf-recipe-diff/upgrades/migration  # + V6-16 run lock (5): nf-run-lock/verify/upgrades/change/catalog  # + V6-11 reflow (2) + V6-12 induction (2) + V6-13 recording (3) + V6-14 combo workbench (4) + V6-15 combo compat (2) + nf-module/nf-run-state/nf-edit/nf-pack-set-lock/nf-capability-grant + v1 生产线 9 个 + IADE sync + nf-production-order
    for stem in stems:
        docs = list((VALID_DIR / stem).glob("*.json"))
        assert docs, f"{stem} 缺正样例"


def test_valid_fixtures_are_canonicalizable() -> None:
    """正样例必须能被 canonical 序列化（禁浮点/非字符串键）。"""
    from nf_app.canonical import CanonicalError, canonical_bytes

    for _, path in CASES:
        doc = json.loads(path.read_text(encoding="utf-8"))
        try:
            canonical_bytes(doc)
        except CanonicalError as exc:  # pragma: no cover - 夹具错误时给出可读信息
            pytest.fail(f"{path} 不可 canonical: {exc}")


def test_sync_bundle_accepts_nf_project_id() -> None:
    """Android nf-project/1 的 id 形如 demo-project；同步 schema 必须兼容，不能只收 p_ 前缀。"""
    doc = json.loads((VALID_DIR / "nf-sync-bundle" / "minimal.json").read_text(encoding="utf-8"))
    doc["project_id"] = "demo-project"
    errors = sorted(_validator("nf-sync-bundle").iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errors == [], [e.message for e in errors]
