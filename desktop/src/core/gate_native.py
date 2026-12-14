#!/usr/bin/env python3
"""门禁的**原生结构面** check（check1 / check3）——纯文件在场与文本落点判定。

为什么单独成层（2026-10-15）
----------------------------
`core/gate_engine.py` 触及本仓 `code_metrics` 的**新文件模块行数上限 800** 与「既有件冻结值」
两道闸门。把这两条**纯结构、无外部依赖**的判定搬出来，既让引擎回到限内，也让
「结构面」与「编排面」职责分开：

- 本模块只做「逐条对照 verify.sh 的路径清单与不变式字样」；
- 文案/banner 仍从 `verify.sh` 现读（`gate_labels`），**不手抄**——手抄必然漂移
  （第一版手抄时 check27 等几条立刻与真源不符，被差分测试当场抓出）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


PASS, FAIL, WARN = "PASS", "FAIL", "WARN"

#: 官方核心 13 件（`07 §1` 清单，与 verify.sh 的 core13 逐条对应）。
CORE13: tuple = (
    "04_模块库/世界类/M08_环境状态.md",
    "04_模块库/事件类/M06_流程状态机.md",
    "04_模块库/事件类/M12_模板检索库.md",
    "04_模块库/事件类/M13_实体交互.md",
    "04_模块库/事件类/M20_知识条目库.md",
    "04_模块库/事件类/M22_事件编排.md",
    "04_模块库/技术文档类/M90_结构装配.md",
    "04_模块库/通用类/M00_数据槽总线.md",
    "04_模块库/通用类/M10_节拍推进.md",
    "04_模块库/通用类/M23_可见性边界.md",
    "04_模块库/通用类/M24_规则组合.md",
    "04_模块库/通用类/M50_调度器.md",
    "04_模块库/通用类/M80_输出质检门.md",
)

def check1(verify_text: str, root: Path) -> list[Any]:
    """check1：官方核心目录结构。逐条对照 verify.sh:101-134 的路径清单与文案。"""
    out: list[Any] = []
    err = 0
    for f in ("01_核心协议.md", "02_联动注册表.md", "06_Agent执行协议.md",
              "07_官方核心出厂与社区预设导航.md", "README.md", "LICENSE"):
        if not (root / f).is_file():
            out.append((FAIL, "根级缺失: {}".format(f))); err = 1
    for p in ("P00_通用文档生成管线.md", "P01_标准管线.md", "P90_结构装配管线.md"):
        if not (root / "03_管线库" / p).is_file():
            out.append((FAIL, "03 缺官方管线文件: {}".format(p))); err = 1
    for f in CORE13:
        if not (root / f).is_file():
            out.append((FAIL, "04 缺核心模块: {}".format(f))); err = 1
    if not (root / "05_资产库" / "README.md").is_file():
        out.append((FAIL, "05_资产库缺总 README")); err = 1
    if not (root / "05_资产库" / "用户自定义").is_dir():
        out.append((FAIL, "05 缺 用户自定义 扩增槽目录")); err = 1
    if err == 0:
        out.append((PASS, "根级 6 件；03 官方三管线（P00/P01/P90）；"
                          "04 核心 13 件逐件在场；05=README+用户自定义"))
    return out


def _decl_block(verify_text: str, num: int):
    """取 checkN 的 DECLS 行与 ok 文案（verify.sh 仍是唯一真源）。"""
    import re
    m = re.search(r"^check%d\(\)\{(.*?)^\}" % num, verify_text, re.M | re.S)
    body = m.group(1) if m else ""
    block = re.search(r"<<'DECLS'\n(.*?)\nDECLS", body, re.S)
    rows = []
    if block:
        for line in block.group(1).splitlines():
            cells = line.split("\t")
            if len(cells) >= 4:
                rows.append(cells[:4])
    okm = re.search(r"\bok '([^']*)'", body)
    return rows, (okm.group(1) if okm else "")


def _check_decl(verify_text: str, num: int, root: Path) -> list[Any]:
    """通用 DECLS 判定（token / file / dir；行格式 = 类型\t路径\t判据\t失败文案）。"""
    rows, pass_line = _decl_block(verify_text, num)
    out: list[Any] = []
    for kind, rel, need, msg in rows:
        path = root / rel
        if kind == "token":
            ok = path.is_file() and need in path.read_text(encoding="utf-8", errors="replace")
        elif kind == "file":
            ok = path.is_file()
        elif kind == "dir":
            ok = path.is_dir()
        else:
            continue
        if not ok:
            out.append((FAIL, msg))
    if not out and pass_line:
        out.append((PASS, pass_line))
    return out



def check8(verify_text: str, root: Path) -> list[Any]:
    """check8：社区资产行数溯源（基线可重签；成功文案拼实时 SUMMARY）。"""
    from core import asset_line_baseline as alb

    issues, warns, stats = alb.verify(str(root))
    out: list[Any] = [(WARN, w) for w in warns]
    if issues:
        out.append((FAIL, "社区资产行数溯源不符——《" + " ".join(str(i) for i in issues[:3])))
        return out
    lines = stats.get("lines") or {}
    files = stats.get("files") or {}
    summary = " / ".join("%s %d 文件 %d 行" % (p, files.get(p, 0), lines.get(p, 0))
                         for p in sorted(lines)) or \
              "无在场社区包（基线 %d 包在册）" % stats.get("baseline", 0)
    out.append((PASS, "行数溯源一致（基线可重签）：" + summary))
    return out




def check2(verify_text: str, root: Path) -> list[Any]:
    """check2：重号 ID 全限定·官方层（逐字对齐 verify.sh:312-336）。"""
    import re

    out: list[Any] = []
    err = 0
    for rel, msg in (("04_模块库/通用类/M10_节拍推进.md", "缺 通用类/M10_节拍推进.md"),
                     ("04_模块库/事件类/M22_事件编排.md", "缺 事件类/M22_事件编排.md")):
        if not (root / rel).is_file():
            out.append((FAIL, msg)); err = 1
    for mid in ("M10", "M22"):
        n = len(list((root / "04_模块库").rglob(mid + "_*.md")))
        if n != 1:
            out.append((FAIL, "04 内 %s 文件应 1 件（仅%s:%s），实为 %d"
                        % (mid, "通用" if mid == "M10" else "事件", mid, n))); err = 1
    reg = (root / "02_联动注册表.md").read_text(encoding="utf-8", errors="replace")
    for token in ("通用:M10", "事件:M22"):
        if token not in reg:
            out.append((FAIL, "注册表缺限定 ID: %s" % token)); err = 1
    cat = re.compile(r"通用|生存|情感|事件")
    m10 = re.compile(r"(^|[^0-9])M10([^0-9]|$)")
    m22 = re.compile(r"(^|[^0-9])M22([^0-9]|$)")
    for name in ("02_联动注册表.md", "06_Agent执行协议.md",
                 "07_官方核心出厂与社区预设导航.md"):
        bad = 0
        for line in (root / name).read_text(encoding="utf-8", errors="replace").splitlines():
            has10, has22 = bool(m10.search(line)), bool(m22.search(line))
            if (has10 or has22) and not cat.search(line) and not (has10 and has22) \
                    and "☐" not in line:
                bad += 1
        if bad:
            out.append((FAIL, "%s 含 %d 处未类别限定的 M10/M22 引用" % (name, bad))); err = 1
    if err == 0:
        out.append((PASS, "04 核心两重号在场（M10/M22 各 1 件）；02 注册两限定 ID；02/06/07 全类别前缀限定"))
    return out


def check4(verify_text: str, root: Path) -> list[Any]:
    """check4：可见性边界（DECLS 通用判定）。"""
    return _check_decl(verify_text, 4, root)


def check5(verify_text: str, root: Path) -> list[Any]:
    """check5：质检门（DECLS 通用判定）。"""
    return _check_decl(verify_text, 5, root)


def check6(verify_text: str, root: Path) -> list[Any]:
    """check6：入口导航（DECLS 通用判定）。"""
    return _check_decl(verify_text, 6, root)





def check38(verify_text: str, root: Path) -> list[Any]:
    """check38：出口自动化六子扫描（自述数字/他证/GEO/FDE/发布/接入）。"""
    import importlib
    import importlib.util

    subs = (
        ("repo_stats", "自述数字", "core"),
        ("interop_thirdparty", "他证通道", "scripts/interop_thirdparty_kit.py"),
        ("geo_export", "GEO 出口", "scripts/geo_export.py"),
        ("fde_sample", "FDE 样例", "scripts/fde_sample_run.py"),
        ("release_gate", "发布编排", "core"),
        ("integrations", "接入面", "core"),
    )
    out: list[Any] = []
    err = 0
    for mod, label, where in subs:
        try:
            if where == "core":
                m = importlib.import_module("core." + mod)
            else:
                spec = importlib.util.spec_from_file_location(mod, str(root / where))
                m = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(m)
            issues, _stats = m.check(".")
        except Exception as exc:  # noqa: BLE001 —— 子扫描异常即 FAIL
            issues = ["%s 子扫描异常：%s" % (label, exc)]
        if issues:
            out.append((FAIL, "%s 出口面不一致——%s" % (label, " ".join(str(i) for i in issues[:2]))))
            err = 1
        else:
            out.append((PASS, "出口面全绿：%s（check38 子扫描）" % label))
    if not err:
        out.append((PASS, "出口自动化门禁全绿（check38：自述数字 + 他证通道 + GEO 出口 + FDE 样例 + 发布编排 + 接入面 六子扫描）"))
    return out

def check49(verify_text: str, root: Path) -> list[Any]:
    """check49：双平面边界（两个脚本模式：--json 与 --check）。"""
    import re

    from core import gate_inproc

    m = re.search(r"^check49\(\)\{(.*?)^\}", verify_text, re.M | re.S)
    body = m.group(1) if m else ""
    oks = re.findall(r"\bok '([^']*)'", body)
    out: list[Any] = []
    script = root / "scripts" / "check_independence.py"
    c1, o1 = gate_inproc.run_script(script, root, "check49", argv=["--json"])
    if c1:
        out.append((FAIL, "双平面边界校验异常——" + gate_inproc.tail(o1, 3)))
    elif oks:
        out.append((PASS, oks[0]))
    c2, o2 = gate_inproc.run_script(script, root, "check49", argv=["--check"])
    if c2:
        out.append((FAIL, "边界报告不可复算——" + gate_inproc.tail(o2, 2)))
    elif len(oks) > 1:
        out.append((PASS, oks[1]))
    return out

def check3(verify_text: str, root: Path) -> list[Any]:
    """check3：五条不变式落点。对照 verify.sh:161-173。"""
    out: list[Any] = []
    doc = (root / "01_核心协议.md").read_text(encoding="utf-8", errors="replace")
    err = 0
    for s in ("三正交分离", "核心固定", "通信契约", "数据隔离", "真相唯一"):
        if s not in doc:
            out.append((FAIL, "01 §5 缺不变式: {}".format(s))); err = 1
    for q in ("asset_get", "asset_query", "asset_match", "asset_roll", "asset_register"):
        if q not in doc:
            out.append((FAIL, "I4 五接口缺: {}".format(q))); err = 1
    if not ("M50" in doc and "M80" in doc):
        out.append((FAIL, "I2 核心固定缺 M50/M80 字样")); err = 1
    if err == 0:
        out.append((PASS, "I1-I5 五条不变式 + I4 五接口 + I2 核心锚点全部落于 01 §5"))
    return out


__all__ = ["CORE13", "check1", "check3"]

