"""44 · 需求 → 自组装编排（内部闭环）：需求文本 → 装配计划 → 成品机器验收。

战略口径（STRATEGY §一/§三）：用户提需求自组装是 AI 通道的最终价值；本模块把
「需求→选包→取件→成品自检」做成可复现的内部编排：
1. plan(requirement)  需求关键词 → 预设包/管线 + 取件清单（模块/管线/资产）
2. check(output_md, plan) 对成品做机器验收：八段骨架在场、编号在装配允许集、
   决策句带引用、无编造编号（对齐 execution_drill R1/R3/R4 口径）。

封闭期内不引外部 AI 实测；成品验收用仓库内真实战例（完整版样本）做回归样本。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core import json_doc

_ROOT = Path(__file__).resolve().parents[3]

#: 需求关键词 → 官方预设（包 id / 管线 id）
DOMAIN_MAP = [
    (["旧样本", "生存", "生存流"], ("legacy-sample-a", "P03")),
    (["叙事", "情感", "恋爱", "毕业"], ("legacy-sample-a", "P02")),
    (["轻混", "组合", "混搭"], ("legacy-combo", "P04")),
    (["通用核心", "核心基础"], ("通用核心基础包", "P05")),
    (["技术文档", "techdoc", "文档工厂"], ("技术文档域包", "P06")),
]

#: 未命中官方预设但足以判定“用户有具体自定义题材”的内容线索
CUSTOM_CUES = [
    "自定义", "权谋", "宫廷", "科幻", "都市", "悬疑", "恐怖",
    "修仙", "机甲", "冒险", "武侠", "末日", "星际", "盗墓", "权斗",
]

_SEG = re.compile(r"^##\s*([0-7])\s*\.", re.M)
_MODULE = re.compile(r"(?:[\u4e00-\u9fff]+:)?M\d{2,3}")
_DECISION = re.compile(r"(应|应该|必须|禁止|不得|下一步|输出|结论)")
#: 引文形态（§N / 第N节 / LN / 前缀:MN / N行）。与 round_drill._CITE 同源，由
#: desktop/tests/test_redos_patterns.py 的夹具判据钉住两者逐字相同（同一语义两处实现的老病）。
#: 那条 [0-9A-Za-z_]+: 分支必须带 \b 前缀（2026-10-10 审计 Y3，P1）：长串字母数字无冒号时
#: 引擎会对每个起点各回溯一遍 ⇒ O(n²)（实测 4k/16k/64k = 11/178/2832 ms）；\b 让起点只落在
#: 词首 ⇒ 线性。
_CITATION = re.compile(r"(§\s*\d+(?:[.-]\d+)*|第\s*\d+\s*(?:节|步|章)|L\d+|"
                       r"\b[0-9A-Za-z_]+:[MTP]\d{2,3}|\b\d{1,3}\b\s*行)")


def _official_core_ids() -> List[str]:
    reg = json_doc.load(_ROOT / "desktop/src/core/registry.json", dict, what="desktop/src/core/regi"
        "stry.json")
    return [str(m["id"]) for m in reg.get("modules", [])]


def _yaml_module():
    """PyYAML 模块（**惰性**入口，见 core.lazy_yaml）；缺依赖 → None。

    审计 Y6（P1）：本模块此前在函数里裸写 import yaml，缺 PyYAML 时直接抛 ModuleNotFoundError，
    一路冒成「内部错误：[blocked] yaml」——绕过了仓库为这件事专门做的 lazy_yaml 降级约定
    （出声一次 + 回退子集口径）。
    """
    from core import lazy_yaml
    return lazy_yaml.module()


def _package_module_sets() -> Dict[str, List[str]]:
    yaml = _yaml_module()
    if yaml is None:                     # 缺依赖：按降级约定返回空集（lazy_yaml 已出声并给指引）
        return {}
    sets: Dict[str, List[str]] = {}
    for proto in sorted((_ROOT / "community").glob("*/protocol.yaml")):
        try:
            data = yaml.safe_load(proto.read_text(encoding="utf-8"))
            pkg = (data.get("package") or {}).get("id")
            mids = [(data.get("package") or {}).get("module_id_range") or []]
            if pkg:
                sets[str(pkg)] = [str(x) for x in mids[0]]
        except Exception:  # nosec B110/B112 —— 尽力而为：跳过不可读/不可解析项；该类缺口由对应门禁与 AUD-0016 静默跳过清单另行报出
            continue  # best-effort 显式忽略（不可读/不可用属预期，由上层门禁另行报出）
    return sets


def clarify(requirement: str) -> Dict[str, Any]:
    """需求收敛漏斗：信息不足 → 澄清问句；足够 → 直接进 plan。"""
    req = requirement.strip()
    if not req:
        return {"status": "clarify", "requirement": req,
                "questions": ["请描述你要的世界：题材方向（如 旧样本生存/叙事样本/自定义）？"]}
    p = plan(req)
    if p["matched"] or any(cue in req for cue in CUSTOM_CUES):
        return {"status": "ready", "requirement": req, "plan": p,
                "questions": []}
    return {
        "status": "clarify",
        "requirement": req,
        "questions": [
            "① 题材方向：官方预设（旧样本生存/叙事样本/技术文档/轻混/通用核心）还是你的自定义题材？",
            "② 玩法主轴：生存/关系/成长/任务/探索……哪个是推进核心？",
            "③ 世界尺度：单个完整版世界，还是要跨预设组合？",
        ],
    }


def _dossier_status(plan_: Dict[str, Any], questions: Sequence[str]) -> str:
    if questions:
        return "澄清中（nf assemble 已抛问句，待回填）"
    return "custom 用户自定义流" if not plan_.get("matched") else "preset 预设匹配"


def _domain_line(plan_: Dict[str, Any]) -> str:
    if plan_.get("matched"):
        return "%s/%s" % (plan_.get("package"), plan_.get("pipeline"))
    return ("未命中官方预设 → 用户自定义（可借用包：%s）"
            % ("、".join(plan_.get("known_packages") or []) or "—"))


def dossier(requirement: str, plan_: Dict[str, Any],
            questions: Sequence[str] = (), answers: Sequence[str] = ()) -> str:
    """漏斗产出 → 需求档案（对齐 docs/需求收敛模板.md 八字段回填稿）。"""
    req = requirement.strip()
    status = _dossier_status(plan_, questions)
    lines = [
        "需求澄清稿",
        "1. 一句话需求：%s" % req,
        "2. 背景与痛点：（待回填——为什么现在做 / 现有哪一环断了）",
        "3. 谁消费（决策人 / 外部方）：（待确认——作者 / agent 用户）",
        "4. 范围边界（做 / 不做）：%s" % status,
        "   领域判定：%s" % _domain_line(plan_),
        "   取件模块：%s" % "、".join(plan_.get("fetch_modules") or []),
        "5. 验收标准（可测断言）：nf assemble \"%s\" --check <out.md> 期望 PASS"
        "（八段骨架 / 编号在装配允许集 / 决策句带引用）" % req,
        "6. 风险与未知：关键词识别有界（未命中 ≠ 不适配，需回填确认）；"
        "用户自定义件须先落库登记（M91-M99 或 <独占类别>:Mxx 类内段 / 资产 900+ / 新 Pxx 避让层位 i"
            "d）验收才认；"
        "外部实证按 STRATEGY 封闭期冻结（外部素材缺位，首例待回填）",
        "7. 涉及协议 / 文件：docs/agent/agent_组装指令包_v0.2.md；%s 管线件；"
        "装配计划允许集 %d 模块；community/模板制作指令包.md（如需建自定义件）"
        % ("、".join(plan_.get("pipeline_files") or []) or "（待定）",
           len(plan_.get("allowed_module_ids") or [])),
        "8. 素材引用：仓库内完整版样本 / 资产键表；外部素材无则如实声明",
    ]
    if questions:
        lines.append("待澄清（nf assemble 问句）：")
        lines += ["  · %s" % q for q in questions]
    if answers:
        lines.append("澄清回填（--answer，已并入需求与档案）：")
        lines += ["  · %s" % a for a in answers]
    return "\n".join(lines) + "\n"


def _preset_modules(pkg: Optional[str]) -> List[str]:
    proto = _ROOT / "community" / pkg / "protocol.yaml"
    if not proto.is_file():
        return []
    try:
        _y = _yaml_module()
        data = _y.safe_load(proto.read_text(encoding="utf-8")) if _y else {}
        return [str(x) for x in (data.get("package") or {}).get("module_id_range") or []]
    except Exception:  # 源包 protocol.yaml 不可读/坏件 ⇒ 按无 module_id_range 处理（缺项另报）
        return []


def _auto_modules(packages: Dict[str, Any], modules: List[str]) -> Tuple[List[str], List[str]]:
    for mids in packages.values():
        modules += mids
    return sorted(set(modules)), sorted(packages)


def _fetch_modules(modules: List[str]) -> List[str]:
    return modules or [str(x) for x in _official_core_ids()]


def _pipeline_files(pkg: Optional[str], pipeline: Optional[str]) -> List[str]:
    if not (pipeline and pkg):
        return []
    paths = (_ROOT / "community" / pkg / "pipelines").glob("%s*.md" % pipeline)
    return [p.relative_to(_ROOT).as_posix() for p in paths]


def plan(requirement: str) -> Dict[str, Any]:
    """需求 → 装配计划（预设包 + 取件清单）。"""
    req = requirement.strip()
    pkg: Optional[str] = None
    pipeline: Optional[str] = None
    for keys, hit in DOMAIN_MAP:
        if any(k in req for k in keys):
            pkg, pipeline = hit
            break
    modules: List[str] = _preset_modules(pkg) if pkg else []
    matched = bool(pkg)
    packages = _package_module_sets()
    if pkg is None or not matched:
        # 用户自定义/未命中：允许全域已登记模块（官方核心 + 各社区包），
        # 并给出自定义预留槽位；自定义件须先按模板落库登记，验收才认。
        modules, known = _auto_modules(packages, modules)
    else:
        known = [pkg]
    all_registered = _official_core_ids()
    for mids in packages.values():
        all_registered += mids
    allowed = sorted(set(all_registered))
    pipe_files = _pipeline_files(pkg, pipeline)
    return {
        "requirement": req,
        "matched": matched,
        "package": pkg,
        "pipeline": pipeline,
        "pipeline_files": pipe_files,
        "fetch_modules": _fetch_modules(modules),
        "allowed_module_ids": allowed,
        "known_packages": known,
        "status": "preset" if matched else "custom",
    }


_EXPL = ("残留", "不命中", "源编号", "未装配", "说明")
_NARRATIVE = {0, 1, 2}


def _skeleton_issues(output_md: str) -> Tuple[set, List[str]]:
    segs = {int(m.group(1)) for m in _SEG.finditer(output_md)}
    missing = [i for i in range(8) if i not in segs]
    if not missing:
        return segs, []
    return segs, ["八段骨架缺段：##%s" % ", ".join(str(i) for i in missing)]


def _mentioned_issue(tok: str, allowed: set, line: str) -> str:
    if tok in allowed or tok.split(":", 1)[-1] in {
            a.split(":", 1)[-1] for a in allowed}:
        return ""
    if any(k in line for k in _EXPL):
        return ""
    return "编造/越界编号：%s（全库允许集外，且非残留/不命中说明）" % tok


def _decision_issue(line: str, cur_seg: Any) -> List[str]:
    if cur_seg not in _NARRATIVE or line.strip().startswith(("-", "*", "|")):
        return []
    issues: List[str] = []
    for clause in re.split(r"[。！？；\n]+", line):
        clause = clause.strip()
        if not clause:
            continue
        if _DECISION.search(clause) and not _CITATION.search(clause) \
                and not _MODULE.search(clause):
            issues.append("无引用决策句：%s" % clause[:60])
    return issues


def check(output_md: str, plan_: Dict[str, Any]) -> Tuple[List[str], Dict[str, int]]:
    """成品机器验收：八段骨架 / 编号在允许集 / 决策句带引用 / 无编造编号。"""
    issues: List[str] = []
    segs, skel = _skeleton_issues(output_md)
    issues += skel
    allowed = set(plan_.get("allowed_module_ids") or [])
    mentioned = set()
    cur_seg = None
    in_code = False
    for line in output_md.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = _SEG.match(line)
        if m:
            cur_seg = int(m.group(1))
            continue
        for tok in _MODULE.findall(line):
            mentioned.add(tok)
            issue = _mentioned_issue(tok, allowed, line)
            if issue:
                issues.append(issue)
        issues += _decision_issue(line, cur_seg)
    stats = {
        "segments": len(segs),
        "modules_mentioned": len(mentioned),
        "allowed": len(allowed),
    }
    return issues, stats
