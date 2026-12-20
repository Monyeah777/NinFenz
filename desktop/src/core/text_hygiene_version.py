"""版本面词法：SemVer 2.0.0 体检与声明件版本值扫描（`core.text_hygiene` 的内聚子域）。

从 `core.text_hygiene` 拆出：本模块只管版本值（SemVer 词法 + 版本字段声明面真源扫描），
不依赖任何核心运行时模块；`text_hygiene` 重导出这里的名字以保持既有调用面不变。
"""
from __future__ import annotations

import os
import re

#: 版本面词法（SemVer 2.0.0 §9/§10）：数字标识不得有前导零、三段数字必填、
#: 预发布/构建标识只许 [0-9A-Za-z-]，空标识（如 `1.0.0-` 或 `1.0.0+`）非法。
_SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")


def semver_issue(value: str) -> str:
    """SemVer 2.0.0 词法体检 → 违规说明（空串 = 合规）。"""
    v = str(value or "").strip()
    if not v:
        return "版本为空"
    if _SEMVER.match(v):
        return ""
    if re.match(r"^\d+\.\d+\.\d+$", v):
        return "数字标识含前导零（SemVer §9：`01` 不是合法数字标识）"
    if re.match(r"^\d+\.\d+$", v):
        return "缺补丁号（SemVer 要求 MAJOR.MINOR.PATCH 三段）"
    if v.endswith(("-", "+")) or "-." in v or "+." in v:
        return "预发布/构建标识为空段（SemVer §9/§10）"
    return "不符合 SemVer 2.0.0 形态（修复指引：MAJOR.MINOR.PATCH[-prerelease][+build]）"


#: 版本字段声明面（真源 → 字段）：**域包内容版本**必须过 SemVer 词法。
#: 边界写明：资产槽位 `05_资产库/provenance.json: assets[].version` 是**自由槽版本**
#: （asset.schema.json 只约束 minLength），既有值 2 段（`1.0`）——属另一语义面，不入本判据；
#: 域包 `version` 是包内容版本（既有值全为 3 段 SemVer），故在此判定。
VERSION_SOURCES = (
    ("community/*/protocol.yaml", r'(?m)^\s*version:\s*"?([^"\s#]+)"?'),
)


def version_issues(root: str, issues: list[str]) -> int:
    """声明件里的 version 值过 SemVer 2.0.0 词法 → 检查数。"""
    import glob as _glob
    n_versions = 0
    for pattern, regex in VERSION_SOURCES:
        for path in sorted(_glob.glob(os.path.join(root, pattern))):
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for m in re.finditer(regex, text):
                value = m.group(1)
                n_versions += 1
                bad = semver_issue(value)
                if bad:
                    issues.append("%s 的版本值 %r 违规：%s（修复指引：按 SemVer 2.0.0 改写，"
                                  "破坏性变更须 bump 主版本并留迁移记录）" % (rel, value, bad))
    return n_versions


#: 旧私有名保留给既有调用面（re-export 别名）。
_version_issues = version_issues
