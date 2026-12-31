"""一次性计划令牌 + 绑定确认语 + TTL + 单次消费（机制借鉴 DSH-Store）。

写盘/发布前的高危动作，应是「一次性计划 + 精确确认语 + 有限期 + 取用即焚」：
令牌绑定**计划内容摘要**，确认语不符/过期/已消费一律拒绝；消费即置 consumed。
纯逻辑、可注入时钟（确定性，无墙钟依赖）。

接线（2026-12-15）：写盘路径必须消费本模块签发的令牌（不再是纪律）——
`core.delivery.write_pack` 无令牌拒绝（PLAN-TOKEN-REQUIRED），
`nf assemble --build` 的成品写盘同样要求 `--plan-token <文件> --confirm-phrase <确认语>`。
`subject_digest` 统一取 `digest_text(...)`（sha256 十六进制）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Tuple

TOKEN_SCHEMA = "nf-plan-token/1"


def digest_text(text: str) -> str:
    """被作用对象的摘要（sha256 小写十六进制）——subject_digest 的统一口径。"""
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def issue(plan: str, subject_digest: str, confirm_phrase: str, ttl_seconds: int,
          now: int) -> Dict[str, Any]:
    """签发一次性令牌。"""
    if not plan.strip() or not confirm_phrase.strip():
        raise ValueError("计划与确认语不得为空（修复指引：给出计划正文与精确确认语）")
    return {"schema": TOKEN_SCHEMA, "plan": plan, "subject_digest": subject_digest,
            "confirm": confirm_phrase,
            "expires_at": int(now) + int(ttl_seconds), "consumed": False}


def consume(token: Dict[str, Any], confirm_phrase: str, subject_digest: str,
            now: int) -> Tuple[bool, str]:
    """消费令牌 → (ok, reason)。任一条件不符即拒，且**不改动**令牌。"""
    if token.get("consumed"):
        return False, "令牌已被消费（修复指引：重新签发新令牌）"
    if int(now) > int(token.get("expires_at") or 0):
        return False, "令牌已过期（修复指引：重新签发新令牌并尽快执行）"
    if confirm_phrase != token.get("confirm"):
        return False, "确认语不匹配（修复指引：逐字使用签发时的确认语）"
    if subject_digest != token.get("subject_digest"):
        return False, "被作用对象已变（修复指引：对当前内容重新签发令牌）"
    token["consumed"] = True
    return True, "已消费"


def load(path: Any) -> Dict[str, Any]:
    """读令牌文件（nf-plan-token/1 JSON 对象）；不可读/非法 → ValueError。"""
    p = Path(path)
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError("令牌文件不可读：%s（修复指引：--plan-token 给签发的 "
                         "nf-plan-token/1 JSON 文件）" % exc) from exc
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise ValueError(("令牌文件不是合法 JSON：%s" % exc) + _RAISE_GUIDE) from exc
    if not isinstance(doc, dict):
        raise ValueError("令牌文件顶层必须是对象（" + "修复指引：用 issue() 的产出）")
    return doc


def save(path: Any, token: Dict[str, Any]) -> None:
    """把令牌（含 consumed 状态）原子写回文件，使单次消费跨进程生效。"""
    from core import atomic_write
    text = json.dumps(token, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    atomic_write.write_text(Path(path), text)

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
