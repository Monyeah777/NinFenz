"""domain_pack_wizard 基础层：常量/错误/路径与模板元数据占位。"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional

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


def _fail(message: str, code: str, fix: str = "", path: str = "", exit_code: int = 1,
          details: Any = None) -> WizardError:
    """构造带码向导错误：message 在前（R4 修复指引随首参消息呈现），code 保留为机读码。"""
    return WizardError(code, message, fix=fix, path=path, exit_code=exit_code, details=details)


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
        raise _fail("草案 id 不合法：%r（需 dpd_<16 位小写 hex>）" % (draft_id,), 'NF-DPW-002（修复指引：按报错说明修正输入或环境后重试）',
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
