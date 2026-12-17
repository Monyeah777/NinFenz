"""V6-17 域包制作向导（nf-domain-pack-draft/1）。

给定结构化参数（域/类别/标题/编号前缀/计数）或现有包（复制），由带版本与 digest 的内置
模板 domain-pack-basic@1.0.0 生成 protocol.yaml + modules + pipelines + assets + samples +
README 的完整草案；编号先查重后分配；草案经既有域包校验器实跑（schema_lint / pipelinerun /
conformance_scan / protocol_wizard.self_check / pack_combo 组合投影）才算 validated；安装走
staging -> 原子改名 -> 本地 catalog（失败回滚）；既有 community/* 源包只读不改。

本模块是 V6-04 Python 面 op 的真源（PY_OPS / run_op），CLI scripts/nf.py domain-pack 与
MCP（mcp_ops）共用同一入口与同一 draft_digest。零第三方依赖（只用仓内既有 core.* + PyYAML）。
"""
from __future__ import annotations

import copy
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

DRAFT_SCHEMA = "nf-domain-pack-draft/1"
TEMPLATE_SCHEMA = "nf-domain-pack-template/1"
SAMPLE_SCHEMA = "nf-domain-pack-sample/1"
LIST_SCHEMA = "nf-domain-pack-list/1"
CATALOG_SCHEMA = "nf-domain-pack-catalog/1"
TEMPLATE_ID = "domain-pack-basic"
TEMPLATE_VERSION = "1.0.0"
TEMPLATE_DATE = "2026-12-17"
RENDERER = "domain-pack-basic/1"
STORE_DIR = "domain_packs"
KINDS = ("protocol", "module", "pipeline", "asset", "sample", "readme")
REQUIRED_KINDS = KINDS
PARAM_KEYS = ("domain", "category", "pack_id", "title", "module_prefix", "version",
              "license", "language", "description", "module_count", "pipeline_count",
              "asset_count", "sample_count")
PARAM_DEFAULTS: Dict[str, Any] = {
    "version": "0.1.0", "license": "未声明", "language": "zh-CN", "description": "",
    "module_count": 2, "pipeline_count": 1, "asset_count": 1, "sample_count": 1,
}
DRAFT_ID_RE = re.compile(r"^dpd_[0-9a-f]{16}$")
ID_RE = re.compile(r"^[一-鿿A-Za-z0-9][一-鿿A-Za-z0-9_.·-]{0,39}$")
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
EVENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
PIPELINE_ID_RE = re.compile(r"^P[0-9]{2,3}$")
MODULE_ID_RE = re.compile(r"^([^:]*:)?M[0-9]{2}$")
ASSET_KEY_RE = re.compile(r"^[A-Z0-9_]+$")
LANG_RE = re.compile(r"^[A-Za-z]{2,8}(-[A-Za-z0-9]{2,8})*$")
LAYER_ORDER = ("P00", "P10", "P20", "P30", "P40", "P50", "P60", "P70", "P80")
LAYER_NAMES = {"P00": "数据基座", "P10": "世界推进", "P20": "角色状态", "P30": "事件生产",
               "P40": "行为决策", "P50": "交互执行", "P60": "长期演变", "P70": "叙事素材",
               "P80": "输出呈现"}
LAYER_CORE_ALLOWED = {"P00": ["M00"], "P10": ["通用:M10"], "P20": ["M23"],
                      "P30": ["事件:M22", "M06", "M13"], "P50": ["M12"],
                      "P70": ["M20", "M24"], "P80": ["M80"]}
CORE_MODULES = ["M00", "通用:M10", "M50", "M80"]
VALIDATOR_LABEL = ("existing: schema_lint.scan(check28) + pipelinerun.sweep(pipeline-dryrun) + "
                   "conformance_scan.scan(check29) + protocol_wizard.self_check + "
                   "combo_workbench.project(pack_combo.combine)")


class WizardError(Exception):
    """带 code/fix/path/details 的向导错误（fail-closed）。"""

    def __init__(self, code: str, message: str, fix: str = "", path: str = "",
                 exit_code: int = 1, details: Any = None):
        super().__init__("%s %s" % (code, message))
        self.code = code
        self.message = message
        self.fix = fix
        self.path = path
        self.exit_code = int(exit_code)
        self.details = details

    def to_envelope(self) -> Dict[str, Any]:
        err: Dict[str, Any] = {"code": self.code, "message": self.message, "fix": self.fix}
        if self.path:
            err["path"] = self.path
        if self.details is not None:
            err["details"] = self.details
        return {"ok": False, "error": err, "exit": self.exit_code}


# ------------------------------------------------------------------ paths / canonical
def default_repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def default_data_root() -> Path:
    """与 V6-14 工作台同口径的数据根（NFSTUDIO_HOME > LOCALAPPDATA/NFStudio > XDG > home）。"""
    env = os.environ.get("NFSTUDIO_HOME")
    if env and env.strip():
        return Path(env).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA")
    if local and local.strip():
        return (Path(local) / "NFStudio").resolve()
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg and xdg.strip():
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _root_path(root: Optional[Any]) -> Path:
    return Path(root).expanduser().resolve() if root else default_data_root()


def _repo_path(repo: Optional[Any]) -> Path:
    return Path(repo).expanduser().resolve() if repo else default_repo_root()


def _now(at: Optional[str] = None) -> str:
    if at:
        return str(at)
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def canonical_digest(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _pretty(doc: Any) -> str:
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _atomic_write_text(path: Path, text: str) -> None:
    from core import atomic_write
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write.write_text(path, text)


def store_root(root: Optional[Any] = None) -> Path:
    return _root_path(root) / STORE_DIR


def drafts_dir(root: Optional[Any] = None) -> Path:
    return store_root(root) / "drafts"


def draft_path(root: Optional[Any], draft_id: str) -> Path:
    return drafts_dir(root) / (draft_id + ".json")


def installed_root(root: Optional[Any] = None) -> Path:
    return store_root(root) / "installed"


def staging_root(root: Optional[Any] = None) -> Path:
    return store_root(root) / "staging"


def catalog_path(root: Optional[Any] = None) -> Path:
    return store_root(root) / "catalog.json"


def local_repo_dir(root: Optional[Any] = None) -> Path:
    return store_root(root) / "local_repo"


def _check_draft_id(draft_id: Any) -> str:
    if not isinstance(draft_id, str) or not DRAFT_ID_RE.fullmatch(draft_id):
        raise WizardError("NF-DPW-002", "草案 id 不合法：%r（需 dpd_<16 位小写 hex>）" % (draft_id,),
                          fix="用 nf domain-pack list 查 dpd_... id", path="$.id", exit_code=2)
    return draft_id


# ------------------------------------------------------------------ built-in template texts
_TEMPLATE_FILES = [
    {"kind": "protocol", "path_pattern": "protocol.yaml",
     "description": "01 §6.1 protocol.yaml（schema v2；L1 声明；module_id_range/modules/mount_layers 与生成文件一致）"},
    {"kind": "module", "path_pattern": "modules/<stem>M{NN}_<title>.md",
     "description": "带 machine_contract 的模块文档（P40 口径登记 / P60 域报告汇总 / 扩展模块）"},
    {"kind": "pipeline", "path_pattern": "pipelines/<Pxxx>_装配流.md",
     "description": "九层 Pipeline 声明（P00–P80 层位，本域模块挂 P40/P60）"},
    {"kind": "asset", "path_pattern": "assets/<KEY>.md + assets/provenance.json",
     "description": "域口径资产与 provenance 台账（key/module/file/added）"},
    {"kind": "sample", "path_pattern": "samples/sample_{NN}.json",
     "description": "nf-domain-pack-sample/1 样例（inputs/outputs/events/provenance 明确）"},
    {"kind": "readme", "path_pattern": "README.md",
     "description": "人读速览（含包名、管线 id、资产数，check14 双源一致）"},
]
_TEMPLATE_PLACEHOLDERS = ["domain", "category", "pack_id", "title", "module_prefix", "version",
                          "license", "language", "description", "module_count", "pipeline_count",
                          "asset_count", "sample_count", "stage", "asset_keys", "draft_id"]

_TEXTS: Dict[str, str] = {
    "protocol": """# protocol.yaml — 第三方协议声明（@@PACK_ID@@）
# 由 nf domain-pack 向导按内置模板 @@TPL_ID@@@@TPL_VERSION@@ 生成（template digest: @@TPL_DIGEST@@）
# 依据 01 §6.1 Schema 模板骨架 + 02 §8.3 第三方协议登记；机读真相 = 本文件，人读速览 = README.md
protocol:
  schema_version: "2"
package:
  conformance: "L1"
  id: @@PACK_ID@@
  name: @@Q_TITLE@@
  version: @@Q_VERSION@@
  pipeline: @@PIPELINE_ID@@
  module_id_range:
@@MODULE_ID_LINES@@
  categories:
    - @@Q_CATEGORY@@
  dependencies:
    core_only: true
    core_modules: [M00, 通用:M10, M50, M80]
    cross_package: []
  references: []
  modules:
@@MODULE_DESC_LINES@@
  assets:
    count: @@ASSET_COUNT@@
    readme: README.md
  mount_layers:
@@MOUNT_LINES@@
""",
    "module": """# 模块 @@MODULE_ID@@ · @@MODULE_NAME@@

> 类别：@@CATEGORY@@｜来源：社区（@@PACK_ID@@，域包制作向导生成）｜挂载点：@@LAYER@@ @@LAYER_NAME@@（active，default）｜依赖：@@DEPS_TEXT@@｜发布：@@PUBLISH_TEXT@@｜状态：active
> 用途：@@MODULE_DESC@@

\u0060\u0060\u0060yaml
machine_contract:
  conformance: "L1"
  schema: "1"
  id: @@Q_MODULE_ID@@
  name: @@Q_MODULE_NAME@@
  category: @@Q_CATEGORY@@
  layer: @@LAYER@@
  inputs: [@@INPUTS@@]
  outputs: [@@OUTPUTS_Q@@]
  events:
    publish: [@@PUBLISH_Q@@]
    subscribe: [@@SUBSCRIBE_Q@@]
  interfaces: [@@INTERFACES_Q@@]
  io_types:
    outputs:
@@IO_OUTPUT_LINES@@
    inputs:
      M00: state
      M50: untyped
\u0060\u0060\u0060

## 1. 职责

@@MODULE_DUTY@@

域知识结构不写死在模块里：口径与资产分离（三正交分离，I1）；本模块只声明能力与契约。

## 2. 协议声明（01 §1 模块协议）

\u0060\u0060\u0060yaml
Module:
  id: @@Q_MODULE_ID@@
  name: @@Q_MODULE_NAME@@
  layer: @@LAYER@@
  inputs: [@@INPUTS@@]
  outputs: [@@OUTPUTS_Q@@]
  events:
    publish: [@@PUBLISH_Q@@]
    subscribe: [@@SUBSCRIBE_Q@@]
  core:
    assets: [@@ASSET_KEYS_Q@@]
    logic:
      读取: 读取本域口径资产与模块状态（模板生成起点，作者须以真实域知识补全）
      判定: 按口径条目逐项检查；缺项或越界发布冲突事件
      落槽: 写入 outputs 声明的数据槽
      发布: 全通过发布就绪事件；否则发布冲突事件
  replaceable: true
\u0060\u0060\u0060

## 3. 产出面（可机验）

| 产出 | 形态 | 说明 |
| --- | --- | --- |
| outputs 声明 | 数据槽 | @@OUTPUTS_TEXT@@ |
| 样例 | samples/*.json | 与 samples 的 inputs/outputs 对齐（见 samples/） |
| 资产 | assets/ | @@ASSET_KEYS_TEXT@@ |

## 4. 事件联动（机读契约）

- 发布：@@PUBLISH_TEXT@@；订阅：@@SUBSCRIBE_TEXT@@
- 事件名带本包唯一前缀（dp_@@SLUG@@_），避免与其他包同名事件冲突。

## 5. 边界与不宣称

- 本模块为向导模板生成的草案起点：契约结构可机检，但业务口径须由作者补全并经真实使用验证。
- 校验通过 ≠ 内容质量认证；不宣称模型能力或外部标准背书。
""",
    "pipeline": """# 管线 @@PIPELINE_ID@@ · @@PIPELINE_NAME@@

> 社区版「@@PACK_ID@@」使用的管线（域包制作向导按模板 @@TPL_ID@@@@TPL_VERSION@@ 生成；派生自 P00 通用骨架，九层位名沿用骨架）。
> 允许编号段固化（R2）：本包 allowed_modules 只含官方核心承载件与本包类内段编号；references=[] 零跨包零借阅。

\u0060\u0060\u0060yaml
Pipeline:
  id: @@PIPELINE_ID@@
  name: @@Q_PIPELINE_NAME@@
  structure:
    type: linear
    flow:
      - from: P00
        to: P10
      - from: P10
        to: P20
      - from: P20
        to: P30
      - from: P30
        to: P40
      - from: P40
        to: P50
      - from: P50
        to: P60
      - from: P60
        to: P70
      - from: P70
        to: P80
      - from: P80
        to: P00
        condition: =data_bus.round.phase == "roll"
  layers:
@@LAYERS_BLOCK@@
  dependencies:
    - from: P30
      to: P40
      reason: 候选内容是决策的输入
    - from: P40
      to: P50
      reason: 决策结果驱动装配
  tags: [域包, @@Q_DOMAIN@@, 向导生成]
\u0060\u0060\u0060

## 说明

- 九层位 P00–P80 沿用 03_管线库/P00_通用文档生成管线.md 骨架；本域模块挂载在 P40/P60（按模块 layer 声明，其他层留空）。
- 本管线为向导生成件：模板 @@TPL_ID@@@@TPL_VERSION@@；每条管线 id 由编号查重后分配。
""",
    "asset": """# 资产 @@ASSET_KEY@@ · @@ASSET_TITLE@@

> 包：@@PACK_ID@@｜版本 @@VERSION@@｜资产键：@@ASSET_KEY@@｜归属模块：@@ASSET_MODULE@@
> 由域包制作向导按模板 @@TPL_ID@@@@TPL_VERSION@@ 生成（template digest: @@TPL_DIGEST@@）。

## 条目

| 条目 | 名称 | 可机验判据 | 失效模式 |
| --- | --- | --- | --- |
| K01 | @@DOMAIN@@ 主口径 | outputs.items 含条目 id 与 basis 字段 | 缺项 / 判据为空 |
| K02 | @@DOMAIN@@ 冲突上报 | 越界或矛盾时必须发布冲突事件 | 静默忽略 |
| K03 | @@DOMAIN@@ 一致性复核 | 每次输出与资产条目逐项对账 | 口径与输出不一致 |

## 边界

- 本资产是模板生成的草案起点：条目为示例占位，不代表权威标准；真实域知识须由作者补全并自证。
""",
    "readme": """# @@TITLE@@

> 域包 @@PACK_ID@@ · 版本 @@VERSION@@ · 许可 @@LICENSE@@ · 语言 @@LANGUAGE@@
> 由 nf 域包制作向导按内置模板 @@TPL_ID@@@@TPL_VERSION@@ 生成（template digest @@TPL_DIGEST@@）；机读真相 = protocol.yaml，本文件为人读速览（check14 双源一致）。
> 简介：@@DESCRIPTION@@

## 1. 包速览

| 项 | 值 |
| --- | --- |
| 包 id | @@PACK_ID@@ |
| 管线 | @@PIPELINE_IDS_TEXT@@ |
| 模块 | @@MODULE_COUNT@@ 个：@@MODULE_IDS_TEXT@@ |
| 资产 | @@ASSET_COUNT@@ 个：@@ASSET_KEYS_TEXT@@ |
| 样例 | @@SAMPLE_COUNT@@ 个：@@SAMPLE_IDS_TEXT@@ |
| 来源 | @@SOURCE_TEXT@@ |

## 2. 文件清单

@@FILE_LIST_BLOCK@@

## 3. 校验与安装

- 生成后必须先经现有校验器实跑：nf domain-pack validate @@DRAFT_ID@@（schema_lint + pipelinerun + conformance_scan + protocol_wizard.self_check + pack_combo 组合投影）。
- 校验通过（validated）且显式确认后才可本地安装：nf domain-pack install @@DRAFT_ID@@ --confirm。
- 安装位置是本地库（数据根 domain_packs/installed/@@PACK_ID@@），不改 community/* 的既有包；本地仓库视图 domain_packs/local_repo 供 nf combine workbench --repo <local_repo> 选中本包。

## 4. 边界与不宣称

- 本包是向导生成的草案起点：结构可机检，业务口径/样例内容须作者补全；校验通过 ≠ 内容质量认证。
- 外部标准与权威锚仅作口径参照，不作质量背书。
""",
}

_TEMPLATE_META: Dict[str, Any] = {
    "id": TEMPLATE_ID, "version": TEMPLATE_VERSION, "title": "内置域包基础模板",
    "description": "参数化域包脚手架：生成 protocol.yaml、带 machine_contract 的模块、九层 Pipeline、域口径资产与 provenance、样例 JSON 与 README。",
    "created": TEMPLATE_DATE, "renderer": RENDERER, "files": _TEMPLATE_FILES,
    "placeholders": _TEMPLATE_PLACEHOLDERS,
}


def _template_digest(tpl: Dict[str, Any]) -> str:
    return canonical_digest({k: tpl.get(k) for k in (
        "id", "version", "title", "description", "created", "renderer", "files",
        "placeholders", "texts")})


def builtin_template() -> Dict[str, Any]:
    t = copy.deepcopy(_TEMPLATE_META)
    t["texts"] = copy.deepcopy(_TEXTS)
    t["digest"] = _template_digest(t)
    return t


def template_manifest(tpl: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    t = copy.deepcopy(tpl) if tpl is not None else builtin_template()
    digest = _template_digest(t) if t.get("digest") != _template_digest(t) else t["digest"]
    out = {k: copy.deepcopy(t[k]) for k in (
        "id", "version", "title", "description", "created", "renderer", "files", "placeholders")}
    out.update({"schema": TEMPLATE_SCHEMA, "digest": digest, "source": "builtin"})
    return out


def template_ref(tpl: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    m = template_manifest(tpl)
    return {"id": m["id"], "version": m["version"], "digest": m["digest"]}


def _q(value: Any) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _qlist(items: Iterable[Any]) -> str:
    return "[" + ", ".join(_q(x) for x in items) + "]"


def _fill(text: str, mapping: Dict[str, Any]) -> str:
    out = text
    for key, value in mapping.items():
        out = out.replace("@@" + key + "@@", str(value))
    if "@@" in out:
        left = sorted(set(re.findall(r"@@[A-Z_]+@@", out)))
        raise WizardError("NF-DPW-001", "模板占位符未填：%s" % ", ".join(left),
                          fix="内置模板与渲染器版本不一致；请用 template digest 对应版本", exit_code=4)
    return out


# ------------------------------------------------------------------ params
def normalize_params(raw: Any) -> Dict[str, Any]:
    """补齐缺省 + 严格校验（id/版本/计数/语言）；返回新 dict（PARAM_KEYS 顺序）。"""
    if not isinstance(raw, dict):
        raise WizardError("NF-DPW-003", "params 必须是 JSON object", fix="传 {} 形式的参数", path="$.params", exit_code=2)
    unknown = sorted(set(raw) - set(PARAM_KEYS))
    if unknown:
        raise WizardError("NF-DPW-003", "params 含未知字段：%s" % ", ".join(unknown),
                          fix="只用 %s" % ", ".join(PARAM_KEYS), path="$.params", exit_code=2)
    raw2 = {k: raw[k] for k in raw}
    if raw2.get("category") in (None, ""):
        raw2["category"] = raw2.get("domain")
    p = {k: copy.deepcopy(v) for k, v in PARAM_DEFAULTS.items() if k not in raw2}
    p.update({k: raw2[k] for k in raw2})
    if not str(p.get("module_prefix") or "").strip():
        p["module_prefix"] = str(p.get("category") or "") + ":M"
    if not str(p.get("pack_id") or "").strip():
        p["pack_id"] = str(p.get("category") or "") + "域包"
    if not str(p.get("title") or "").strip():
        p["title"] = p["pack_id"]
    for key in ("domain", "category", "pack_id", "title", "module_prefix", "version", "license", "language"):
        if key not in p or p[key] is None or not str(p[key]).strip():
            raise WizardError("NF-DPW-003", "缺必填参数：%s" % key,
                              fix="填 %s 后重试（标签见 nf-domain-pack-draft schema）" % key,
                              path="$.params.%s" % key, exit_code=2)
        p[key] = str(p[key]).strip()
    p["description"] = str(p.get("description") or "").strip()
    for key in ("module_count", "pipeline_count", "asset_count", "sample_count"):
        if isinstance(p[key], bool) or not isinstance(p[key], int):
            raise WizardError("NF-DPW-003", "%s 必须是整数" % key, fix="传整数（模块 1-8 / 管线 1-3 / 资产 1-3 / 样例 1-3）",
                              path="$.params.%s" % key, exit_code=2)
    problems: List[Tuple[str, str, str]] = []
    if not (1 <= len(p["domain"]) <= 80):
        problems.append(("$.params.domain", "domain 长度须 1-80", "填 1-80 字符的域名称"))
    if not ID_RE.fullmatch(p["category"]):
        problems.append(("$.params.category", "category 不合法（仅中文/字母/数字/_.·-，1-40 字符，不以符号开头）",
                         "例：知识管理；不要含 / 空格 或 :"))
    if not ID_RE.fullmatch(p["pack_id"]):
        problems.append(("$.params.pack_id", "pack_id 不合法（仅中文/字母/数字/_.·-，1-40 字符）",
                         "例：知识管理域包；不要含 / 空格 或 :"))
    if not (1 <= len(p["title"]) <= 120):
        problems.append(("$.params.title", "title 长度须 1-120", "填可读标题"))
    if p["module_prefix"] != p["category"] + ":M":
        problems.append(("$.params.module_prefix", "module_prefix 必须等于 <category>:M（当前 %r，category=%r）" % (p["module_prefix"], p["category"]),
                         "写成 %s:M；类内段编号的类别须与 category 一致（01 §6 R2）" % p["category"]))
    if not SEMVER_RE.fullmatch(p["version"]):
        problems.append(("$.params.version", "version 须为 MAJOR.MINOR.PATCH", "例：0.1.0"))
    if not (1 <= len(p["license"]) <= 80):
        problems.append(("$.params.license", "license 长度须 1-80", "例：MIT / 未声明"))
    if not LANG_RE.fullmatch(p["language"]):
        problems.append(("$.params.language", "language 须为 BCP47 简式（如 zh-CN / en）", "例：zh-CN"))
    if len(p["description"]) > 500:
        problems.append(("$.params.description", "description 最长 500 字符", "缩短简介"))
    for key, lo, hi in (("module_count", 1, 8), ("pipeline_count", 1, 3), ("asset_count", 1, 8), ("sample_count", 1, 3)):
        if not (lo <= p[key] <= hi):
            problems.append(("$.params.%s" % key, "%s 须在 %d-%d" % (key, lo, hi), "调整计数"))
    if problems:
        details = [{"path": a, "message": b, "fix": c} for a, b, c in problems]
        raise WizardError("NF-DPW-003", "参数校验失败：%s" % "；".join(x[1] for x in problems[:3]),
                          fix=problems[0][2], path=problems[0][0], exit_code=2, details=details)
    return {k: p[k] for k in PARAM_KEYS}


# ------------------------------------------------------------------ namespace scan / allocation
def _read_yaml_file(path: Path) -> Any:
    import yaml
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _slug(pack_id: str) -> str:
    return hashlib.sha256(pack_id.encode("utf-8")).hexdigest()[:6]


def _iter_protocol_files(root: Path) -> List[Path]:
    base = root / "community"
    if not base.is_dir():
        return []
    return sorted(p for p in base.glob("*/protocol.yaml") if p.is_file())


def _protocol_pipeline_ids(pack_dir: Path, pkg: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    p = str(pkg.get("pipeline") or "").strip()
    if PIPELINE_ID_RE.fullmatch(p):
        out.append(p)
    pdir = pack_dir / "pipelines"
    if pdir.is_dir():
        for f in sorted(pdir.glob("*.md")):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            m = re.search(r"(?m)^\s*id:\s*(P[0-9]{2,3})\s*$", text)
            if m and m.group(1) not in out:
                out.append(m.group(1))
    return out


def _protocol_asset_keys(pack_dir: Path) -> List[str]:
    p = pack_dir / "assets" / "provenance.json"
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            return [str(a.get("key")) for a in (doc.get("assets") or []) if isinstance(a, dict) and a.get("key")]
        except (OSError, ValueError):
            pass
    out: List[str] = []
    adir = pack_dir / "assets"
    if adir.is_dir():
        for f in sorted(adir.glob("*.md")):
            key = ASSET_KEY_RE.fullmatch(re.sub(r"[^A-Z0-9_]", "_", f.stem.upper())) and re.sub(r"[^A-Z0-9_]", "_", f.stem.upper())
            if key:
                out.append(key)
    return out


def _module_stems(pack_dir: Path) -> List[str]:
    mdir = pack_dir / "modules"
    if not mdir.is_dir():
        return []
    return [f.stem.split("_")[0] for f in sorted(mdir.glob("*.md"))]


def _core_module_stems(repo: Path) -> set:
    out = set()
    base = repo / "04_模块库"
    if base.is_dir():
        for f in base.glob("*/*.md"):
            out.add(f.stem.split("_")[0])
    return out


def _yaml_list_block(text: str, key: str) -> List[str]:
    """轻量读取 protocol.yaml 的块式列表/内联列表（只为查重；损坏件交给真校验器）。"""
    m = re.search(r"(?m)^\s*" + re.escape(key) + r":\s*\[([^\]]*)\]\s*(?:#.*)?$", text)
    if m:
        return [x.strip().strip("'\"") for x in m.group(1).split(",") if x.strip()]
    m = re.search(r"(?m)^\s*" + re.escape(key) + r":\s*(?:#.*)?$", text)
    if not m:
        return []
    out: List[str] = []
    for ln in text[m.end():].splitlines():
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if not ln.lstrip().startswith("-"):
            break
        item = ln.strip()[1:].strip()
        if " #" in item:
            item = item.split(" #", 1)[0].strip()
        item = item.strip("'\"")
        if item:
            out.append(item)
    return out

def _protocol_fields_quick(text: str) -> Dict[str, Any]:
    """regex 轻读 protocol.yaml 的查重字段（比 yaml.safe_load 快 ~50x；不替代任何校验器）。"""
    out: Dict[str, Any] = {}
    m = re.search(r"(?m)^\s+id:\s*['\"]?([^'\"\n#]+?)['\"]?\s*(?:#.*)?$", text)
    if m:
        out["id"] = m.group(1).strip()
    m = re.search(r"(?m)^\s+version:\s*['\"]?([0-9]+\.[0-9]+\.[0-9]+)['\"]?\s*(?:#.*)?$", text)
    if m:
        out["version"] = m.group(1)
    m = re.search(r"(?m)^\s+pipeline:\s*['\"]?(P[0-9]{2,3})['\"]?\s*(?:#.*)?$", text)
    if m:
        out["pipeline"] = m.group(1)
    out["categories"] = _yaml_list_block(text, "categories")
    out["module_id_range"] = _yaml_list_block(text, "module_id_range")
    return out


def _scan_tree(base: Path, prefix: str, ns: Dict[str, Any]) -> None:
    for proto in _iter_protocol_files(base):
        pack_dir = proto.parent
        try:
            text = proto.read_text(encoding="utf-8", errors="replace")
            pkg = _protocol_fields_quick(text)
        except OSError:  # 损坏的源包不阻断扫描；其命名也不可被抢占
            continue
        pid = str(pkg.get("id") or pack_dir.name)
        owner = prefix + "/" + pack_dir.name
        ns["pack_ids"].setdefault(pid, owner)
        ns["pack_ids"].setdefault(pack_dir.name, owner)
        for c in pkg.get("categories") or []:
            ns["categories"].setdefault(str(c), owner)
        for mid in pkg.get("module_id_range") or []:
            ns["module_ids"].setdefault(str(mid), owner)
        for pl in _protocol_pipeline_ids(pack_dir, pkg):
            ns["pipeline_ids"].setdefault(pl, owner)
        for key in _protocol_asset_keys(pack_dir):
            ns["asset_keys"].setdefault(key, owner)
        for stem in _module_stems(pack_dir):
            ns["module_stems"].setdefault(stem, owner)
        ns["packs"].append({"id": pid, "dir": str(pack_dir), "owner": owner,
                            "version": str(pkg.get("version") or "1.0.0")})


_NS_CACHE: Dict[Tuple[str, str], Tuple[str, Dict[str, Any]]] = {}


def _ns_signature(rp: Path, inst: Path) -> str:
    """命名空间查重的 stat 签名（size+mtime_ns）→ 同内容直接复用内存索引（编号冲突查询 <=100ms）。"""
    h = hashlib.sha256()
    for base, label in ((rp / "community", "c"), (inst, "i")):
        try:
            entries = sorted(os.scandir(base), key=lambda e: e.name)
        except OSError:
            entries = []
        for e in entries:
            try:
                if not e.is_dir():
                    continue
            except OSError:
                continue
            p = Path(e.path)
            h.update((label + ":" + e.name + "\n").encode("utf-8"))
            try:
                st = os.stat(p / "protocol.yaml")
                h.update(("protocol|%d|%d" % (st.st_size, st.st_mtime_ns)).encode())
            except OSError:
                pass
            for sub, suffix in (("pipelines", ".md"), ("assets", "provenance.json"), ("modules", ".md")):
                try:
                    des = sorted(os.scandir(p / sub), key=lambda x: x.name)
                except OSError:
                    continue
                for de in des:
                    try:
                        if not de.is_file() or not de.name.endswith(suffix):
                            continue
                        st = de.stat()
                        h.update(("%s/%s|%d|%d" % (sub, de.name, st.st_size, st.st_mtime_ns)).encode("utf-8"))
                    except OSError:
                        continue
    try:
        for e in sorted(os.scandir(rp / "03_管线库"), key=lambda x: x.name):
            try:
                if e.is_file() and e.name.endswith(".md"):
                    st = e.stat()
                    h.update(("03|%s|%d|%d" % (e.name, st.st_size, st.st_mtime_ns)).encode("utf-8"))
            except OSError:
                continue
    except OSError:
        pass
    try:
        for e in sorted(os.scandir(rp / "04_模块库"), key=lambda x: x.name):
            if e.is_dir():
                h.update(("core:" + e.name).encode("utf-8"))
    except OSError:
        pass
    return h.hexdigest()


def scan_namespace(repo: Optional[Any] = None, root: Optional[Any] = None) -> Dict[str, Any]:
    """pack/category/module/pipeline/asset(-key) 命名空间现状（community + 本地已安装 + 官方预留）。"""
    rp = _repo_path(repo)
    inst = installed_root(root)
    cache_key = (str(rp), str(_root_path(root)))
    try:
        sig = _ns_signature(rp, inst)
    except OSError:
        sig = ""
    hit = _NS_CACHE.get(cache_key)
    if hit is not None and sig and hit[0] == sig:
        return copy.deepcopy(hit[1])
    ns: Dict[str, Any] = {"pack_ids": {}, "categories": {}, "module_ids": {}, "pipeline_ids": {},
                         "asset_keys": {}, "module_stems": {}, "packs": [],
                         "reserved_pipeline_ids": [], "core_stems": []}
    _scan_tree(rp, "community", ns)
    inst = installed_root(root)
    _scan_tree(inst, "local", ns)
    reserved = set("P%02d" % i for i in range(0, 81))
    official_scripts = rp / "03_管线库"
    if official_scripts.is_dir():
        for f in sorted(official_scripts.glob("*.md")):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            m = re.search(r"(?m)^\s*id:\s*(P[0-9]{2,3})\s*$", text)
            if m:
                reserved.add(m.group(1))
    ns["reserved_pipeline_ids"] = sorted(reserved)
    ns["core_stems"] = sorted(_core_module_stems(rp))
    if sig:
        if len(_NS_CACHE) > 32:
            _NS_CACHE.clear()
        _NS_CACHE[cache_key] = (sig, ns)
    return copy.deepcopy(ns)


def available_pipeline_ids(ns: Dict[str, Any], count: int = 1) -> List[str]:
    used = set(ns.get("pipeline_ids") or {})
    blocked = set(ns.get("reserved_pipeline_ids") or set("P%02d" % i for i in range(0, 81)))
    nums = [n for n in range(81, 1000)
            if "P%02d" % n not in used and "P%02d" % n not in blocked and "P%d" % n not in used]
    # P81-P89 / P91-P99 之外，三位数按数值升序；P100 写 "P100" 不是 "P%02d"
    out: List[str] = []
    for n in range(81, 1000):
        pid = ("P%02d" % n) if n < 100 else ("P%d" % n)
        if pid in used or pid in blocked:
            continue
        out.append(pid)
        if len(out) >= count:
            break
    return out


def _suggest_pack_id(base: str, ns: Dict[str, Any]) -> str:
    for i in range(2, 100):
        cand = ("%s-%d" % (base, i))[:40]
        if ID_RE.fullmatch(cand) and cand not in ns["pack_ids"]:
            return cand
    return ""


def _suggest_free_category(base: str, ns: Dict[str, Any]) -> str:
    stem = base[:34]
    for i in range(2, 100):
        cand = ("%s-%d" % (stem, i))[:40]
        if ID_RE.fullmatch(cand) and cand not in ns["categories"] and cand not in ns["pack_ids"]:
            return cand
    cand = "新域-" + _slug(base + str(time.time()))[:6]
    return cand


def allocate_new(params: Dict[str, Any], ns: Dict[str, Any]) -> Dict[str, Any]:
    """模板新建的编号分配；冲突则抛 NF-DPW-004（details.conflicts + suggestions）。"""
    conflicts: List[Dict[str, str]] = []
    suggestions: Dict[str, Any] = {}
    if params["pack_id"] in ns["pack_ids"]:
        conflicts.append({"namespace": "pack", "value": params["pack_id"],
                          "owner": ns["pack_ids"][params["pack_id"]],
                          "fix": "换一个未占用的 pack_id（目录名/包唯一标识）"})
        suggestions["pack_ids"] = [c for c in (_suggest_pack_id(params["pack_id"], ns),) if c]
    if params["category"] in ns["categories"]:
        conflicts.append({"namespace": "category", "value": params["category"],
                          "owner": ns["categories"][params["category"]],
                          "fix": "独占类别不可共用；换一个新 category 并同步 module_prefix"})
        suggestions["categories"] = [_suggest_free_category(params["category"], ns)]
    if params["category"] in ns["pack_ids"] and params["category"] != params["pack_id"]:
        conflicts.append({"namespace": "category", "value": params["category"],
                          "owner": ns["pack_ids"][params["category"]],
                          "fix": "category 与已有 pack_id 撞名；换一个新 category"})
    module_ids = ["%s:M%02d" % (params["category"], i) for i in range(1, params["module_count"] + 1)]
    for mid in module_ids:
        if mid in ns["module_ids"]:
            conflicts.append({"namespace": "module", "value": mid, "owner": ns["module_ids"][mid],
                              "fix": "该模块编号已被占用；换新 category（类内段整段独占）或换号"})
    slug = _slug(params["pack_id"])
    stem_prefix = "Dp" + slug
    stems = [stem_prefix + "M%02d" % i for i in range(1, params["module_count"] + 1)]
    for st in stems:
        owner = ns["module_stems"].get(st) or (st if st in ns["core_stems"] else None)
        if owner:
            conflicts.append({"namespace": "module_stem", "value": st, "owner": str(owner),
                              "fix": "模块文件名裸号与已有/官方冲突；换 pack_id 或换号"})
    pipeline_ids = available_pipeline_ids(ns, params["pipeline_count"])
    if len(pipeline_ids) < params["pipeline_count"]:
        conflicts.append({"namespace": "pipeline", "value": "P81+", "owner": "namespace",
                          "fix": "可用管线号不足；减少 pipeline_count"})
    suggestions["pipeline_ids"] = available_pipeline_ids(ns, max(params["pipeline_count"], 3))
    asset_keys: List[str] = []
    suffix = 1
    base_key = "DP%s" % slug.upper()
    kinds = ["DOMAIN_SPEC", "STANDARDS_ANCHORS", "CONCEPT_GRAPH"]
    for i in range(params["asset_count"]):
        key = ("%s_%s" % (base_key, kinds[i % len(kinds)]))[:60]
        while key in ns["asset_keys"] or key in asset_keys:
            suffix += 1
            key = ("%s_%s_%d" % (base_key, kinds[i % len(kinds)], suffix))[:60]
        asset_keys.append(key)
    if conflicts:
        seen = set()
        uniq = []
        for c in conflicts:
            k = (c["namespace"], c["value"])
            if k not in seen:
                seen.add(k)
                uniq.append(c)
        raise WizardError(
            "NF-DPW-004",
            "编号/命名空间冲突：%s" % "；".join("%s:%s（属 %s）" % (c["namespace"], c["value"], c["owner"]) for c in uniq[:4]),
            fix=(uniq[0]["fix"] + "；可用候选见 details.suggestions"),
            path="$.allocation", exit_code=3,
            details={"conflicts": uniq, "suggestions": suggestions})
    return {"pack_id": params["pack_id"], "category": params["category"],
            "module_ids": module_ids, "pipeline_ids": pipeline_ids,
            "asset_keys": asset_keys,
            "sample_ids": ["S%02d" % i for i in range(1, params["sample_count"] + 1)]}


def check_namespace(params: Dict[str, Any], repo: Optional[Any] = None, root: Optional[Any] = None) -> Dict[str, Any]:
    """只读候选检查：不抛冲突错，返回 conflicts + suggestions（CLI/MCP 只读 op）。"""
    p = normalize_params(params)
    ns = scan_namespace(repo, root)
    try:
        alloc = allocate_new(p, ns)
        return {"schema": "nf-domain-pack-namespace/1", "ok": True, "params": p,
                "allocation": alloc, "conflicts": [], "suggestions": {
                    "pipeline_ids": available_pipeline_ids(ns, 3), "pack_ids": [], "categories": []}}
    except WizardError as exc:
        det = exc.details or {}
        return {"schema": "nf-domain-pack-namespace/1", "ok": False, "params": p,
                "conflicts": det.get("conflicts") or [], "suggestions": det.get("suggestions") or {},
                "message": exc.message, "fix": exc.fix}


# ------------------------------------------------------------------ renderers (built-in template)
def _qinner(items: Iterable[Any]) -> str:
    return ", ".join(_q(x) for x in items)


def _list_text(items: Sequence[str], empty: str = "无") -> str:
    return "、".join(str(x) for x in items) if items else empty


def _build_new_modules(params: Dict[str, Any], allocation: Dict[str, Any], slug: str) -> List[Dict[str, Any]]:
    ids = list(allocation["module_ids"])
    out: List[Dict[str, Any]] = []
    for i, mid in enumerate(ids):
        num = i + 1
        if num == 1:
            mod = {"id": mid, "name": "口径登记", "layer": "P40",
                   "inputs": ["M00", "M50"], "outputs": ["domain_spec", "spec_conflict_list"],
                   "publish": ["dp_%s_spec_ready" % slug, "dp_%s_spec_conflict" % slug],
                   "subscribe": [], "interfaces": ["domain_spec_query"],
                   "desc": "逐条登记本域口径（定义 / 可机验判据 / 失效模式）并校验边界",
                   "duty": "读取本域口径资产，逐条登记口径条目；判据齐备且边界合法时发布就绪事件，缺项或越界发布冲突事件。"}
        elif num == 2:
            mod = {"id": mid, "name": "域报告汇总", "layer": "P60",
                   "inputs": ["M00", "M50", ids[0]], "outputs": ["domain_report"],
                   "publish": ["dp_%s_report_ready" % slug],
                   "subscribe": ["dp_%s_spec_ready" % slug],
                   "interfaces": ["domain_report_query"],
                   "desc": "汇总口径登记结果并派生可复算的域报告",
                   "duty": "订阅口径就绪事件，读取口径状态并汇总为域报告；报告字段与样例 outputs 对齐，发布报告就绪事件。"}
        else:
            mod = {"id": mid, "name": "扩展能力%d" % (num - 2), "layer": "P40",
                   "inputs": ["M00", "M50", ids[0]], "outputs": ["m%d_result" % num],
                   "publish": ["dp_%s_m%d_ready" % (slug, num)],
                   "subscribe": ["dp_%s_spec_ready" % slug],
                   "interfaces": [],
                   "desc": "模板扩展模块占位（作者须按真实域知识改写契约与职责）",
                   "duty": "读取口径登记结果，完成本扩展能力的判定与数据槽写入；全通过发布就绪事件。"}
        mod["io_outputs"] = {tok: "untyped" for tok in mod["outputs"]}
        out.append(mod)
    return out


def _new_context(params: Dict[str, Any], allocation: Dict[str, Any], tref: Dict[str, str],
                 draft_id: str, copied_from: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    slug = _slug(params["pack_id"])
    return {"params": params, "allocation": allocation, "template": tref, "slug": slug,
            "stem": "Dp" + slug, "draft_id": draft_id, "params_digest": canonical_digest(params),
            "copied_from": copied_from, "modules": _build_new_modules(params, allocation, slug)}


def _render_protocol(ctx: Dict[str, Any], tpl: Dict[str, Any]) -> str:
    p, alloc, ref = ctx["params"], ctx["allocation"], ctx["template"]
    module_id_lines = "\n".join("    - %s" % _q(m) for m in alloc["module_ids"])
    desc_lines = "\n".join("    - id: %s\n      desc: %s" % (_q(m["id"]), _q(m["desc"])) for m in ctx["modules"])
    by_layer: Dict[str, List[str]] = {}
    for m in ctx["modules"]:
        by_layer.setdefault(m["layer"], []).append(m["id"])
    mount_lines = "\n".join("    %s %s: {default: %s, available: []}" % (
        layer, LAYER_NAMES.get(layer, layer), _qlist(ids)) for layer, ids in sorted(by_layer.items()))
    return _fill(tpl["texts"]["protocol"], {
        "TPL_ID": tpl["id"], "TPL_VERSION": tpl["version"], "TPL_DIGEST": tpl["digest"],
        "PACK_ID": p["pack_id"], "Q_PACK_ID": _q(p["pack_id"]), "Q_TITLE": _q(p["title"]),
        "Q_VERSION": _q(p["version"]), "PIPELINE_ID": alloc["pipeline_ids"][0],
        "MODULE_ID_LINES": module_id_lines, "Q_CATEGORY": _q(p["category"]),
        "MODULE_DESC_LINES": desc_lines, "ASSET_COUNT": len(alloc["asset_keys"]),
        "MOUNT_LINES": mount_lines})


def _render_module_doc(ctx: Dict[str, Any], m: Dict[str, Any], tpl: Dict[str, Any]) -> str:
    p, alloc = ctx["params"], ctx["allocation"]
    io_lines = "\n".join("      %s: %s" % (tok, m["io_outputs"].get(tok, "untyped")) for tok in m["outputs"])
    return _fill(tpl["texts"]["module"], {
        "MODULE_ID": m["id"], "MODULE_NAME": m["name"], "CATEGORY": p["category"],
        "PACK_ID": p["pack_id"], "LAYER": m["layer"], "LAYER_NAME": LAYER_NAMES.get(m["layer"], m["layer"]),
        "DEPS_TEXT": _list_text(m["inputs"]), "PUBLISH_TEXT": _list_text(m["publish"]),
        "MODULE_DESC": m["desc"], "Q_MODULE_ID": _q(m["id"]), "Q_MODULE_NAME": _q(m["name"]),
        "Q_CATEGORY": _q(p["category"]), "INPUTS": _qinner(m["inputs"]),
        "OUTPUTS_Q": _qinner(m["outputs"]), "PUBLISH_Q": _qinner(m["publish"]),
        "SUBSCRIBE_Q": _qinner(m["subscribe"]), "INTERFACES_Q": _qinner(m["interfaces"]),
        "IO_OUTPUT_LINES": io_lines, "MODULE_DUTY": m["duty"],
        "OUTPUTS_TEXT": _list_text(m["outputs"]), "SUBSCRIBE_TEXT": _list_text(m["subscribe"]),
        "ASSET_KEYS_Q": _qinner(alloc["asset_keys"]), "ASSET_KEYS_TEXT": _list_text(alloc["asset_keys"]),
        "SLUG": ctx["slug"],
        "TPL_ID": tpl["id"], "TPL_VERSION": tpl["version"], "TPL_DIGEST": tpl["digest"]})


def _render_pipeline_doc(ctx: Dict[str, Any], tpl: Dict[str, Any], pid: str, pname: str) -> str:
    p = ctx["params"]
    blocks: List[str] = []
    for layer in LAYER_ORDER:
        default_ids = [m["id"] for m in ctx["modules"] if m["layer"] == layer]
        allowed: List[str] = list(LAYER_CORE_ALLOWED.get(layer, []))
        for mid in default_ids:
            if mid not in allowed:
                allowed.append(mid)
        desc = "%s：域包模板九层位（P00 骨架派生）" % LAYER_NAMES[layer]
        if default_ids:
            desc += "；本包挂载 %s" % _list_text(default_ids)
        blocks.append("\n".join([
            "    - id: %s" % layer,
            "      name: %s" % LAYER_NAMES[layer],
            "      description: %s" % _q(desc),
            "      optional: false",
            "      default_modules: %s" % _qlist(default_ids),
            "      allowed_modules: %s" % _qlist(allowed),
        ]))
    return _fill(tpl["texts"]["pipeline"], {
        "PIPELINE_ID": pid, "PIPELINE_NAME": pname, "Q_PIPELINE_NAME": _q(pname),
        "PACK_ID": p["pack_id"], "TPL_ID": tpl["id"], "TPL_VERSION": tpl["version"],
        "LAYERS_BLOCK": "\n".join(blocks), "Q_DOMAIN": _q(p["domain"])})


def _asset_title(idx: int) -> str:
    return ("域口径表", "标准锚表", "概念图")[idx % 3]


def _render_asset_doc(ctx: Dict[str, Any], tpl: Dict[str, Any], idx: int, key: str) -> str:
    p, alloc = ctx["params"], ctx["allocation"]
    mod = ctx["modules"][idx % len(ctx["modules"])]["id"]
    return _fill(tpl["texts"]["asset"], {
        "ASSET_KEY": key, "ASSET_TITLE": _asset_title(idx), "PACK_ID": p["pack_id"],
        "VERSION": p["version"], "ASSET_MODULE": mod, "TPL_ID": tpl["id"],
        "TPL_VERSION": tpl["version"], "TPL_DIGEST": tpl["digest"], "DOMAIN": p["domain"]})


def _render_provenance(ctx: Dict[str, Any]) -> str:
    p, alloc = ctx["params"], ctx["allocation"]
    assets = []
    for idx, key in enumerate(alloc["asset_keys"]):
        mod = ctx["modules"][idx % len(ctx["modules"])]["id"]
        assets.append({"file": key + ".md", "key": key, "version": "1.0", "status": "active",
                       "module": mod, "added": TEMPLATE_DATE,
                       "source": "域包制作向导模板 %s@%s 生成（template digest %s）；示例占位，待作者以真实域知识补全"
                                 % (ctx["template"]["id"], ctx["template"]["version"],
                                    ctx["template"]["digest"][:16])})
    doc = {"schema_version": "1", "tier": "local", "generated_by": "nf-domain-pack-wizard",
           "template": ctx["template"], "assets": assets}
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _render_sample_doc(ctx: Dict[str, Any], idx: int) -> str:
    p, alloc = ctx["params"], ctx["allocation"]
    sid = alloc["sample_ids"][idx]
    m = ctx["modules"][idx % len(ctx["modules"])]
    events = [e for e in m["publish"] if EVENT_RE.fullmatch(str(e))]
    doc = {
        "schema": SAMPLE_SCHEMA, "id": sid, "title": "%s · 样例 %02d" % (p["title"], idx + 1),
        "pack": p["pack_id"], "module": m["id"],
        "inputs": {"request": "按本域口径登记并复核一条示例条目",
                   "params": {"topic": "%s 示例主题 %02d" % (p["domain"], idx + 1),
                              "language": p["language"]}},
        "outputs": {"summary": "示例条目已登记；口径判据齐备（模板占位输出，非模型实测）",
                    "items": [{"id": "K01", "name": "%s 主口径示例" % p["domain"],
                               "basis": "模板占位：请以真实域知识替换"}]},
        "events": events,
        "provenance": {"template": ctx["template"], "params_digest": ctx["params_digest"],
                       "copied_from": ctx["copied_from"]},
        "notes": "真实可解析 JSON 样例；outputs 为结构示例，不宣称模型能力。",
    }
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _render_readme(ctx: Dict[str, Any], tpl: Dict[str, Any], entries: List[Tuple[str, str]],
                   source_text: str) -> str:
    p, alloc = ctx["params"], ctx["allocation"]
    file_block = "\n".join("- %s（%s）" % (path, kind) for path, kind in sorted(entries))
    pipeline_text = "、".join(alloc["pipeline_ids"])
    return _fill(tpl["texts"]["readme"], {
        "TITLE": p["title"], "PACK_ID": p["pack_id"], "VERSION": p["version"],
        "LICENSE": p["license"], "LANGUAGE": p["language"], "TPL_ID": tpl["id"],
        "TPL_VERSION": tpl["version"], "TPL_DIGEST": tpl["digest"], "DESCRIPTION": p["description"] or "（未填写）",
        "PIPELINE_IDS_TEXT": pipeline_text, "MODULE_COUNT": len(alloc["module_ids"]),
        "MODULE_IDS_TEXT": _list_text(alloc["module_ids"]), "ASSET_COUNT": len(alloc["asset_keys"]),
        "ASSET_KEYS_TEXT": _list_text(alloc["asset_keys"]), "SAMPLE_COUNT": len(alloc["sample_ids"]),
        "SAMPLE_IDS_TEXT": _list_text(alloc["sample_ids"]), "SOURCE_TEXT": source_text,
        "FILE_LIST_BLOCK": file_block, "DRAFT_ID": ctx["draft_id"]})


def _new_files(ctx: Dict[str, Any], tpl: Dict[str, Any]) -> List[Dict[str, str]]:
    p, alloc = ctx["params"], ctx["allocation"]
    files: List[Dict[str, str]] = []
    files.append({"kind": "protocol", "path": "protocol.yaml", "content": _render_protocol(ctx, tpl)})
    for i, m in enumerate(ctx["modules"]):
        files.append({"kind": "module", "path": "modules/%sM%02d_%s.md" % (ctx["stem"], i + 1, m["name"]),
                      "content": _render_module_doc(ctx, m, tpl)})
    for j, pid in enumerate(alloc["pipeline_ids"]):
        pname = "%s装配流" % p["domain"] if j == 0 else "%s辅助流%d" % (p["domain"], j + 1)
        safe = "装配流" if j == 0 else "辅助流%d" % (j + 1)
        files.append({"kind": "pipeline", "path": "pipelines/%s_%s.md" % (pid, safe),
                      "content": _render_pipeline_doc(ctx, tpl, pid, pname)})
    for idx, key in enumerate(alloc["asset_keys"]):
        files.append({"kind": "asset", "path": "assets/%s.md" % key,
                      "content": _render_asset_doc(ctx, tpl, idx, key)})
    files.append({"kind": "asset", "path": "assets/provenance.json", "content": _render_provenance(ctx)})
    for idx in range(len(alloc["sample_ids"])):
        files.append({"kind": "sample", "path": "samples/sample_%02d.json" % (idx + 1),
                      "content": _render_sample_doc(ctx, idx)})
    entries = [(f["path"], f["kind"]) for f in files]
    files.append({"kind": "readme", "path": "README.md",
                  "content": _render_readme(ctx, tpl, entries,
                                            "新域（模板 %s@%s）；参数摘要 params_digest %s"
                                            % (tpl["id"], tpl["version"], ctx["params_digest"][:16]))})
    for f in files:
        f["digest"] = _sha256_text(f["content"])
    files.sort(key=lambda x: x["path"])
    return files


# ------------------------------------------------------------------ records / digests
def params_digest_of(params: Dict[str, Any]) -> str:
    return canonical_digest(params)


def _file_digest_rows(files: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    return [{"kind": str(f["kind"]), "path": str(f["path"]), "digest": str(f["digest"])}
            for f in sorted(files, key=lambda x: str(x["path"]))]


def draft_digest_of(template: Dict[str, str], params: Dict[str, Any], allocation: Dict[str, Any],
                    files: Sequence[Dict[str, Any]], copied_from: Optional[Dict[str, str]]) -> str:
    """draft_digest = sha256(canonical({schema, template, params, allocation, files[{kind,path,digest}], copied_from}))。
    不含时间、绝对路径、validation/install（校验/安装不改变 draft_digest；改任何输入必变）。"""
    return canonical_digest({"schema": DRAFT_SCHEMA, "template": template, "params": params,
                             "allocation": allocation, "files": _file_digest_rows(files),
                             "copied_from": copied_from})


def draft_id_of(template: Dict[str, str], params: Dict[str, Any], allocation: Dict[str, Any],
                copied_from: Optional[Dict[str, str]]) -> str:
    return "dpd_" + canonical_digest({"schema": "nf-domain-pack-draft-id/1", "template": template,
                                      "params": params, "allocation": allocation,
                                      "copied_from": copied_from})[:16]


def derive_state(record: Dict[str, Any]) -> str:
    """由内容事实推导状态（不信任存储的 state 字段）：draft / validated / invalid / validated+installed / stale。"""
    v = record.get("validation")
    inst = record.get("install")
    fresh = bool(isinstance(v, dict) and v.get("evaluated_digest") == record.get("draft_digest"))
    ok = bool(fresh and v.get("ok") is True and v.get("validated_digest") == record.get("draft_digest")
              and not (v.get("issues") or []))
    if isinstance(inst, dict) and inst.get("status") == "installed" and ok:
        return "installed"
    if not isinstance(v, dict):
        return "draft"
    if fresh:
        return "validated" if ok else "invalid"
    return "stale"


def _app_schema_path(name: str) -> Path:
    return default_repo_root() / "app" / "schema" / (name + ".schema.json")


def _load_app_schema(name: str) -> Dict[str, Any]:
    p = _app_schema_path(name)
    return json.loads(p.read_text(encoding="utf-8"))


def _schema_errors(doc: Any, name: str, path: str = "$") -> List[str]:
    from core import json_schema
    schema = _load_app_schema(name)
    return list(json_schema.json_schema_check(doc, schema, path, root_schema=schema))


def _assert_record_schema(record: Dict[str, Any]) -> None:
    errs = _schema_errors(record, "nf-domain-pack-draft")
    if errs:
        raise WizardError("NF-DPW-001", "草案记录不满足 nf-domain-pack-draft/1：%s" % errs[0][:400],
                          fix="按 app/schema/nf-domain-pack-draft.schema.json 修正；或用向导重新生成草案",
                          path=(errs[0].split(":", 1)[0] if ":" in errs[0] else "$"), exit_code=1)


def compose_record(tref: Dict[str, str], params: Dict[str, Any], allocation: Dict[str, Any],
                   files: List[Dict[str, Any]], copied_from: Optional[Dict[str, str]],
                   validation: Optional[Dict[str, Any]] = None,
                   install: Optional[Dict[str, Any]] = None,
                   draft_id: Optional[str] = None) -> Dict[str, Any]:
    did = draft_id or draft_id_of(tref, params, allocation, copied_from)
    norm_files = []
    for f in sorted(files, key=lambda x: str(x["path"])):
        content = str(f["content"])
        norm_files.append({"kind": str(f["kind"]), "path": str(f["path"]),
                           "digest": _sha256_text(content), "content": content})
    record: Dict[str, Any] = {
        "schema": DRAFT_SCHEMA, "id": did, "state": "draft", "params": params,
        "basis": {"template": tref, "copied_from": copied_from},
        "allocation": allocation, "files": norm_files,
        "validation": validation, "install": install,
        "derived_from": {"template": tref, "params_digest": canonical_digest(params),
                         "copied_from": copied_from},
        "draft_digest": draft_digest_of(tref, params, allocation, norm_files, copied_from),
    }
    record["state"] = derive_state(record)
    _assert_record_schema(record)
    return record


def _normalize_loaded(record: Any) -> Dict[str, Any]:
    """读盘规范化：文件 digest 以 content 重算；draft_digest 重算；state 由事实推导（不能手改状态）。"""
    if not isinstance(record, dict) or record.get("schema") != DRAFT_SCHEMA:
        raise WizardError("NF-DPW-001", "草案记录不是 nf-domain-pack-draft/1",
                          fix="用 nf domain-pack list 看有效草案；损坏文件不要手改", path="$.schema")
    rec = copy.deepcopy(record)
    files = rec.get("files")
    if not isinstance(files, list):
        raise WizardError("NF-DPW-001", "草案 files 缺失/非数组", fix="按 schema 修正记录", path="$.files")
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("content"), str):
            raise WizardError("NF-DPW-001", "草案 files[] 缺 content/非字符串", fix="按 schema 修正记录", path="$.files")
        f["digest"] = _sha256_text(f["content"])
    basis = rec.get("basis") if isinstance(rec.get("basis"), dict) else {}
    try:
        rec["draft_digest"] = draft_digest_of(basis.get("template") or {}, rec.get("params") or {},
                                              rec.get("allocation") or {}, files,
                                              basis.get("copied_from"))
    except Exception as exc:  # noqa: BLE001
        raise WizardError("NF-DPW-001", "草案 draft_digest 复算失败：%s" % exc, fix="按 schema 修正记录", path="$")
    if isinstance(rec.get("derived_from"), dict):
        rec["derived_from"]["params_digest"] = canonical_digest(rec.get("params") or {})
    rec["state"] = derive_state(rec)
    return rec


def _load_draft(root: Optional[Any], draft_id: str) -> Dict[str, Any]:
    did = _check_draft_id(draft_id)
    p = draft_path(root, did)
    if not p.is_file():
        raise WizardError("NF-DPW-002", "草案不存在：%s" % did,
                          fix="用 nf domain-pack list 查看已有 dpd_ id，检查 --root / NFSTUDIO_HOME",
                          path=str(p), exit_code=1)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WizardError("NF-DPW-001", "草案文件不可读/非 JSON：%s（%s）" % (p, exc),
                          fix="从备份恢复或用向导重新生成；不得手改损坏记录", path=str(p))
    rec = _normalize_loaded(raw)
    if rec.get("id") != did:
        raise WizardError("NF-DPW-001", "草案文件 id 与文件名不一致：%s != %s" % (rec.get("id"), did),
                          fix="用 list 查有效 id；不要重命名草案文件", path="$.id")
    errs = _schema_errors(rec, "nf-domain-pack-draft")
    if errs:
        raise WizardError("NF-DPW-001", "草案记录不满足 nf-domain-pack-draft/1：%s" % errs[0][:400],
                          fix="按 app/schema/nf-domain-pack-draft.schema.json 修正记录", path=errs[0][:120])
    return rec


def _save_draft(root: Optional[Any], record: Dict[str, Any]) -> None:
    _assert_record_schema(record)
    _atomic_write_text(draft_path(root, record["id"]), _pretty(record))


# ------------------------------------------------------------------ public: templates / new / show / list
def list_templates() -> Dict[str, Any]:
    return template_manifest()


def new_draft(root: Optional[Any] = None, repo: Optional[Any] = None,
              params: Optional[Dict[str, Any]] = None, at: Optional[str] = None) -> Dict[str, Any]:
    """空白新建：参数 → 编号查重/分配 → 模板生成完整草案 → 持久化（同参同模板幂等）。"""
    p = normalize_params(params or {})
    rt, rp = _root_path(root), _repo_path(repo)
    tpl = builtin_template()
    tref = template_ref(tpl)
    ns = scan_namespace(rp, rt)
    alloc = allocate_new(p, ns)
    did = draft_id_of(tref, p, alloc, None)
    ctx = _new_context(p, alloc, tref, did)
    files = _new_files(ctx, tpl)
    rec = compose_record(tref, p, alloc, files, None, draft_id=did)
    path = draft_path(rt, did)
    if path.exists():
        existing = _load_draft(rt, did)
        if existing["draft_digest"] == rec["draft_digest"]:
            return existing
        raise WizardError("NF-DPW-005", "草案 id 冲突：%s 已存在且内容不同" % did,
                          fix="换参数，或显式删除旧草案文件后重试", path="$.id", exit_code=3)
    _save_draft(rt, rec)
    return rec


def show_draft(root: Optional[Any] = None, draft_id: str = "") -> Dict[str, Any]:
    return _load_draft(root, draft_id)


def list_drafts(root: Optional[Any] = None) -> Dict[str, Any]:
    rt = _root_path(root)
    d = drafts_dir(rt)
    drafts: List[Dict[str, Any]] = []
    invalid: List[Dict[str, str]] = []
    if d.is_dir():
        for f in sorted(d.glob("dpd_*.json")):
            try:
                rec = _load_draft(rt, f.stem)
            except WizardError as exc:
                invalid.append({"file": f.name, "error": "%s %s" % (exc.code, exc.message)})
                continue
            except Exception as exc:  # noqa: BLE001
                invalid.append({"file": f.name, "error": str(exc)})
                continue
            v = rec.get("validation") if isinstance(rec.get("validation"), dict) else None
            drafts.append({"id": rec["id"], "state": rec["state"], "pack_id": rec["params"]["pack_id"],
                           "title": rec["params"]["title"], "version": rec["params"]["version"],
                           "draft_digest": rec["draft_digest"],
                           "validated_digest": (v.get("validated_digest") if v else None),
                           "validation_ok": (v.get("ok") if v else None),
                           "installed": rec["state"] == "installed"})
    doc = {"schema": LIST_SCHEMA, "root": str(rt), "count": len(drafts),
           "drafts": drafts, "invalid": invalid}
    errs = _schema_errors(doc, "nf-domain-pack-list")
    if errs:
        raise WizardError("NF-DPW-001", "草案清单自检失败：%s" % errs[0][:300],
                          fix="报告为内部一致性缺陷；请重跑 list", path="$")
    return doc


# ------------------------------------------------------------------ validation (existing validators)
_FIX_BY_SOURCE = {
    "protocol.self_check": "按 01 §6.1 protocol.yaml 字段表修正 protocol.yaml（schema_version / module_id_range / modules / mount_layers）后重验",
    "schema_lint": "按 protocol/schema/*.json 修正该文件的字段/枚举/必填（schema 违例）；修改后重新 validate",
    "pipelinerun": "按管线声明与模块机读契约修正：模块须在册、layer/inputs/publish/subscribe 须与管线层一致；修改后重新 validate",
    "conformance_scan": "声明级别须 <= 可证级别（草稿包 L1）；模块/包 conformance 不得虚标 L2/L3；修改后重新 validate",
    "v6_14_workbench": "按 gap.fix 修正模块契约/依赖/事件/资产后重验",
}
_KIND_PREFIX = {"protocol": ("protocol.yaml",), "module": ("modules/",), "pipeline": ("pipelines/",),
                "asset": ("assets/",), "sample": ("samples/",), "readme": ("README.md",)}


def _issue(code: str, source: str, path: str, message: str, fix: str = "") -> Dict[str, str]:
    return {"code": code, "source": source, "path": (str(path) or "$")[:300],
            "message": str(message)[:900], "fix": (fix or _FIX_BY_SOURCE.get(source)
                                                      or "按问题修正后重新 validate")[:400]}


def _safe_rel(rel: Any) -> bool:
    if not isinstance(rel, str) or not rel:
        return False
    if rel.startswith("/") or "\\" in rel or re.match(r"^[A-Za-z]:", rel):
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    if any(ord(c) < 32 for c in rel):
        return False
    return True


def _contains_token(text: str, tok: str) -> bool:
    if not tok:
        return False
    if re.fullmatch(r"[A-Za-z0-9_]+", tok):
        return re.search(r"(?<![A-Za-z0-9_])" + re.escape(tok) + r"(?![A-Za-z0-9_])", text) is not None
    return tok in text


def _residual_old_tokens(rec: Dict[str, Any]) -> List[str]:
    cf = (rec.get("basis") or {}).get("copied_from")
    if not isinstance(cf, dict):
        return []
    toks: List[str] = []
    for key in ("pack", "id", "old_category"):
        v = cf.get(key)
        if isinstance(v, str) and v.strip():
            toks.append(v.strip())
    for key in ("old_module_ids", "old_pipeline_ids", "old_asset_keys"):
        for v in cf.get(key) or []:
            if isinstance(v, str) and v.strip():
                toks.append(v.strip())
    return sorted(set(toks), key=lambda s: (-len(s), s))


def _residual_issues(rec: Dict[str, Any]) -> List[Dict[str, str]]:
    old_tokens = _residual_old_tokens(rec)
    if not old_tokens:
        return []
    alloc = rec.get("allocation") or {}
    new_tokens = [rec["params"]["pack_id"], rec["params"]["category"], rec["params"]["title"],
                  *alloc.get("module_ids", []), *alloc.get("pipeline_ids", []), *alloc.get("asset_keys", [])]
    out: List[Dict[str, str]] = []
    for f in rec.get("files") or []:
        text = str(f.get("content") or "")
        if str(f.get("path") or "").endswith(".json"):
            try:
                _obj = json.loads(text)

                def _strip_cf(x):
                    if isinstance(x, dict):
                        return {k: _strip_cf(v) for k, v in x.items() if k != "copied_from"}
                    if isinstance(x, list):
                        return [_strip_cf(v) for v in x]
                    return x

                text = json.dumps(_strip_cf(_obj), ensure_ascii=False, sort_keys=True)
            except ValueError:
                pass
        if str(f.get("path") or "") == "README.md":
            text = "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith(
                ("- 新包名：", "- 管线：", "- 资产数：", "- copied_from：", "- 旧 id 已重写")))
        masked = text
        for tok in sorted({str(t) for t in new_tokens if t}, key=len, reverse=True):
            if tok:
                masked = masked.replace(tok, "\x00")
        hits = [t for t in old_tokens if _contains_token(masked, t)]
        if hits:
            out.append(_issue("NF-DPW-011", "copy.residual", f["path"],
                              "旧 id/前缀残留：%s（复制必须完整重写旧 id；近似的 cp 不允许）" % ", ".join(hits[:5]),
                              "把残留的旧 id/前缀改为新 id/前缀，或重新 copy-from-pack；残留旧 id 不允许安装"))
    return out


def _structural_issues(rec: Dict[str, Any]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    files = rec.get("files") or []
    alloc = rec.get("allocation") or {}
    by_kind: Dict[str, List[Dict[str, Any]]] = {k: [] for k in KINDS}
    seen: set = set()
    for f in files:
        rel = str(f.get("path") or "")
        if not _safe_rel(rel):
            issues.append(_issue("NF-DPW-015", "draft.structure", rel or "$.files",
                                 "文件路径不安全/不合法：%r（必须相对 POSIX 路径；无 .. / 反斜杠 / 盘符）" % rel,
                                 "改用相对路径且不含 .. 与反斜杠；越界路径拒绝"))
        if rel in seen:
            issues.append(_issue("NF-DPW-015", "draft.structure", rel, "文件路径重复：%s" % rel,
                                 "每个 path 只能出现一次"))
        seen.add(rel)
        kind = str(f.get("kind") or "")
        if kind not in KINDS:
            issues.append(_issue("NF-DPW-015", "draft.structure", rel, "未知文件类别：%r" % kind,
                                 "kind 只能是 %s" % "/".join(KINDS)))
            continue
        by_kind[kind].append(f)
        if not str(f.get("content") or "").strip():
            issues.append(_issue("NF-DPW-020", "draft.structure", rel, "空文件（空壳不允许安装）：%s" % rel,
                                 "写入实质内容后重新 validate"))
        if _sha256_text(str(f.get("content") or "")) != f.get("digest"):
            issues.append(_issue("NF-DPW-015", "draft.structure", rel, "文件 digest 与 content 不符（可能被手改）",
                                 "用 show/edit 或重新生成；不得只手改 digest"))
        if not any(rel == p or rel.startswith(p) for p in _KIND_PREFIX[kind]):
            issues.append(_issue("NF-DPW-015", "draft.structure", rel, "文件路径与 kind=%s 约定不符" % kind,
                                 "protocol→protocol.yaml；module→modules/；pipeline→pipelines/；asset→assets/；sample→samples/；readme→README.md"))
    for kind in REQUIRED_KINDS:
        if not by_kind[kind]:
            issues.append(_issue("NF-DPW-020", "draft.structure", "$.files",
                                 "缺必需文件类别：%s（缺类/空壳不允许安装）" % kind,
                                 "补齐 %s 文件后重新 validate" % kind))
    # allocation 与生成文件一致
    if len(by_kind["module"]) != len(alloc.get("module_ids") or []):
        issues.append(_issue("NF-DPW-015", "draft.structure", "modules/",
                             "module 文件数 %d != allocation.module_ids %d" % (len(by_kind["module"]), len(alloc.get("module_ids") or [])),
                             "补齐/删除模块文件，或重新生成草案"))
    if len(by_kind["pipeline"]) != len(alloc.get("pipeline_ids") or []):
        issues.append(_issue("NF-DPW-015", "draft.structure", "pipelines/",
                             "pipeline 文件数 %d != allocation.pipeline_ids %d" % (len(by_kind["pipeline"]), len(alloc.get("pipeline_ids") or [])),
                             "补齐/删除管线文件，或重新生成草案"))
    if len(by_kind["sample"]) != len(alloc.get("sample_ids") or []):
        issues.append(_issue("NF-DPW-015", "draft.structure", "samples/",
                             "sample 文件数 %d != allocation.sample_ids %d" % (len(by_kind["sample"]), len(alloc.get("sample_ids") or [])),
                             "补齐/删除样例文件，或重新生成草案"))
    # protocol ↔ allocation / README 双源
    prot = next((f["content"] for f in by_kind["protocol"] if f["path"] == "protocol.yaml"), None)
    pkg: Dict[str, Any] = {}
    if prot is not None:
        try:
            import yaml
            doc = yaml.safe_load(prot) or {}
            pkg = doc.get("package") if isinstance(doc, dict) else {}
            if not isinstance(pkg, dict):
                pkg = {}
        except Exception as exc:  # noqa: BLE001 - 由 schema_lint/self_check 另行给结构化问题
            pkg = {}
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "protocol.yaml 不可解析：%s" % exc, "修复 YAML 语法后重新 validate"))
    if pkg:
        got_ids = [str(x) for x in (pkg.get("module_id_range") or [])]
        if got_ids != list(alloc.get("module_ids") or []):
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "module_id_range 与 allocation.module_ids 不一致（%r != %r）" % (got_ids, alloc.get("module_ids")),
                                 "同步 protocol.yaml module_id_range / modules 与 allocation，或重新生成草案"))
        if str(pkg.get("id") or "") != alloc.get("pack_id"):
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "package.id 与 allocation.pack_id 不一致", "同步 package.id 或用新参数重新生成"))
        if [str(x) for x in (pkg.get("categories") or [])] != [alloc.get("category")]:
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "package.categories 与 allocation.category 不一致", "独占类别须与 category 一致"))
        pls = list(alloc.get("pipeline_ids") or [])
        if pls and str(pkg.get("pipeline") or "") != pls[0]:
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "package.pipeline 与 allocation.pipeline_ids[0] 不一致", "同步 package.pipeline 或重新生成"))
        acount = (pkg.get("assets") or {}).get("count")
        if acount != len(alloc.get("asset_keys") or []):
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "package.assets.count %r != allocation.asset_keys %d" % (acount, len(alloc.get("asset_keys") or [])),
                                 "同步 assets.count 与资产文件数，或重新生成"))
    # asset provenance keys
    prov_file = next((f for f in by_kind["asset"] if f["path"] == "assets/provenance.json"), None)
    if prov_file is not None:
        try:
            pdoc = json.loads(prov_file["content"])
            keys = [str(a.get("key")) for a in (pdoc.get("assets") or []) if isinstance(a, dict)]
            if sorted(keys) != sorted(alloc.get("asset_keys") or []):
                issues.append(_issue("NF-DPW-015", "draft.structure", "assets/provenance.json",
                                     "provenance.json assets[].key 与 allocation.asset_keys 不一致", "同步 provenance 资产键或重新生成"))
        except ValueError:
            issues.append(_issue("NF-DPW-015", "draft.structure", "assets/provenance.json",
                                 "assets/provenance.json 不是合法 JSON", "修复 JSON 后重新 validate"))
    else:
        if by_kind["asset"]:
            issues.append(_issue("NF-DPW-020", "draft.structure", "assets/provenance.json",
                                 "缺 assets/provenance.json（资产须有 provenance 台账）", "补 provenance.json（key/file/module/added）后重验"))
    # README 双源（check14 ⑥ 同口径：包名、管线 id、资产数）
    readme = next((f["content"] for f in by_kind["readme"] if f["path"] == "README.md"), None)
    if readme is not None:
        title = str(rec["params"].get("title") or "")
        pls = list(alloc.get("pipeline_ids") or [])
        if title and title not in readme:
            issues.append(_issue("NF-DPW-015", "draft.structure", "README.md",
                                 "README 缺包名（title=%r；check14 ⑥ 双源一致）" % title, "在 README 标题/正文写入包名 title"))
        if pls and pls[0] not in readme:
            issues.append(_issue("NF-DPW-015", "draft.structure", "README.md",
                                 "README 缺管线 id（%s；check14 ⑥ 双源一致）" % pls[0], "在 README 写入 pipeline id"))
        need_count = str(len(alloc.get("asset_keys") or []))
        if need_count not in readme:
            issues.append(_issue("NF-DPW-015", "draft.structure", "README.md",
                                 "README 缺资产数 %s 字样（check14 ⑥ 双源一致）" % need_count, "在 README 写入 assets.count"))
    issues += _residual_issues(rec)
    return issues


def _copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def _build_validation_root(rec: Dict[str, Any], rp: Path, vroot: Path) -> None:
    """把草案写成 mini repo（community/<pack> + 只读核心镜像），让既有校验器按原代码路径实跑。"""
    pack = str(rec["allocation"]["pack_id"])
    for f in rec.get("files") or []:
        rel = str(f["path"])
        if not _safe_rel(rel):
            continue
        dest = vroot / "community" / pack / Path(*rel.split("/"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(str(f["content"]), encoding="utf-8", newline="\n")
    # 04_模块库 / 03_管线库：仅复制 md（schema_lint / pipelinerun / conformance_scan 的读面）
    for sub, pattern in (("04_模块库", "*/*.md"), ("03_管线库", "*.md")):
        src_dir = rp / sub
        if src_dir.is_dir():
            for s in sorted(src_dir.glob(pattern)):
                _copy_file(s, vroot / sub / s.relative_to(src_dir))
    # protocol/schema 全量 + export_conformance + 其 evidence 文件 + verify.sh（conformance_scan 的导出面判据）
    sdir = rp / "protocol" / "schema"
    if sdir.is_dir():
        for s in sorted(sdir.glob("*.json")):
            _copy_file(s, vroot / "protocol" / "schema" / s.name)
    man = rp / "protocol" / "export_conformance.json"
    if man.is_file():
        _copy_file(man, vroot / "protocol" / "export_conformance.json")
        try:
            mdoc = json.loads(man.read_text(encoding="utf-8"))
            for item in mdoc.get("items") or []:
                for ev in (item.get("evidence") or []) if isinstance(item, dict) else []:
                    src = rp / str(ev)
                    if src.is_file():
                        _copy_file(src, vroot / Path(*str(ev).replace("\\", "/").split("/")))
        except (OSError, ValueError):
            pass
    if (rp / "verify.sh").is_file():
        _copy_file(rp / "verify.sh", vroot / "verify.sh")
    # registry：仅官方核心 modules（protocols=[]）——草稿包尚未在册，故声明 L1
    reg_src = rp / "desktop" / "src" / "core" / "registry.json"
    if reg_src.is_file():
        try:
            real = json.loads(reg_src.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            real = {}
        minimal = {"registry_schema_version": real.get("registry_schema_version", "2"),
                   "schema_name": real.get("schema_name", "nf-registry/1"),
                   "modules": real.get("modules") or [],
                   "protocols": [],
                   "mount_points": real.get("mount_points") or {},
                   "subscriptions": real.get("subscriptions") or {}}
        _atomic_write_text(vroot / "desktop" / "src" / "core" / "registry.json",
                           json.dumps(minimal, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    _atomic_write_text(vroot / "05_资产库" / "provenance.json",
                       json.dumps({"schema_version": "1", "assets": []}, ensure_ascii=False) + "\n")


def _attribute_issue(raw: Any, pack: str) -> Tuple[str, str]:
    """把现有校验器消息里的 community/<pack>/... 前缀还原为草案相对 path + 消息正文。"""
    s = str(raw)
    prefix = "community/" + pack + "/"
    if s.startswith(prefix):
        rest = s[len(prefix):]
        m = re.match(r"^([^ :]+)(?: [^:]*)?:\s?(.*)$", rest, re.S)
        if m:
            return m.group(1), m.group(2)
        return rest.split(":", 1)[0].strip() or "$", rest
    return "$validation-root", s


def _run_validators(rec: Dict[str, Any], rp: Path, root: Optional[Any], digest: str,
                    at: Optional[str] = None) -> Dict[str, Any]:
    import tempfile
    pack = str(rec["allocation"]["pack_id"])
    issues: List[Dict[str, str]] = []
    checks: List[Dict[str, Any]] = []

    sissues = _structural_issues(rec)
    issues += sissues
    checks.append({"name": "draft.structure", "ok": not sissues, "issues": len(sissues),
                   "detail": "六个必需 kind / 路径安全 / digest / allocation 一致 / README 双源 / 复制残留"})

    tmpbase = store_root(root) / "tmp"
    tmpbase.mkdir(parents=True, exist_ok=True)
    vroot = Path(tempfile.mkdtemp(prefix="validate-", dir=str(tmpbase)))
    try:
        _build_validation_root(rec, rp, vroot)
        prot_text = next((str(f["content"]) for f in rec["files"] if f["path"] == "protocol.yaml"), "")
        pipeline_paths: Dict[str, str] = {}
        for f in rec["files"]:
            if f["kind"] == "pipeline":
                m = re.search(r"(?m)^\s*id:\s*(P[0-9]{2,3})\s*$", str(f["content"]))
                if m:
                    pipeline_paths[m.group(1)] = str(f["path"])

        # 1) protocol_wizard.self_check（既有协议 schema 粗校验）
        try:
            from core import protocol_wizard
            warns = list(protocol_wizard.self_check(prot_text) or [])
            for w in warns:
                issues.append(_issue("NF-DPW-015", "protocol.self_check", "protocol.yaml", w,
                                     _FIX_BY_SOURCE["protocol.self_check"]))
            checks.append({"name": "protocol.self_check", "ok": not warns, "issues": len(warns),
                           "detail": "core.protocol_wizard.self_check（01 §6.1 粗校验）"})
        except Exception as exc:  # noqa: BLE001 - 校验器缺件/异常必须 fail-closed，不吞
            issues.append(_issue("NF-DPW-013", "protocol.self_check", "protocol.yaml",
                                 "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                                 "确认 core.protocol_wizard 可导入且仓库完整后重试；校验器失败不放行"))
            checks.append({"name": "protocol.self_check", "ok": False, "issues": 1, "detail": "校验器异常"})

        # 2) schema_lint.scan（check28：protocol/module machine_contract/Pipeline 过 IDL schema）
        try:
            from core import schema_lint
            sl_issues, sl_stats = schema_lint.scan(str(vroot))
            n0 = len(issues)
            for raw in sl_issues:
                path, msg = _attribute_issue(raw, pack)
                issues.append(_issue("NF-DPW-015", "schema_lint", path, msg, _FIX_BY_SOURCE["schema_lint"]))
            checks.append({"name": "schema_lint", "ok": len(issues) == n0, "issues": len(issues) - n0,
                           "detail": "core.schema_lint.scan(check28) stats=%s" % json.dumps(sl_stats, sort_keys=True)})
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("NF-DPW-013", "schema_lint", "protocol.yaml",
                                 "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                                 "确认 core.schema_lint 与 protocol/schema/*.json 在场后重试；校验器失败不放行"))
            checks.append({"name": "schema_lint", "ok": False, "issues": 1, "detail": "校验器异常"})

        # 3) pipelinerun.sweep（既有 pipeline dry-run：nfa 抽象执行）
        try:
            from core import pipelinerun
            pr_issues, pr_stats = pipelinerun.sweep(str(vroot))
            n0 = len(issues)
            for raw in pr_issues:
                s = str(raw)
                m = re.match(r"^(P[0-9]{2,3})[：:]\s*(.*)$", s, re.S)
                if m and m.group(1) in pipeline_paths:
                    issues.append(_issue("NF-DPW-015", "pipelinerun", pipeline_paths[m.group(1)], m.group(2),
                                         _FIX_BY_SOURCE["pipelinerun"]))
                else:
                    issues.append(_issue("NF-DPW-015", "pipelinerun", "$validation-root", s,
                                         _FIX_BY_SOURCE["pipelinerun"]))
            checks.append({"name": "pipelinerun", "ok": len(issues) == n0, "issues": len(issues) - n0,
                           "detail": "core.pipelinerun.sweep: pipelines=%s hard=%d" % (pr_stats.get("pipelines"), len(pr_issues))})
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("NF-DPW-013", "pipelinerun", "pipelines/",
                                 "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                                 "确认 core.pipelinerun 与 03_管线库/04_模块库 在场后重试；校验器失败不放行"))
            checks.append({"name": "pipelinerun", "ok": False, "issues": 1, "detail": "校验器异常"})

        # 4) conformance_scan.scan（check29：conformance 声明 <= 可证级别）
        try:
            from core import conformance_scan
            cf_issues, cf_stats = conformance_scan.scan(str(vroot))
            n0 = len(issues)
            for raw in cf_issues:
                path, msg = _attribute_issue(raw, pack)
                issues.append(_issue("NF-DPW-015", "conformance_scan", path, msg, _FIX_BY_SOURCE["conformance_scan"]))
            checks.append({"name": "conformance_scan", "ok": len(issues) == n0, "issues": len(issues) - n0,
                           "detail": "core.conformance_scan.scan(check29) stats=%s" % json.dumps(cf_stats, sort_keys=True)})
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("NF-DPW-013", "conformance_scan", "protocol.yaml",
                                 "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                                 "确认 core.conformance_scan 与 protocol/export_conformance.json 在场后重试；校验器失败不放行"))
            checks.append({"name": "conformance_scan", "ok": False, "issues": 1, "detail": "校验器异常"})

        # 5) V6-14 组合工作台投影：pack_combo.combine 证书合法、gaps 为空（消费方可选）
        try:
            from core import combo_workbench as cw
            proj = cw.project(str(vroot), {"packs": [pack], "modules": [], "assets": []})
            result = proj.get("result") or {}
            gaps = list(result.get("gaps") or [])
            n0 = len(issues)
            if not result.get("legal"):
                if gaps:
                    for g in gaps:
                        issues.append(_issue("NF-DPW-021", "v6_14_workbench", "allocation",
                                             "组合投影 gap %s:%s — %s" % (g.get("kind"), g.get("target"), g.get("detail")),
                                             str(g.get("fix") or _FIX_BY_SOURCE["v6_14_workbench"])))
                else:
                    issues.append(_issue("NF-DPW-021", "v6_14_workbench", "allocation",
                                         "组合投影非法（legal=false）但无 gaps", _FIX_BY_SOURCE["v6_14_workbench"]))
            checks.append({"name": "v6_14_workbench", "ok": result.get("legal") is True,
                           "issues": len(issues) - n0,
                           "detail": "combo_workbench.project(pack_combo.combine): legal=%s gaps=%d selection_digest=%s"
                                     % (result.get("legal"), len(gaps), proj.get("selection_digest"))})
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("NF-DPW-013", "v6_14_workbench", "allocation",
                                 "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                                 "确认 V6-14 combo_workbench/pack_combo 可用后重试；校验器失败不放行"))
            checks.append({"name": "v6_14_workbench", "ok": False, "issues": 1, "detail": "校验器异常"})
    finally:
        shutil.rmtree(vroot, ignore_errors=True)

    ok = (len(issues) == 0) and all(bool(c.get("ok")) for c in checks)
    return {"ok": ok, "evaluated_digest": digest,
            "validated_digest": digest if ok else None,
            "validated_at": _now(at), "validator": VALIDATOR_LABEL,
            "issues": issues, "checks": checks}


def validate_draft(root: Optional[Any] = None, repo: Optional[Any] = None,
                   draft_id: str = "", at: Optional[str] = None) -> Dict[str, Any]:
    """实跑既有校验器：issues 每条有 code/source/path/message/fix；ok 才写 validated_digest=draft_digest。"""
    rt, rp = _root_path(root), _repo_path(repo)
    rec = _load_draft(rt, draft_id)
    validation = _run_validators(rec, rp, rt, rec["draft_digest"], at)
    rec["validation"] = validation
    rec["state"] = derive_state(rec)
    _save_draft(rt, rec)
    return rec


# ------------------------------------------------------------------ edit
def edit_draft(root: Optional[Any] = None, repo: Optional[Any] = None, draft_id: str = "",
               *, params: Optional[Dict[str, Any]] = None, file_path: Optional[str] = None,
               content: Optional[str] = None, at: Optional[str] = None) -> Dict[str, Any]:
    """改参数（模板草案重新渲染）或改某个生成文件内容；改后旧 validation 自动失效（state=stale），必须重验。"""
    rt, rp = _root_path(root), _repo_path(repo)
    rec = _load_draft(rt, draft_id)
    if rec["state"] == "installed" or (rec.get("install") or {}).get("status") == "installed":
        raise WizardError("NF-DPW-023", "已安装草案不可再改（%s）；安装包保留只读快照" % rec["id"],
                          fix="新建草案或直接编辑本地安装包（本向导不提供已安装草案回写）", exit_code=3)
    if params is not None and file_path is not None:
        raise WizardError("NF-DPW-012", "edit 一次只能改参数或改一个文件", fix="分两次 edit 调用", exit_code=2)
    if params is not None:
        if rec["basis"].get("copied_from"):
            raise WizardError("NF-DPW-012", "复制来源草案不支持参数重生成（可改文件内容，或重新 copy 新草案）",
                              fix="用 edit --file <path> --content/--from-file 改文件；或 domain-pack copy 重新复制",
                              exit_code=3)
        if not isinstance(params, dict):
            raise WizardError("NF-DPW-003", "params 补丁必须是 object", fix="传 {title: ...} 形式", exit_code=2)
        merged = {k: rec["params"].get(k) for k in PARAM_KEYS}
        for k, v in params.items():
            if k not in PARAM_KEYS:
                raise WizardError("NF-DPW-003", "未知参数：%s" % k, fix="只用 %s" % ", ".join(PARAM_KEYS),
                                  path="$.params.%s" % k, exit_code=2)
            merged[k] = v
        p = normalize_params(merged)
        tpl = builtin_template()
        tref = template_ref(tpl)
        ns = scan_namespace(rp, rt)
        alloc = allocate_new(p, ns)
        ctx = _new_context(p, alloc, tref, rec["id"])
        files = _new_files(ctx, tpl)
        new_rec = compose_record(tref, p, alloc, files, None, validation=rec.get("validation"),
                                 install=None, draft_id=rec["id"])
        _save_draft(rt, new_rec)
        return new_rec
    if file_path is not None:
        if content is None:
            raise WizardError("NF-DPW-012", "edit --file 需要新内容（content / --from-file）", fix="补 --content 或 --from-file", exit_code=2)
        files = copy.deepcopy(rec["files"])
        hit = next((f for f in files if f["path"] == file_path), None)
        if hit is None:
            raise WizardError("NF-DPW-012", "草案无此文件：%s" % file_path,
                              fix="只能改既有生成文件；path 见 nf domain-pack show 的 files[]",
                              path="$.files", exit_code=2)
        if str(hit["content"]) == str(content):
            return rec
        hit["content"] = str(content)
        new_rec = compose_record(rec["basis"]["template"], rec["params"], rec["allocation"],
                                 files, rec["basis"].get("copied_from"),
                                 validation=rec.get("validation"), install=None, draft_id=rec["id"])
        _save_draft(rt, new_rec)
        return new_rec
    raise WizardError("NF-DPW-012", "edit 需要 params 或 file_path", fix="传 --title ... 或 --file <path> --content ...", exit_code=2)


# ------------------------------------------------------------------ copy from existing pack
def _tree_digest_of(root: Path) -> str:
    rows: List[List[str]] = []
    for p in root.rglob("*"):
        if p.is_file():
            rows.append([p.relative_to(root).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest()])
    rows.sort(key=lambda r: r[0])
    return canonical_digest(rows)


def _rewrite_text(text: str, pairs: Sequence[Tuple[str, str]]) -> str:
    out = str(text)
    for old, new in pairs:
        if not old or old == new:
            continue
        if re.fullmatch(r"[A-Za-z0-9_]+", old):
            out = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(old) + r"(?![A-Za-z0-9_])", lambda _m, n=new: n, out)
        else:
            out = out.replace(old, new)
    return out


def _force_conformance_l1(text: str) -> str:
    return re.sub(r"(?m)^(\s*conformance:\s*)\"?'?L[0-9]\"?'?\s*$", lambda m: m.group(1) + '"L1"', text)


def _unique_asset_key(base: str, used: set) -> str:
    key = re.sub(r"[^A-Z0-9_]", "_", base.upper()).strip("_") or "ASSET"
    cand = key[:60]
    i = 2
    while cand in used:
        cand = ("%s_%d" % (key[:55], i))[:60]
        i += 1
    used.add(cand)
    return cand


def copy_pack(root: Optional[Any] = None, repo: Optional[Any] = None, source_pack: str = "",
              *, pack_id: Optional[str] = None, title: Optional[str] = None,
              category: Optional[str] = None, version: Optional[str] = None,
              license: Optional[str] = None, language: Optional[str] = None,
              description: Optional[str] = None, at: Optional[str] = None) -> Dict[str, Any]:
    """从现有域包复制为新 id 的完整草案：旧 id/前缀/管线/资产键全部重写，残留即失败；源包只读。"""
    import yaml
    from core import conformance_scan as csc
    rt, rp = _root_path(root), _repo_path(repo)
    src_names = str(source_pack or "").strip()
    if not src_names:
        raise WizardError("NF-DPW-011", "copy 需要 source_pack（community/<包名> 或本地已安装包名）",
                          fix="用 nf domain-pack check --json 或 nf combine workbench catalog 查源包名", exit_code=2)
    cand = [rp / "community" / src_names, installed_root(rt) / src_names]
    src_dir = next((d for d in cand if (d / "protocol.yaml").is_file()), None)
    if src_dir is None:
        raise WizardError("NF-DPW-011", "源包不存在或没有 protocol.yaml：%s" % src_names,
                          fix="检查源包名与 --repo；不得对缺 protocol.yaml 的目录复制", exit_code=1)
    before = _tree_digest_of(src_dir)
    try:
        src_doc = yaml.safe_load((src_dir / "protocol.yaml").read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        raise WizardError("NF-DPW-011", "源包 protocol.yaml 不可解析：%s（%s）" % (src_names, exc),
                          fix="修复源包或换一个源包；不近似复制损坏包") from exc
    pkg = src_doc.get("package") or {}
    old_pack_id = str(pkg.get("id") or src_dir.name)
    old_name = str(pkg.get("name") or old_pack_id)
    old_version = str(pkg.get("version") or "1.0.0")
    if not SEMVER_RE.fullmatch(old_version):
        old_version = "1.0.0"
    old_cats = [str(c) for c in (pkg.get("categories") or []) if str(c).strip()]
    if not old_cats:
        raise WizardError("NF-DPW-011", "源包 %s 缺 categories，无法确定旧前缀并完整重写" % src_names,
                          fix="选择带独占类别的域包作为复制源", exit_code=1)
    old_category = old_cats[0]
    ns = scan_namespace(rp, rt)
    slug_src = _slug(src_dir.name)
    new_pack = str(pack_id).strip() if pack_id is not None and str(pack_id).strip() else ("新域域包-" + slug_src)
    new_cat = str(category).strip() if category is not None and str(category).strip() else ("新域-" + slug_src)
    new_title = str(title).strip() if title is not None and str(title).strip() else new_pack

    # --- source module inventory
    mod_files = sorted((src_dir / "modules").glob("*.md")) if (src_dir / "modules").is_dir() else []
    if not mod_files:
        raise WizardError("NF-DPW-011", "源包 %s 没有 modules/*.md（组合包/空包不能按域包模板复制）" % src_names,
                          fix="选择带模块的域包作为复制源", exit_code=1)
    range_ids = [str(x) for x in (pkg.get("module_id_range") or [])]
    if len(range_ids) != len(mod_files):
        raise WizardError("NF-DPW-011", "源包 %s 的 module_id_range(%d) 与 modules 文件数(%d) 不一致，无法完整改写"
                          % (src_names, len(range_ids), len(mod_files)),
                          fix="修复源包登记一致后再复制；不近似复制", exit_code=1)
    src_mods: List[Dict[str, Any]] = []
    for i, mf in enumerate(mod_files):
        text = mf.read_text(encoding="utf-8")
        parsed = csc._fence_yaml(text, "machine_contract") or {}
        mc = parsed.get("machine_contract") if isinstance(parsed, dict) else None
        old_mid = str((mc or {}).get("id") or range_ids[i]) if isinstance(mc, dict) else range_ids[i]
        if old_mid not in range_ids:
            raise WizardError("NF-DPW-011", "源包模块文档 %s 的 id=%s 不在 protocol.module_id_range 内，无法完整改写"
                              % (mf.name, old_mid), fix="修复源包登记一致后再复制", exit_code=1)
        src_mods.append({"old_id": old_mid, "file": mf.name, "text": text,
                         "layer": str((mc or {}).get("layer") or "P40") if isinstance(mc, dict) else "P40",
                         "name": str((mc or {}).get("name") or mf.stem.split("_", 1)[-1]) if isinstance(mc, dict) else mf.stem,
                         "publish": [str(x) for x in (((mc or {}).get("events") or {}).get("publish") or [])] if isinstance(mc, dict) else []})
    if len({m["old_id"] for m in src_mods}) != len(src_mods):
        raise WizardError("NF-DPW-011", "源包模块 id 重复，无法一一改写", fix="修复源包后再复制", exit_code=1)
    src_mods.sort(key=lambda m: range_ids.index(m["old_id"]))
    old_module_ids = [m["old_id"] for m in src_mods]

    # --- source pipeline inventory
    pipe_files = sorted((src_dir / "pipelines").glob("*.md")) if (src_dir / "pipelines").is_dir() else []
    if not pipe_files:
        raise WizardError("NF-DPW-011", "源包 %s 没有 pipelines/*.md，无法完整复制" % src_names,
                          fix="选择带管线的域包作为复制源", exit_code=1)
    src_pipes: List[Dict[str, Any]] = []
    for pf in pipe_files:
        t = pf.read_text(encoding="utf-8")
        m = re.search(r"(?m)^\s*id:\s*(P[0-9]{2,3})\s*$", t)
        if not m:
            raise WizardError("NF-DPW-011", "源包管线文件 %s 缺 id，无法完整改写" % pf.name,
                              fix="修复源包管线声明后再复制", exit_code=1)
        src_pipes.append({"old_id": m.group(1), "file": pf.name, "text": t})
    if len({p["old_id"] for p in src_pipes}) != len(src_pipes):
        raise WizardError("NF-DPW-011", "源包管线 id 重复，无法一一改写", fix="修复源包后再复制", exit_code=1)
    old_pipeline_ids = [p["old_id"] for p in src_pipes]

    # --- source asset inventory
    asset_dir = src_dir / "assets"
    src_asset_files: List[str] = []
    if asset_dir.is_dir():
        src_asset_files = sorted(p.relative_to(asset_dir).as_posix() for p in asset_dir.rglob("*")
                                 if p.is_file() and p.name != "provenance.json")
    src_prov: Dict[str, Any] = {}
    prov_path = asset_dir / "provenance.json"
    if prov_path.is_file():
        try:
            src_prov = json.loads(prov_path.read_text(encoding="utf-8")) or {}
        except ValueError as exc:
            raise WizardError("NF-DPW-011", "源包 assets/provenance.json 不可解析：%s" % exc,
                              fix="修复源包 provenance 后再复制", exit_code=1) from exc
    src_assets: List[Dict[str, Any]] = []
    for entry in (src_prov.get("assets") or []):
        if not isinstance(entry, dict):
            continue
        f = str(entry.get("file") or "")
        if not f or f not in src_asset_files:
            raise WizardError("NF-DPW-011", "源包 provenance 指向缺失资产文件：%r，无法完整复制" % f,
                              fix="修复源包资产台账后再复制（不近似复制）", exit_code=1)
        src_assets.append(dict(entry))
    listed = {str(a.get("file")) for a in src_assets}
    for rel in src_asset_files:
        if rel in listed:
            continue
        stem = rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        src_assets.append({"file": rel, "key": _unique_asset_key("DP%s_%s" % (slug_src, stem), set()),
                           "version": "1.0", "status": "active",
                           "module": src_mods[0]["old_id"], "added": TEMPLATE_DATE,
                           "source": "从 %s 复制的未登记资产（向导补 provenance）" % src_names})
    if not src_assets:
        src_assets.append({"file": None, "key": "DOMAIN_ASSET", "version": "1.0", "status": "active",
                           "module": src_mods[0]["old_id"], "added": TEMPLATE_DATE,
                           "source": "源包无资产：向导模板补齐占位资产"})
    old_asset_keys = [str(a.get("key")) for a in src_assets]

    # --- new allocation
    expected = [("pack", new_pack), ("category", new_cat)]
    conflicts: List[Dict[str, str]] = []
    if new_pack in ns["pack_ids"]:
        conflicts.append({"namespace": "pack", "value": new_pack, "owner": ns["pack_ids"][new_pack],
                          "fix": "换一个未占用的 --pack-id（新包目录名/唯一标识）"})
    if new_cat in ns["categories"] or new_cat in ns["pack_ids"]:
        conflicts.append({"namespace": "category", "value": new_cat,
                          "owner": ns["categories"].get(new_cat) or ns["pack_ids"].get(new_cat, "namespace"),
                          "fix": "换一个未占用的 --category（独占类别不可共用）"})
    if new_cat in old_cats or any(new_cat == c for c in old_cats):
        conflicts.append({"namespace": "category", "value": new_cat, "owner": "source:" + src_names,
                          "fix": "新 category 不能等于旧 category；复制必须换新前缀"})
    if conflicts:
        sug = {"pack_ids": [c for c in (_suggest_pack_id(new_pack, ns),) if c],
               "categories": [_suggest_free_category(new_cat, ns)],
               "pipeline_ids": available_pipeline_ids(ns, 3)}
        raise WizardError("NF-DPW-004", "复制目标命名空间冲突：%s" % "；".join(
            "%s:%s" % (c["namespace"], c["value"]) for c in conflicts[:4]),
            fix=conflicts[0]["fix"], path="$.allocation", exit_code=3,
            details={"conflicts": conflicts, "suggestions": sug})
    new_pipe_ids = available_pipeline_ids(ns, len(old_pipeline_ids))
    if len(new_pipe_ids) < len(old_pipeline_ids):
        raise WizardError("NF-DPW-004", "可用管线号不足（需要 %d 个）" % len(old_pipeline_ids),
                          fix="减少源包管线数量或清理占用", exit_code=3)
    slug_new = _slug(new_pack)
    stem_prefix = "Dp" + slug_new
    new_mod_ids = ["%s:M%02d" % (new_cat, i + 1) for i in range(len(src_mods))]
    for i, mid in enumerate(new_mod_ids):
        if mid in ns["module_ids"]:
            raise WizardError("NF-DPW-004", "新模块号已被占用：%s（属 %s）" % (mid, ns["module_ids"][mid]),
                              fix="换 --category 使类内段独占", exit_code=3)
    for i in range(len(src_mods)):
        st = stem_prefix + "M%02d" % (i + 1)
        if st in ns["module_stems"] or st in ns["core_stems"]:
            raise WizardError("NF-DPW-004", "新模块文件名裸号与已有冲突：%s" % st,
                              fix="换 --pack-id 改变哈希前缀", exit_code=3)
    used_keys = set(ns["asset_keys"])
    new_asset_keys: List[str] = []
    for k in old_asset_keys:
        new_asset_keys.append(_unique_asset_key("DP%s_%s" % (slug_new.upper(), k), used_keys))

    # --- token rewrite mapping (longest old token first)
    mp: Dict[str, str] = {}

    def _map(old: Any, new: Any) -> None:
        o, n = str(old or ""), str(new or "")
        if not o or not n or o == n:
            return
        if o in mp and mp[o] != n:
            return
        mp[o] = n

    for c in old_cats:
        _map(c, new_cat)
    _map(old_name, new_title)
    _map(old_pack_id, new_title if old_name == old_pack_id else new_pack)
    _map(src_dir.name, new_pack)
    for i, om in enumerate(src_mods):
        _map(om["old_id"], new_mod_ids[i])
    for i, op in enumerate(src_pipes):
        _map(op["old_id"], new_pipe_ids[i])
    for i, ok in enumerate(old_asset_keys):
        _map(ok, new_asset_keys[i])
    pairs = sorted(mp.items(), key=lambda kv: (-len(kv[0]), kv[0]))

    new_version = str(version).strip() if version is not None and str(version).strip() else "0.1.0"
    new_license = str(license).strip() if license is not None and str(license).strip() else str(pkg.get("license") or "未声明")
    new_language = str(language).strip() if language is not None and str(language).strip() else "zh-CN"
    new_desc = (str(description).strip() if description is not None and str(description).strip()
                else "从现有包 %s 复制并重写旧 id 的新域包草案" % src_names)
    params = normalize_params({"domain": new_cat, "category": new_cat, "pack_id": new_pack,
                               "title": new_title, "module_prefix": new_cat + ":M",
                               "version": new_version, "license": new_license,
                               "language": new_language, "description": new_desc,
                               "module_count": len(new_mod_ids), "pipeline_count": len(new_pipe_ids),
                               "asset_count": len(new_asset_keys), "sample_count": 1})
    cf: Dict[str, Any] = {"pack": src_dir.name, "id": old_pack_id, "version": old_version,
                          "tree_digest": before, "old_category": old_category,
                          "old_module_ids": old_module_ids, "old_pipeline_ids": old_pipeline_ids,
                          "old_asset_keys": old_asset_keys}
    allocation = {"pack_id": new_pack, "category": new_cat, "module_ids": new_mod_ids,
                  "pipeline_ids": new_pipe_ids, "asset_keys": new_asset_keys, "sample_ids": ["S01"]}
    tpl = builtin_template()
    tref = template_ref(tpl)
    did = draft_id_of(tref, params, allocation, cf)

    # --- build files
    files: List[Dict[str, str]] = []
    # module docs: rewrite + force conformance L1; filenames get new hash stem
    copied_mods_for_ctx: List[Dict[str, Any]] = []
    for i, om in enumerate(src_mods):
        ntext = _force_conformance_l1(_rewrite_text(om["text"], pairs))
        parsed = csc._fence_yaml(ntext, "machine_contract") or {}
        nmc = parsed.get("machine_contract") if isinstance(parsed, dict) else None
        if not isinstance(nmc, dict) or str(nmc.get("id")) != new_mod_ids[i]:
            raise WizardError("NF-DPW-011", "模块 %s 无法完整重写为新 id %s（machine_contract.id 不匹配）"
                              % (om["file"], new_mod_ids[i]),
                              fix="源包模块文档格式特殊；请换源包或手写模板草案", exit_code=1)
        rest = om["file"].split("_", 1)[1] if "_" in om["file"] else om["file"]
        nrest = _rewrite_text(rest, pairs)
        nfname = "%sM%02d_%s" % (stem_prefix, i + 1, nrest)
        if not nfname.endswith(".md"):
            nfname += ".md"
        files.append({"kind": "module", "path": "modules/" + nfname, "content": ntext})
        copied_mods_for_ctx.append({"id": new_mod_ids[i], "layer": str(nmc.get("layer") or om["layer"]),
                                    "name": str(nmc.get("name") or om["name"]),
                                    "desc": "从现有域包复制（新 id 已重写）；作者须补全本域语义",
                                    "publish": [str(x) for x in ((nmc.get("events") or {}).get("publish") or [])]})
    # pipelines
    for i, op in enumerate(src_pipes):
        ptext = _rewrite_text(op["text"], pairs)
        if not re.search(r"(?m)^\s*id:\s*" + re.escape(new_pipe_ids[i]) + r"\s*$", ptext):
            raise WizardError("NF-DPW-011", "管线 %s 无法完整重写为新 id %s" % (op["file"], new_pipe_ids[i]),
                              fix="源包管线声明格式特殊；请换源包", exit_code=1)
        oname = op["file"]
        if oname.startswith(op["old_id"]):
            oname = new_pipe_ids[i] + oname[len(op["old_id"]):]
        oname = _rewrite_text(oname, pairs)
        if not oname.startswith(new_pipe_ids[i]):
            oname = "%s_%s" % (new_pipe_ids[i], oname)
        files.append({"kind": "pipeline", "path": "pipelines/" + oname, "content": ptext})
    # assets
    new_assets: List[Dict[str, Any]] = []
    synthetic_assets: List[str] = []
    for old_entry, nk in zip(src_assets, new_asset_keys):
        omid0 = str(old_entry.get("module") or "")
        if not old_entry.get("file"):
            new_assets.append({"file": nk + ".md", "key": nk, "version": "1.0", "status": "active",
                               "module": mp.get(omid0) or new_mod_ids[0], "added": TEMPLATE_DATE,
                               "source": "源包无资产：向导模板补齐占位资产（作者须补全真实域知识）"})
            synthetic_assets.append(nk)
            continue
        of = str(old_entry["file"])
        nf = "/".join(_rewrite_text(part, pairs) for part in of.split("/"))
        srcf = asset_dir / Path(*of.split("/"))
        try:
            atext = srcf.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise WizardError("NF-DPW-011", "资产文件不可读/非 UTF-8：%s（%s）" % (of, exc),
                              fix="换一个纯文本资产源包或先修复源包", exit_code=1) from exc
        files.append({"kind": "asset", "path": "assets/" + nf, "content": _rewrite_text(atext, pairs)})
        omid = str(old_entry.get("module") or "")
        nmid = mp.get(omid) or new_mod_ids[0]
        new_assets.append({"file": nf, "key": nk, "version": str(old_entry.get("version") or "1.0"),
                           "status": str(old_entry.get("status") or "active"),
                           "module": nmid,
                           "added": str(old_entry.get("added") or TEMPLATE_DATE),
                           "source": _rewrite_text(str(old_entry.get("source") or "从 %s 复制" % src_names), pairs)})
    prov_doc = {"schema_version": "1", "tier": "local", "generated_by": "nf-domain-pack-wizard",
                "template": tref, "copied_from": cf, "assets": new_assets}
    files.append({"kind": "asset", "path": "assets/provenance.json",
                  "content": json.dumps(prov_doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"})
    # protocol (fresh from template so conformance=L1 + 新 ids/readme 双源)
    ctx = {"params": params, "allocation": allocation, "template": tref, "slug": slug_new,
           "stem": stem_prefix, "draft_id": did, "params_digest": canonical_digest(params),
           "copied_from": cf, "modules": copied_mods_for_ctx}
    for sk in synthetic_assets:
        idx = new_asset_keys.index(sk)
        files.append({"kind": "asset", "path": "assets/" + sk + ".md",
                      "content": _render_asset_doc(ctx, tpl, idx, sk)})
    files.append({"kind": "protocol", "path": "protocol.yaml", "content": _render_protocol(ctx, tpl)})
    # samples (always template-generated so schema-valid)
    for idx in range(len(allocation["sample_ids"])):
        files.append({"kind": "sample", "path": "samples/sample_%02d.json" % (idx + 1),
                      "content": _render_sample_doc(ctx, idx)})
    # README: rewrite source README + append 向导复制信息 sync block
    src_readme = src_dir / "README.md"
    if src_readme.is_file():
        rtext = _rewrite_text(src_readme.read_text(encoding="utf-8"), pairs)
    else:
        rtext = "# %s\n" % new_title
    sync_block = ("\n\n## 向导复制信息\n\n- 新包名：%s\n- 管线：%s\n- 资产数：%d\n"
                  "- copied_from：%s（id=%s, version=%s, tree_digest=%s）\n"
                  "- 旧 id 已重写为新前缀；源包只读未改（复制前后 tree digest 一致）。\n"
                  % (new_title, "、".join(new_pipe_ids), len(new_asset_keys), src_dir.name,
                     old_pack_id, old_version, cf["tree_digest"]))
    rtext = rtext.rstrip() + sync_block
    files.append({"kind": "readme", "path": "README.md", "content": rtext})
    for f in files:
        f["digest"] = _sha256_text(f["content"])

    rec = compose_record(tref, params, allocation, files, cf, draft_id=did)
    sissues = _structural_issues(rec)
    if sissues:
        raise WizardError("NF-DPW-011", "复制无法完整重写/生成（%d 项）：%s" % (len(sissues), sissues[0]["message"]),
                          fix=sissues[0]["fix"], path=sissues[0]["path"], exit_code=1,
                          details={"issues": sissues, "conflicts": []})
    after = _tree_digest_of(src_dir)
    if after != before:
        raise WizardError("NF-DPW-019", "源包在复制过程中被修改（%s）" % src_names,
                          fix="复制必须只读源包；检查并发写者后重试", exit_code=1,
                          details={"before": before, "after": after})
    path = draft_path(rt, did)
    if path.exists():
        existing = _load_draft(rt, did)
        if existing["draft_digest"] == rec["draft_digest"]:
            return existing
        raise WizardError("NF-DPW-005", "草案 id 冲突：%s 已存在且内容不同" % did,
                          fix="显式换 --pack-id/--category 或删除旧草案后重试", path="$.id", exit_code=3)
    _save_draft(rt, rec)
    return rec


# ------------------------------------------------------------------ install / catalog / local repo view
def _load_catalog(root: Optional[Any]) -> Dict[str, Any]:
    p = catalog_path(root)
    if not p.is_file():
        return {"schema": CATALOG_SCHEMA, "entries": []}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WizardError("NF-DPW-016", "本地安装清单 catalog.json 不可读/非 JSON：%s" % exc,
                          fix="从备份恢复 catalog.json；不覆盖损坏清单；检查数据根权限", path=str(p)) from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        raise WizardError("NF-DPW-016", "本地安装清单 catalog.json 结构非法（entries 非数组）",
                          fix="从备份恢复 catalog.json；不覆盖损坏清单", path=str(p))
    return doc


def _tree_digest_of_record(rec: Dict[str, Any]) -> str:
    return canonical_digest(_file_digest_rows(rec["files"]))


def _write_staged_file(dest: Path, text: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8", newline="\n")


def _write_catalog(root: Optional[Any], doc: Dict[str, Any]) -> None:
    _atomic_write_text(catalog_path(root),
                       json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n")


def _link_dir(target: Path, link: Path) -> None:
    if os.path.lexists(str(link)):
        return
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        try:
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
            return
        except (OSError, AttributeError):
            pass
    try:
        os.symlink(str(target), str(link), target_is_directory=True)
        return
    except OSError:
        shutil.copytree(target, link)


def _link_or_copy_file(src: Path, dst: Path) -> None:
    if not src.is_file() or os.path.lexists(str(dst)):
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def ensure_local_repo(root: Optional[Any] = None, repo: Optional[Any] = None) -> Path:
    """本地仓库视图（读）：community/<107 源包 junction + 本次本地安装包> + 只读核心镜像。

    供 V6-14 组合工作台/ V6-15 相容性报告选中本地安装包：
      nf combine workbench catalog --repo <root>/domain_packs/local_repo
    视图是派生缓存：安装成功是事实；视图构建失败不阻断安装（install.local_repo=null）。
    """
    rt, rp = _root_path(root), _repo_path(repo)
    view = local_repo_dir(rt)
    view.mkdir(parents=True, exist_ok=True)
    comm = view / "community"
    comm.mkdir(exist_ok=True)
    wanted: Dict[str, Path] = {}
    for base in (rp / "community", installed_root(rt)):
        if base.is_dir():
            for d in sorted(base.iterdir()):
                if d.is_dir() and (d / "protocol.yaml").is_file():
                    wanted.setdefault(d.name, d)
    for name, target in wanted.items():
        _link_dir(target, comm / name)
    for sub in ("04_模块库", "03_管线库", "protocol", "05_资产库"):
        if (rp / sub).is_dir():
            _link_dir(rp / sub, view / sub)
    _link_or_copy_file(rp / "desktop" / "src" / "core" / "registry.json",
                      view / "desktop" / "src" / "core" / "registry.json")
    _link_or_copy_file(rp / "02_联动注册表.md", view / "02_联动注册表.md")
    _link_or_copy_file(rp / "verify.sh", view / "verify.sh")
    return view


def _install_conflicts(rec: Dict[str, Any], ns: Dict[str, Any], catalog: Dict[str, Any],
                       target: Path) -> List[Dict[str, str]]:
    alloc = rec["allocation"]
    out: List[Dict[str, str]] = []
    if alloc["pack_id"] in ns["pack_ids"]:
        out.append({"namespace": "pack", "value": alloc["pack_id"], "owner": ns["pack_ids"][alloc["pack_id"]],
                    "fix": "换 pack_id（不能覆盖已有 community 包或本地已安装包）"})
    if alloc["category"] in ns["categories"]:
        out.append({"namespace": "category", "value": alloc["category"], "owner": ns["categories"][alloc["category"]],
                    "fix": "换 category（独占类别不可共用；已有包不覆盖）"})
    for mid in alloc["module_ids"]:
        if mid in ns["module_ids"]:
            out.append({"namespace": "module", "value": mid, "owner": ns["module_ids"][mid],
                        "fix": "换模块号/类别；不能与既有模块重号"})
    for pid in alloc["pipeline_ids"]:
        if pid in ns["pipeline_ids"]:
            out.append({"namespace": "pipeline", "value": pid, "owner": ns["pipeline_ids"][pid],
                        "fix": "换管线号（全库唯一且避让层位/官方 id）"})
    for key in alloc["asset_keys"]:
        if key in ns["asset_keys"]:
            out.append({"namespace": "asset", "value": key, "owner": ns["asset_keys"][key],
                        "fix": "换资产键；键全局唯一"})
    for e in catalog.get("entries") or []:
        if isinstance(e, dict) and e.get("pack_id") == alloc["pack_id"]:
            out.append({"namespace": "pack", "value": alloc["pack_id"], "owner": "local-catalog",
                        "fix": "本地 catalog 已有同名包；不覆盖"})
    if target.exists():
        out.append({"namespace": "install_path", "value": str(target), "owner": "filesystem",
                    "fix": "安装目标目录已存在；不覆盖任何已有目录"})
    return out


def install_draft(root: Optional[Any] = None, repo: Optional[Any] = None, draft_id: str = "",
                  *, confirm: bool = False, at: Optional[str] = None) -> Dict[str, Any]:
    """validate ok + confirm → staging → 原子改名 → catalog（失败回滚）→ 本地库。不覆盖任何已有。"""
    rt, rp = _root_path(root), _repo_path(repo)
    rec = _load_draft(rt, draft_id)
    if confirm is not True:
        raise WizardError("NF-DPW-007", "安装需显式确认（--confirm / MCP consent=true）",
                          fix="确认草案、校验结果与安装目标后带 --confirm 重试；无确认零副作用",
                          path="$.confirm", exit_code=3)
    if rec["state"] == "installed":
        raise WizardError("NF-DPW-008", "草案已安装（%s）；不重复安装、不覆盖" % rec["id"],
                          fix="用 nf domain-pack list 查看已安装记录；需要新版本请新建草案", exit_code=3)
    v = rec.get("validation")
    fresh_ok = (rec["state"] == "validated" and isinstance(v, dict) and v.get("ok") is True
                and v.get("evaluated_digest") == rec["draft_digest"]
                and v.get("validated_digest") == rec["draft_digest"]
                and not (v.get("issues") or []))
    if not fresh_ok:
        raise WizardError("NF-DPW-006", "安装被拒：草案不是 fresh validated（state=%s）" % rec["state"],
                          fix="先 nf domain-pack validate <id> 到 state=validated；修改后旧校验失效须重验",
                          path="$.validation", exit_code=3)
    sissues = _structural_issues(rec)
    if sissues:
        raise WizardError("NF-DPW-020", "安装被拒：草案结构/类别不完整（%s）" % sissues[0]["message"],
                          fix=sissues[0]["fix"], path=sissues[0]["path"], exit_code=3,
                          details={"issues": sissues})
    alloc = rec["allocation"]
    pack = str(alloc["pack_id"])
    ns = scan_namespace(rp, rt)
    catalog = _load_catalog(rt)
    target = installed_root(rt) / pack
    conflicts = _install_conflicts(rec, ns, catalog, target)
    if conflicts:
        raise WizardError("NF-DPW-008", "安装目标已被占用：%s" % "；".join(
            "%s:%s（%s）" % (c["namespace"], c["value"], c["owner"]) for c in conflicts[:4]),
            fix=conflicts[0]["fix"], path=conflicts[0]["value"], exit_code=3,
            details={"conflicts": conflicts})
    stage = staging_root(rt) / ("%s__%s__%s" % (pack, rec["id"][-8:], os.getpid()))
    catalog_file = catalog_path(rt)
    catalog_before = catalog_file.read_bytes() if catalog_file.is_file() else None
    moved = False
    catalog_written = False
    entry = {"pack_id": pack, "version": rec["params"]["version"], "title": rec["params"]["title"],
             "draft_id": rec["id"], "draft_digest": rec["draft_digest"],
             "tree_digest": _tree_digest_of_record(rec), "installed_at": _now(at),
             "path": "installed/" + pack, "template": rec["basis"]["template"],
             "copied_from": rec["basis"].get("copied_from"),
             "files": _file_digest_rows(rec["files"])}
    try:
        if stage.exists():
            shutil.rmtree(stage)
        os.makedirs(stage, exist_ok=False)
        for f in rec["files"]:
            rel = str(f["path"])
            if not _safe_rel(rel):
                raise WizardError("NF-DPW-015", "安装路径不安全：%r" % rel, fix="拒绝越界/绝对路径", exit_code=3)
            _write_staged_file(stage / Path(*rel.split("/")), str(f["content"]))
        for f in rec["files"]:
            sp = stage / Path(*str(f["path"]).split("/"))
            if not sp.is_file() or hashlib.sha256(sp.read_bytes()).hexdigest() != f["digest"]:
                raise OSError("staging 文件 digest 不符：%s" % f["path"])
        installed_root(rt).mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError("安装目标已存在：%s" % target)
        os.rename(str(stage), str(target))
        moved = True
        new_doc = copy.deepcopy(catalog)
        new_doc["schema"] = CATALOG_SCHEMA
        new_doc["entries"] = [e for e in (new_doc.get("entries") or []) if not (isinstance(e, dict) and e.get("pack_id") == pack)]
        new_doc["entries"].append(entry)
        new_doc["entries"].sort(key=lambda e: str(e.get("pack_id") or "") if isinstance(e, dict) else "")
        _write_catalog(rt, new_doc)
        catalog_written = True
        local_repo: Optional[str]
        try:
            local_repo = str(ensure_local_repo(rt, rp))
        except Exception:  # noqa: BLE001 - 视图是派生缓存；失败不阻断安装
            local_repo = None
        rec2 = copy.deepcopy(rec)
        rec2["install"] = {"status": "installed", "path": str(target), "installed_at": _now(at),
                           "tree_digest": entry["tree_digest"], "local_repo": local_repo}
        rec2["state"] = derive_state(rec2)
        _save_draft(rt, rec2)
        return rec2
    except Exception as exc:  # noqa: BLE001 - 回滚后转成带码错误
        # rollback：catalog 恢复原字节；安装目录/暂存清理；原包与其余 catalog 不变
        try:
            if catalog_written or (catalog_file.exists() and catalog_before != catalog_file.read_bytes()):
                if catalog_before is None:
                    if catalog_file.exists():
                        catalog_file.unlink()
                else:
                    _atomic_write_text(catalog_file, catalog_before.decode("utf-8"))
        except Exception:  # noqa: BLE001
            pass
        try:
            if moved and target.exists():
                shutil.rmtree(target, ignore_errors=True)
        finally:
            if stage.exists():
                shutil.rmtree(stage, ignore_errors=True)
        if isinstance(exc, WizardError):
            raise
        raise WizardError("NF-DPW-016", "安装失败（已回滚，无半成品）：%s: %s" % (type(exc).__name__, exc),
                          fix="检查数据根写权限/磁盘后重试；catalog 与既有包保持原状", path=str(target),
                          exit_code=1, details={"rolled_back": True}) from exc


# ------------------------------------------------------------------ Python-op surface (MCP/registry)
PY_OPS: Dict[str, str] = {
    "domain-pack-templates": "none",
    "domain-pack-list": "none",
    "domain-pack-show": "none",
    "domain-pack-check": "none",
    "domain-pack-new": "fs_write",
    "domain-pack-copy": "fs_write",
    "domain-pack-edit": "fs_write",
    "domain-pack-validate": "fs_write",
    "domain-pack-install": "fs_write",
}


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    """registry 发布的 Python op（domain-pack-*）：MCP / nf_op / CLI 共用同一入口。"""
    if name not in PY_OPS:
        raise WizardError("NF-DPW-017", "未知域包向导 op：%r" % (name,),
                          fix="只在 %s 内选" % ", ".join(sorted(PY_OPS)), exit_code=2)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise WizardError("NF-DPW-017", "op 请求体必须是 JSON object", fix="传 {root?, repo?, ...}", exit_code=2)
    root = req.get("root") or None
    repo = req.get("repo") or None
    did = str(req.get("draft_id") or req.get("id") or "")
    if name == "domain-pack-templates":
        return list_templates()
    if name == "domain-pack-list":
        return list_drafts(root)
    if name == "domain-pack-show":
        return show_draft(root, did)
    if name == "domain-pack-check":
        params = req.get("params") if isinstance(req.get("params"), dict) else {k: req.get(k) for k in PARAM_KEYS if k in req}
        return check_namespace(params or {}, repo, root)
    if name == "domain-pack-new":
        return new_draft(root, repo, req.get("params"), at=req.get("at"))
    if name == "domain-pack-copy":
        return copy_pack(root, repo, str(req.get("source_pack") or req.get("source") or ""),
                         pack_id=req.get("pack_id"), title=req.get("title"), category=req.get("category"),
                         version=req.get("version"), license=req.get("license"),
                         language=req.get("language"), description=req.get("description"), at=req.get("at"))
    if name == "domain-pack-edit":
        return edit_draft(root, repo, did, params=req.get("params"), file_path=req.get("file_path"),
                          content=req.get("content"), at=req.get("at"))
    if name == "domain-pack-validate":
        return validate_draft(root, repo, did, at=req.get("at"))
    if name == "domain-pack-install":
        return install_draft(root, repo, did, confirm=req.get("confirm") is True, at=req.get("at"))
    raise WizardError("NF-DPW-017", "未知域包向导 op：%r" % (name,), exit_code=2)


__all__ = [
    "WizardError", "PY_OPS", "run_op", "DRAFT_SCHEMA", "TEMPLATE_SCHEMA", "SAMPLE_SCHEMA",
    "LIST_SCHEMA", "CATALOG_SCHEMA", "TEMPLATE_ID", "TEMPLATE_VERSION", "PARAM_KEYS",
    "default_repo_root", "default_data_root", "canonical_digest", "store_root", "drafts_dir",
    "installed_root", "staging_root", "catalog_path", "local_repo_dir",
    "builtin_template", "template_manifest", "template_ref", "list_templates",
    "normalize_params", "scan_namespace", "available_pipeline_ids", "allocate_new", "check_namespace",
    "new_draft", "show_draft", "list_drafts", "edit_draft", "copy_pack", "validate_draft",
    "install_draft", "ensure_local_repo", "derive_state", "draft_digest_of", "params_digest_of",
]
