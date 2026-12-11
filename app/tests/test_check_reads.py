"""check 读面推导（`protocol/check_reads.json`）的判据。

这份映射是「影响闭包」的事实来源：某次改动会碰到哪些 check。它必须是**可复现的生成物**，
且抽出来的每条读面都得真的存在——否则选择器会把 check 漏掉（少跑 = 假绿）。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("check_reads", ROOT / "scripts" / "check_reads.py")
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MOD)

MAP = ROOT / "protocol" / "check_reads.json"


def _doc() -> dict:
    return json.loads(MAP.read_text(encoding="utf-8"))


def test_mapping_is_regenerable_from_verify_sh() -> None:
    """golden 口径：verify.sh 改了而映射没重生成，这里就红。"""
    assert MOD.render(MOD.derive()) == MAP.read_text(encoding="utf-8"), (
        "protocol/check_reads.json 与 verify.sh 不一致（请跑 python scripts/check_reads.py --write）"
    )


def test_every_check_is_covered() -> None:
    doc = _doc()
    numbers = sorted(int(k) for k in doc["checks"])
    assert numbers == list(range(1, 58)), f"check 覆盖不连续：{numbers[:5]}…{numbers[-5:]}"


def test_every_read_resolves() -> None:
    bad = []
    for key, rec in _doc()["checks"].items():
        for read in rec["reads"]:
            if not MOD._resolvable(read):
                bad.append(f"check{key}: {read}")
    assert not bad, "读面指向了不存在的路径（抽取噪音或已删除文件）：\n" + "\n".join(bad[:20])


def test_always_run_is_explicit_and_consistent() -> None:
    for key, rec in _doc()["checks"].items():
        assert rec["always_run"] is (not rec["reads"]), f"check{key} 的 always_run 与 reads 不一致"


def test_affected_includes_hits_and_always_run() -> None:
    doc = _doc()
    # check1 明读这份文件
    hits = MOD.affected(doc, ["03_管线库/P00_通用文档生成管线.md"])
    assert 1 in hits, hits
    # 没人读的路径：只剩 always_run（fail-closed：宁可多跑，不漏跑）
    always = sorted(int(k) for k, v in doc["checks"].items() if v["always_run"])
    none = MOD.affected(doc, ["docs/从来没有被任何-check-读过的文件.md"])
    assert none == always, (none, always)


def test_affected_matches_directories_as_prefixes() -> None:
    doc = _doc()
    # 读面是目录时，目录下的新文件也要算命中
    dir_reads = [
        (k, r) for k, rec in doc["checks"].items() for r in rec["reads"]
        if (ROOT / r).is_dir()
    ]
    assert dir_reads, "映射里应当存在目录级读面（如 03_管线库/）"
    key, read = dir_reads[0]
    probe = read.rstrip("/") + "/__probe__.md"
    assert int(key) in MOD.affected(doc, [probe])


def test_command_rendering_matches_affected(capsys) -> None:
    """`--command` 只是把同一份结果渲染成命令行；判定仍走 affected（同一函数）。"""
    doc = _doc()
    assert MOD.main(["--command", "03_管线库/P00_通用文档生成管线.md"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("bash verify.sh --only-check "), out
    rendered = [int(x) for x in out.strip().split()[-1].split(",")]
    assert rendered == MOD.affected(doc, ["03_管线库/P00_通用文档生成管线.md"])
