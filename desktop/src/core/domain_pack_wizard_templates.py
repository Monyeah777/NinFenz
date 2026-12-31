"""domain_pack_wizard 内置模板文本与模板摘要/manifest。"""
from __future__ import annotations

import copy
from typing import Any, Dict, Optional

from core.domain_pack_wizard_base import (
    _TEMPLATE_FILES as _TEMPLATE_FILES,
)
from core.domain_pack_wizard_base import (
    _TEMPLATE_PLACEHOLDERS as _TEMPLATE_PLACEHOLDERS,
)
from core.domain_pack_wizard_base import (
    RENDERER as RENDERER,
)
from core.domain_pack_wizard_base import (
    TEMPLATE_DATE as TEMPLATE_DATE,
)
from core.domain_pack_wizard_base import (
    TEMPLATE_ID as TEMPLATE_ID,
)
from core.domain_pack_wizard_base import (
    TEMPLATE_SCHEMA as TEMPLATE_SCHEMA,
)
from core.domain_pack_wizard_base import (
    TEMPLATE_VERSION as TEMPLATE_VERSION,
)
from core.domain_pack_wizard_base import (
    canonical_digest as canonical_digest,
)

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
- 安装位置是本地库（数据根 domain_packs/installed/@@PACK_ID@@），不改 community/* 的既有包；本地仓库视图 domain_packs/local_repo 供 nf combine workbench catalog --repo <local_repo> 选中本包。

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
