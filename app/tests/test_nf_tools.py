"""`app/nf-tools.json` 是生成物：必须由 dispatch（代码面）与 CLI.md §3（文档面）重建。

为什么（整合执行包 W1 路线乙）：0.3.7 A 收口缺 `nf-tools.json`——op 面此前散落在 CLI 文档表、
`dispatch` match、MCP/安卓/JNA 各自接入三处；谁新增 op 都可能漏改一处。本测试把「清单 == 代码」
钉成判据：手改清单、漏登记 op、把写 op 标成只读，三种漂移都判红。

纪律：改清单先改 `scripts/nf_tools.py`（或它读的两个真源），再 `--write` 重生成。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import nf_tools  # noqa: E402

WRITE_WORDS = ("import", "export", "apply", "merge", "append", "write", "create",
               "freeze", "repair", "fuse", "run", "keygen", "migrate", "add", "rotate",
               "revoke", "journal", "incremental")

#: 名字带写语义词、但实现确为只读的 op（逐条读过实现，不是放水）：
#: - `ai-run-verify`：校验 AI 运行记录，不落盘；
#: - `export-accessible`：只对 sdir 做无障碍校验并回报告（build_run_export.rs）；
#: - `import-sniff`：识别格式，不导入；
#: - `migrate-plan`：只产迁移计划，`migrate-apply` 才写。
# 名字里像写、实际不落盘的 op：
# - ai-run-verify / migrate-plan：只算计划与校验，不写文件；
# - edit-append：追加的是「返回的日志数组」，写盘由调用方决定（核心不碰 FS）。
# - assemble-dry-run / dry-run-compare：V6-02 干跑是纯预报（nf-dry-run/1），不写盘、不建 run；
#   名字里的 assemble/run 是「装配计划」不是「执行」。
READ_NAME_EXCEPTIONS = frozenset({"ai-run-verify", "export-accessible", "import-sniff", "object-export-verify",
                                  "migrate-plan", "edit-append", "draft-create", "suggestion-apply",
                                  # V6-47 action-journal 是只读查看 append-only journal（写 journal 的是 preview/apply/undo/redo/reject/session-undo）
                                  "action-journal",
                                  "draft-merge", "outline-apply", "sync-export", "sync-merge", "sync-apply",
                                  "order-record-run", "assemble-dry-run", "dry-run-compare",
                                  "address-parse", "address-resolve", "address-index", "address-alias-add",
                                  # V6-16 run-lock-build/verify/upgrades/apply-upgrades 是只读计算/校验（不改锁、不写盘）；
                                  # 真正写锁的只有 run-lock-change（fs_write）。
                                  "run-lock-build", "run-lock-verify", "run-lock-upgrades", "run-lock-apply-upgrades",
                                  # V6-42：regression-run 是只读执行（不写 root；仅系统临时目录导出并清理；写 root 只走显式 regression-*-save）
                                  "regression-run",
                                  # V6-53：task-package-run-result 是只读（由已复核 V6-51 local-run 计算 nf-task-result/1 对象，不写盘、不确认；写面是 export/import-result/confirm）
                                  "task-package-run-result",
                                  # Phase1 V7 只读：名字含写语义词但确为只读 list 的（导出/冻结/合并/修复/重放都是读列表，不改写）
                                  "multiform-export-list", "order-freeze-list", "order-merge-list",
                                  "repair-list", "run-replay-list",
                                  # Phase1 第四批：card-writeback-verify 是只读校验（名字含 write）
                                  "card-writeback-verify",
                                  # Phase1 第五批：export-checksum list/verify 为只读清单/校验（名字含 export）
                                  "export-checksum-list", "export-checksum-verify",
                                  # Phase1 自动只读批次：multiform-export-verify 是只读校验（名字含 export）
                                  "multiform-export-verify",
                                  # Phase1 自动只读 B：名字含写语义词但实测成功且 root 零写的只读命令
                                  "content-branch-merge-preview", "content-branch-merge-show", "card-writeback-show"})
# address-* 是 V6-07 只读地址解析/索引（address 含 add 被词法误伤）；address-alias-add 只在返回的别名表里追加记录，写盘由 address_cmd 控制面做。


def _payload() -> dict:
    return nf_tools.build(ROOT)


def test_manifest_covers_dispatch_exactly() -> None:
    names = [o["name"] for o in _payload()["ops"]]
    # V6-14：Python 面 op（PY_OPS）不经 Rust dispatch，但也入同一工具清单/registry/MCP。
    expected = sorted(set(nf_tools.parse_dispatch(ROOT)) | set(nf_tools.PY_OPS))
    assert names == expected, "清单与 dispatch ∪ PY_OPS 的 op 集合不一致"


def test_committed_file_is_regenerable() -> None:
    want = nf_tools.render(_payload())
    got = (ROOT / "app" / "nf-tools.json").read_text(encoding="utf-8")
    assert got == want, "app/nf-tools.json 与生成结果不一致（请跑 python scripts/nf_tools.py --write）"


def test_generation_is_deterministic() -> None:
    assert nf_tools.render(_payload()) == nf_tools.render(_payload())


def test_every_op_has_classified_side_effect() -> None:
    payload = _payload()
    assert payload["side_effects"]["unknown"] == 0, "有 op 未分类副作用（不许默认只读）"
    for op in payload["ops"]:
        assert op["side_effect"] in nf_tools.SIDE_EFFECTS


def test_read_ops_do_not_carry_write_words() -> None:
    bad = [o["name"] for o in _payload()["ops"]
           if o["side_effect"] == "none" and o["name"] not in READ_NAME_EXCEPTIONS
           and any(w in o["name"] for w in WRITE_WORDS)]
    assert not bad, "只读 op 名里出现写语义词，可能误分类：%s" % bad


def test_undocumented_ops_reported_not_invented() -> None:
    payload = _payload()
    doc = nf_tools.parse_doc(ROOT)
    undocumented = [o["name"] for o in payload["ops"] if not o["documented"]]
    assert undocumented == payload["undocumented"]
    assert set(undocumented) == (set(nf_tools.parse_dispatch(ROOT)) | set(nf_tools.PY_OPS)) - set(doc)
    reg = json.loads((ROOT / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    reg_by = {e["name"]: e for e in reg["entries"]}
    for op in payload["ops"]:
        if not op["documented"]:
            entry = reg_by[op["name"]]
            fields = op["request_fields"]
            if fields:
                # 不是凭空补：必须来自 core handler 静态补录，并与 registry 投影一致。
                assert entry["input_schema"].get("x-schema-source") == "core-handler"
                assert fields == list(entry["input_schema"]["properties"].keys())
            else:
                assert not entry["input_schema"].get("properties")


def test_digest_matches_ops() -> None:
    payload = _payload()
    assert payload["digest"] == json.loads(nf_tools.render(payload))["digest"]
    assert len(payload["digest"]) == 64
