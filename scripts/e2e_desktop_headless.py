#!/usr/bin/env python3
"""宁封子桌面端到端 headless 冒烟断言（C7 · T3-1 端到端测试入 CI，缺口⑩闭环）。

CI 用法：python3 scripts/e2e_desktop_headless.py
前置：仓库完整 checkout（04_模块库 / 03_管线库 / community 在库）；无需 GUI、
      无需任何端壳生成物——本脚本直驱 desktop core 层真实链路
      （Store / parser / validator / generator / pipeline_loader，与 GUI 共用同一 core）。

覆盖真实链路：
  装载官方核心 13 件（04_模块库 分类子目录逐文件 parse_module → Store.save_module）
  + 组合包「组合包-数据管线」借阅的 4 个域包模块（合成数据生成/数据采集与清洗/
    评测基准与排行榜/预训练与继续预训练 各 M01/M02，共 8 件）
  → 装载 P108 组合包-数据管线装配流管线（load_pipeline_file，YAML frontmatter）
  → 按层装配（M00@P00 / 4×M01@P40 / 4×M02@P60 / M80@P80，层位精确匹配）
  → check_assembly 装配检查（核心锚点齐全）
  → generate_document 生成文档（层头/模块块/source.md 全文标题提升）
  → 产物断言（文件在场 + 层头 + 模块块 full_id 锚点 + 层序）
任一断言失败 → exit 1（CI 门禁）；全部通过 → exit 0。
"""
import glob
import os
import shutil
import sys
import tempfile

# Windows GBK 控制台兼容：stdout 强制 UTF-8（print ✓ 在 cp936 下抛 UnicodeEncodeError）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 仓库根
sys.path.insert(0, os.path.join(ROOT, "desktop", "src"))

# 临时 NF_HOME（Store 构造即建 modules/assets/presets/cache 目录）。
# 下一行会对它做**递归删除**，故落点先过统一闸门（判据 = core.paths，单一真相源）：
# 渗透实证 F-10 —— 原实现把 NF_TEST_HOME 原样当删除目标，`=~`/`=<仓库根>`/`=/` 时会
# 静默递归删除主目录/仓库/盘根（本脚本 CI 每次 push 都跑），与 AGENTS.md 的 rm -rf 红线冲突。
from core import atomic_write  # noqa: E402  —— 产物落盘走统一原子写（2026-10-01）
from core import paths as nf_paths  # noqa: E402  —— 须在 sys.path 就绪之后导入

HOME = nf_paths.guard_recursive_delete_target(
    os.environ.get("NF_TEST_HOME", ""), root=ROOT,
    default=os.path.join(tempfile.gettempdir(), "nf_e2e_home"), label="NF_TEST_HOME")
shutil.rmtree(HOME, ignore_errors=True)
os.makedirs(HOME, exist_ok=True)

from core.generator import generate_document  # noqa: E402
from core.parser import parse_module  # noqa: E402
from core.pipeline_loader import load_pipeline_file  # noqa: E402
from core.storage import Store  # noqa: E402
from core.validator import check_assembly  # noqa: E402

MODULE_LIB = os.path.join(ROOT, "04_模块库")
BORROW_PKGS = ("合成数据生成域包", "数据采集与清洗域包",
               "评测基准与排行榜域包", "预训练与继续预训练域包")
PIPE_PATH = os.path.join(ROOT, "community", "组合包-数据管线", "pipelines",
                         "P108_组合包-数据管线装配流管线.md")
OUT_MD = os.path.join(HOME, "ci_e2e_out.md")

failures: list = []


def check(name: str, cond: bool, detail: str = ""):
    if cond:
        print(f"  ✓ {name}")
    else:
        print(f"  ✗ FAIL: {name}" + (f" —— {detail}" if detail else ""))
        failures.append(name)


store = Store(home=HOME)

# ---- [1] 装载官方核心模块（04_模块库 分类子目录 13 件）----
print("[1] 装载官方核心模块（04_模块库）")
core_files = sorted(glob.glob(os.path.join(MODULE_LIB, "*", "*.md")))
check("官方模块库文件数 = 13", len(core_files) == 13, f"实际 {len(core_files)}")
core_full_ids = []
for f in core_files:
    try:
        with open(f, encoding="utf-8") as fh:
            m = parse_module(fh.read())
    except Exception as e:  # noqa: BLE001 —— 任一文件解析失败即记 FAIL
        check(f"parse_module({os.path.basename(f)})", False, repr(e))
        continue
    store.save_module(m)
    core_full_ids.append(m.full_id)
    print(f"    · {os.path.relpath(f, MODULE_LIB)} → {m.full_id} @{m.layer}")
check("官方核心注入 13 件", len(core_full_ids) == 13,
      f"实际 {len(core_full_ids)}")
for anchor in ("通用类:M00", "通用类:M80"):
    check(f"核心锚点 {anchor} 已注入", anchor in core_full_ids)

# ---- [2] 装载组合包借阅的域包模块（4 包 × 2 = 8 件）----
print("[2] 装载组合包借阅模块（4 域包 × M01/M02）")
borrowed = []
for pkg in BORROW_PKGS:
    for f in sorted(glob.glob(os.path.join(ROOT, "community", pkg, "modules", "*.md"))):
        with open(f, encoding="utf-8") as fh:
            m = parse_module(fh.read())
        store.save_module(m)
        borrowed.append(m)
        print(f"    · {pkg}/{os.path.basename(f)} → {m.full_id} @{m.layer}")
check("借阅模块注入 8 件", len(borrowed) == 8, f"实际 {len(borrowed)}")
want_layers = {
    "合成数据生成类:M01": "P40", "合成数据生成类:M02": "P60",
    "数据采集与清洗类:M01": "P40", "数据采集与清洗类:M02": "P60",
    "评测基准与排行榜类:M01": "P40", "评测基准与排行榜类:M02": "P60",
    "预训练与继续预训练类:M01": "P40", "预训练与继续预训练类:M02": "P60",
}
got = {m.full_id: m.layer for m in borrowed}
check("借阅模块 full_id/layer 与管线层位一致", got == want_layers, f"实际 {got}")

# ---- [3] 装载 P108 组合包-数据管线装配流管线 ----
print("[3] 装载 P108 组合包-数据管线装配流管线")
p108 = load_pipeline_file(PIPE_PATH)
check("P108 管线解析成功", p108 is not None)
if p108:
    check("P108 id/name",
          p108.id == "P108" and p108.name == "组合包-数据管线装配流",
          f"实际 {p108.id} · {p108.name}")
    check("P108 九层骨架", len(p108.layer_ids) == 9, f"实际 {p108.layer_ids}")
    l40 = p108.layer("P40")
    l60 = p108.layer("P60")
    p40_allowed = list(l40.allowed_modules) if l40 else []
    p60_allowed = list(l60.allowed_modules) if l60 else []
    want40 = ["合成数据生成:M01", "数据采集与清洗:M01",
              "评测基准与排行榜:M01", "预训练与继续预训练:M01"]
    want60 = ["合成数据生成:M02", "数据采集与清洗:M02",
              "评测基准与排行榜:M02", "预训练与继续预训练:M02"]
    check("P108 P40 allowed=4 借阅 M01",
          sorted(p40_allowed) == sorted(want40), f"实际 {p40_allowed}")
    check("P108 P60 allowed=4 借阅 M02",
          sorted(p60_allowed) == sorted(want60), f"实际 {p60_allowed}")

# ---- [4] 按层装配（M00@P00 / 4×M01@P40 / 4×M02@P60 / M80@P80）----
print("[4] 按层装配")
need = ["通用类:M00", "通用类:M80"] + sorted(want_layers)
installed = {m.full_id: m for m in store.list_modules()}
selected = []
for fid in need:
    m = installed.get(fid)
    check(f"装配项 {fid} 已安装", m is not None)
    if m:
        selected.append(m)
print("    装配清单：", [(m.full_id, m.layer) for m in selected])

# ---- [5] check_assembly 装配检查（核心锚点 M00/M80）----
print("[5] check_assembly 装配检查")
issues = check_assembly(selected, p108) if p108 else ["管线未就绪"]
check("check_assembly 无问题", issues == [], f"实际 {issues}")

# ---- [6] generate_document 生成文档 ----
print("[6] generate_document 生成文档")
title = "CI 端到端冒烟：组合包-数据管线装配流"
md, warns = generate_document(p108, selected, asset_pack=None, title=title)
check("warns 为空（层位精确匹配）", warns == [], f"实际 {warns}")
atomic_write.write_text(OUT_MD, md)
check("产物文件在场且非空",
      os.path.isfile(OUT_MD) and len(md) > 2000, f"md {len(md)} 字节")

# ---- [7] 产物断言（层头 / 模块块 full_id 锚点 / 标题提升 / 层序）----
print("[7] 产物断言")
has = lambda s: s in md  # noqa: E731
check("文档标题", has(f"# {title}"))
check("管线元信息行",
      has("> 管线：组合包-数据管线装配流（P108）｜ 模块 10 个"))
for hdr in ("## 层 P00 · 数据基座", "## 层 P40 · 行为决策",
            "## 层 P60 · 长期演变", "## 层 P80 · 输出呈现"):
    check(f"层头「{hdr}」", has(hdr))
check("P40 借阅说明随层头输出", has("借阅模块堆叠"))
check("P80 核心承载说明随层头输出", has("输出呈现"))
for m in selected:
    blk = f"### {m.full_id} · {m.name}（{m.layer}）"
    check(f"模块块「{blk}」", has(blk))
check("source 标题提升（M00）", has("### 模块 M00 · 数据槽总线"))
check("source 标题提升（合成数据生成 M01）",
      has("### 模块 合成数据生成:M01 · 合成数据生成口径登记"))
i00 = md.index("## 层 P00 · 数据基座")
i40 = md.index("## 层 P40 · 行为决策")
i60 = md.index("## 层 P60 · 长期演变")
i80 = md.index("## 层 P80 · 输出呈现")
check("层序 P00 < P40 < P60 < P80", i00 < i40 < i60 < i80,
      f"实际 {i00}/{i40}/{i60}/{i80}")

# ---- [8] v2.0.0 导出战例：IR → 质检门 → CCV3 导出（战略验收自动化段）----
print("[8] v2.0.0 导出战例（IR→quality_gate→export ccv3）")
from pathlib import Path  # noqa: E402

from core.composer import build_assembly  # noqa: E402
from core.exporter import export  # noqa: E402
from core.generator import render_ir  # noqa: E402
from core.quality_gate import run_gate  # noqa: E402

OUT_DIR = HOME  # 与 MD 同目录（NF_TEST_HOME 临时目录）
assemble_combo = build_assembly(store, p108, selected, include_references=True)
ir = render_ir(p108, assemble_combo, asset_pack=None, title=title)
gate = run_gate(ir)
check("质量门 ok（导出可放行）", gate.ok(),
      f"PASS {gate.n_pass}/WARN {gate.n_warn}/FAIL {gate.n_fail}")
eres = export(ir, "ccv3", dest_dir=OUT_DIR)
exported = {os.path.basename(f) for f in eres.files}
check("chara.json 已导出", "chara.json" in exported,
      f"files={sorted(exported)}")
import json as _json  # noqa: E402

chara = _json.loads(
    Path(OUT_DIR, "chara.json").read_text(encoding="utf-8"))
check("chara spec = chara_card_v3", chara.get("spec") == "chara_card_v3",
      f"spec={chara.get('spec')}")
world = _json.loads(Path(OUT_DIR, "world.json").read_text(encoding="utf-8"))
world_keys = "".join("".join(e.get("keys") or []) for e in world["entries"])
check("world 覆盖 8 个借阅模块（M01/M02 + 4 域包名）",
      all(t in world_keys for t in
          ("M01", "M02", "合成数据生成", "数据采集与清洗", "预训练与继续预训练")), "")
check("导出无未映射警告（不静默丢弃）", not eres.warnings,
      f"warnings={eres.warnings}")
check("world 条目已落盘", len(world["entries"]) == 8,
      f"{len(world['entries'])} 条")

# ---- 汇总 ----
stats = store.stats()
check("Store 模块总数 = 21（官方13 + 借阅8）",
      stats["modules"] == 21, f"实际 {stats}")
print(f"\n[统计] Store: {stats}")
print(f"[产物] {OUT_MD}（{len(md)} 字节）")
if failures:
    print(f"\n✗ E2E DESKTOP HEADLESS FAILED"
          f"（{len(failures)} 项断言失败）：{failures}")
    sys.exit(1)
print("\n★ E2E DESKTOP HEADLESS PASSED ✓"
      "（官方13件 + 4域包借阅8件 + P108 → 装配 → 生成 → 导出 断言全绿）")
sys.exit(0)
