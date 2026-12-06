"""v5 元能力：Block SDK / Transform DSL / Registry 的行为测试。"""

from __future__ import annotations

import json

import pytest

from nf_app import core as nf_core
from nf_app.errors import AppError
from nf_app.meta import block, transform
from nf_app.meta.core import compile_meta
from nf_app.meta.registry import MetaRegistry


def _block_spec(version: str = "1.0.0") -> dict:
    return {
        "schema": "nf-block-spec/1",
        "id": "blk-case-card",
        "version": version,
        "title": "案例卡",
        "description": "把案例渲染成标题 + 正文的卡片",
        "type": "case-card",
        "template": "## {{title}}\n\n{{text}}",
        "fields": [
            {"name": "source", "label": "来源", "type": "text", "required": False},
        ],
        "sample": {"title": "案例 A", "text": "正文示例"},
        "exports": {
            "md": "## {{title}}\n\n{{text}}\n\n> 来源：{{source}}\n",
            "html": "<section><h2>{{title}}</h2><p>{{text}}</p></section>",
            "docx": "{{title}}\n{{text}}",
        },
        "render": {"engine": "mustache-lite", "html_escape": True},
    }


def _transform_spec(version: str = "1.0.0") -> dict:
    return {
        "schema": "nf-transform/1",
        "id": "tr-academic",
        "version": version,
        "title": "学术语气",
        "description": "离线术语替换 + 句长约束",
        "kind": "tone",
        "input": "selection",
        "output": "suggestion",
        "replacements": {"这个事儿": "该事项", "挺好的": "较为妥当", "咱们": "我们", "琢磨": "研究"},
        "forbid": ["这个事儿", "咱们", "琢磨"],
        "require": ["该事项"],
        "max_sentence_chars": 40,
    }


def test_block_compile_preview_and_render() -> None:
    env = compile_meta("block", _block_spec())
    assert env["schema"] == "nf-meta-compiled/1"
    assert env["compiled"]["preview"]["md"].startswith("## 案例 A")
    rendered = block.render(_block_spec(), {"title": "案例 B", "text": "正文", "source": "访谈"})
    assert "案例 B" in rendered["md"] and "访谈" in rendered["md"]
    assert "<h2>案例 B</h2>" in rendered["html"]


def test_block_rejects_builtin_and_undeclared_placeholder() -> None:
    spec = _block_spec()
    spec["type"] = "paragraph"
    with pytest.raises(AppError) as exc:
        compile_meta("block", spec)
    assert exc.value.code == "NF-E-002"

    spec = _block_spec()
    spec["exports"]["md"] = "{{unknown_field}}"
    with pytest.raises(AppError) as exc:
        compile_meta("block", spec)
    assert "未声明字段" in (exc.value.message or "")


def test_block_to_blocks_uses_core_parser() -> None:
    blocks = block.to_blocks(_block_spec(), {"title": "案例 C", "text": "第一段\n\n第二段", "source": "x"})
    assert [b["type"] for b in blocks][:2] == ["heading", "paragraph"]
    assert any("第二段" in b["text"] for b in blocks)


def test_block_expand_draft_rejects_unknown_custom_type() -> None:
    draft = {
        "schema": "nf-draft/1",
        "id": "d_test",
        "title": "t",
        "lang": "zh",
        "blocks": [{"id": "b_1", "type": "not-installed", "text": "x"}],
        "digest": "0" * 64,
    }
    with pytest.raises(AppError) as exc:
        block.expand_draft(draft, {})
    assert exc.value.code == "NF-E-002"


def test_transform_apply_rules_and_constraints() -> None:
    out = transform.apply_rules(_transform_spec(), "这个事儿挺好的，但是我觉得吧，咱们得再琢磨琢磨。")
    assert "该事项" in out["text"]
    assert "这个事儿" not in out["text"]
    assert "咱们" not in out["text"]
    assert out["ok"] is True, out


def test_transform_compile_and_preview() -> None:
    env = compile_meta("transform", _transform_spec())
    assert env["compiled"]["mode"] == "rules"
    preview = transform.preview(env)
    assert "该事项" in preview["after"]
    assert "--- before" in preview["diff"]


def test_transform_suggestion_apply_via_core() -> None:
    draft = nf_core.call_ok("draft-create", {"title": "学术稿", "text": "这个事儿挺好的，但是我觉得吧，咱们得再琢磨琢磨。"})
    block_id = draft["blocks"][0]["id"]
    out = transform.apply_to_draft(_transform_spec(), draft, block_id, apply=True)
    assert out["result"]["ok"] is True
    applied = out["draft"]
    text = next(b["text"] for b in applied["blocks"] if b["id"] == block_id)
    assert "该事项" in text and "这个事儿" not in text
    assert applied["digest"] != draft["digest"]


def test_transform_model_mode_needs_result() -> None:
    spec = _transform_spec()
    spec.pop("replacements")
    spec.pop("forbid")
    spec.pop("require")
    spec.pop("max_sentence_chars")
    spec["prompt_id"] = "p-academic"
    env = compile_meta("transform", spec)
    assert env["compiled"]["mode"] == "model"
    with pytest.raises(AppError) as exc:
        transform.apply_rules(spec, "原文")
    assert exc.value.code == "NF-E-003"


def test_registry_install_rollback_verify(tmp_path) -> None:
    reg = MetaRegistry(tmp_path / "meta")
    reg.install("block", _block_spec("1.0.0"))
    reg.install("block", _block_spec("1.1.0"))
    assert reg.versions("block", "blk-case-card") == ["1.0.0", "1.1.0"]
    assert reg.resolve("block", "blk-case-card")["version"] == "1.1.0"
    rolled = reg.rollback("block", "blk-case-card")
    assert rolled["version"] == "1.0.0"
    assert reg.verify()["ok"] is True


def test_registry_pack_roundtrip(tmp_path) -> None:
    src = MetaRegistry(tmp_path / "src")
    src.install("block", _block_spec())
    src.install("transform", _transform_spec())
    pack = src.export_pack("mpk-demo")
    assert pack["schema"] == "nf-meta-pack/1"

    dst = MetaRegistry(tmp_path / "dst")
    result = dst.import_pack(pack)
    assert result["count"] == 2
    assert dst.resolve("block", "blk-case-card")["id"] == "blk-case-card"

    tampered = json.loads(json.dumps(pack))
    tampered["items"][0]["spec"]["title"] = "改过的标题"
    with pytest.raises(AppError) as exc:
        dst.import_pack(tampered)
    assert exc.value.code == "NF-E-003"
