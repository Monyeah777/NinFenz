"""V7-28 实时结构提示（live lint）：nf-live-lint/1。

纯 Python：对 live-lint-docs/<id>.json（nf-live-doc/1）按 live-lint-rules/ruleset.json
（nf-live-ruleset/1）即时检查结构/必填/块类型/alt/xref/规范词；只读、不保存结果。
每条 issue 带 rule_id/severity/path/pointer/range?/message/why/fix?/doc_ref；
error 才阻断保存（can_save=false），warn/info 只提醒。verify 校验摘要、stale、tamper。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .canonical import digest, sha256_hex
from .errors import AppError

LINT_SCHEMA = "nf-live-lint/1"
EXPLAIN_SCHEMA = "nf-live-lint-explain/1"
RULES_SCHEMA = "nf-live-lint-rules/1"
VERIFY_SCHEMA = "nf-live-lint-verify/1"
RESOLVE_SCHEMA = "nf-live-lint-resolve/1"
DOC_SCHEMA = "nf-live-doc/1"
RULESET_SCHEMA = "nf-live-ruleset/1"

DOCS_DIR = "live-lint-docs"
RULES_DIR = "live-lint-rules"
RULESET_FILE = "ruleset.json"

DOC_KEYS = {"schema", "id", "title", "blocks", "revision"}
BLOCK_KEYS = {"id", "type", "text", "attrs"}
ATTR_KEYS = {"alt", "target"}
RULE_KEYS = {"id", "title", "description", "why", "severity", "category", "examples"}
REPORT_KEYS = {"schema", "id", "doc", "ruleset", "issues", "counts", "can_save", "save_blocked_by", "summary", "digest"}
ISSUE_KEYS = {"id", "rule_id", "severity", "path", "pointer", "range", "message", "why", "fix", "doc_ref"}
ISSUE_REQUIRED = {"id", "rule_id", "severity", "path", "pointer", "message", "why", "doc_ref"}
RANGE_KEYS = {"line", "column", "end_line", "end_column"}
FIX_KEYS = {"suggestion", "description"}
RULE_IDS = ["broken-xref", "doc-json", "doc-schema", "image-alt", "invalid-block-type", "preferred-term", "required-field", "title-empty", "unknown-field", "blocks-empty"]
SEVERITIES = ("error", "warn", "info")
CATEGORIES = ("schema", "style", "ref")


def _is_doc_id(v: Any) -> bool:
    if not isinstance(v, str) or not (1 <= len(v) <= 64):
        return False
    if not ("a" <= v[0] <= "z"):
        return False
    return all(("a" <= ch <= "z") or ("0" <= ch <= "9") or ch in "_-" for ch in v)


def _is_hex64(v: Any) -> bool:
    return isinstance(v, str) and len(v) == 64 and all(ch in "0123456789abcdef" for ch in v)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _tamper(msg: str):
    raise AppError("NF-LL-004", message="lint 结果被篡改或结构非法：" + msg)


def _bad_input(msg: str, fix: str | None = None):
    raise AppError("NF-LL-001", message=msg, fix=fix)


def read_input_json(source: Any, *, what: str = "--result") -> Any:
    """读取内联 JSON / 文件路径 / @文件 / - stdin。"""
    if isinstance(source, (dict, list)):
        return source
    text = str(source).strip()
    if text == "-":
        text = sys.stdin.read()
    elif text.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError("NF-LL-002", message=what + " 指定的文件不存在：" + text[1:])
        text = p.read_text(encoding="utf-8")
    elif not text.startswith("{") and not text.startswith("["):
        try:
            p = Path(text)
            if p.is_file():
                text = p.read_text(encoding="utf-8")
        except OSError:
            pass
    try:
        return json.loads(text)
    except Exception as exc:
        _bad_input(what + " 不是合法 JSON：" + str(exc))


# ---------------------------------------------------------------- ruleset
def validate_ruleset(obj: Any) -> None:
    def bad(msg: str):
        raise ValueError(msg)
    if not isinstance(obj, dict):
        bad("规则集根必须是对象")
    if set(obj) != {"schema", "id", "version", "rules", "terms", "block_types"}:
        bad("规则集字段集合必须为 {schema,id,version,rules,terms,block_types}")
    if obj.get("schema") != RULESET_SCHEMA:
        bad("ruleset.schema 必须为 " + RULESET_SCHEMA)
    if not _is_doc_id(obj.get("id")):
        bad("ruleset.id 非法")
    if not _is_int(obj.get("version")) or obj["version"] < 1:
        bad("ruleset.version 必须是正整数")
    rules = obj.get("rules")
    if not isinstance(rules, list) or not rules:
        bad("ruleset.rules 必须是非空数组")
    seen = set()
    for i, rule in enumerate(rules):
        where = "rules[" + str(i) + "]"
        if not isinstance(rule, dict) or set(rule) != RULE_KEYS:
            bad(where + " 字段集合不符")
        if not _is_doc_id(rule.get("id")):
            bad(where + ".id 非法")
        if rule["id"] in seen:
            bad(where + ".id 重复：" + rule["id"])
        seen.add(rule["id"])
        for k in ("title", "description", "why"):
            if not isinstance(rule.get(k), str) or not rule[k].strip():
                bad(where + "." + k + " 必须是非空字符串")
        if rule.get("severity") not in SEVERITIES:
            bad(where + ".severity 非法")
        if rule.get("category") not in CATEGORIES:
            bad(where + ".category 非法")
        exs = rule.get("examples")
        if not isinstance(exs, list) or not exs:
            bad(where + ".examples 必须非空")
        for ex in exs:
            if not isinstance(ex, dict) or set(ex) != {"bad", "good"} or not isinstance(ex.get("bad"), str) or not isinstance(ex.get("good"), str):
                bad(where + ".examples 元素必须为 {bad,good}")
    if seen != set(RULE_IDS):
        bad("规则集必须恰好覆盖规则 id：" + ",".join(RULE_IDS))
    terms = obj.get("terms")
    if not isinstance(terms, list):
        bad("terms 必须是数组")
    tseen = set()
    for t in terms:
        if not isinstance(t, dict) or set(t) != {"term", "preferred", "why"}:
            bad("terms 元素必须为 {term,preferred,why}")
        for k in ("term", "preferred", "why"):
            if not isinstance(t.get(k), str) or not t[k].strip():
                bad("terms." + k + " 必须是非空字符串")
        if t["term"] == t["preferred"]:
            bad("terms.term 与 preferred 不得相同")
        if t["term"] in tseen:
            bad("terms.term 重复：" + t["term"])
        tseen.add(t["term"])
    bt = obj.get("block_types")
    if not isinstance(bt, list) or not bt or any(not isinstance(x, str) or not x for x in bt) or len(set(bt)) != len(bt):
        bad("block_types 必须是非空、无重复字符串数组")
    if not {"paragraph", "heading", "image", "xref"}.issubset(set(bt)):
        bad("block_types 必须包含 paragraph/heading/image/xref")


def load_ruleset(root: Path) -> tuple[dict, str, bytes]:
    p = Path(root) / RULES_DIR / RULESET_FILE
    if not p.is_file():
        raise AppError("NF-LL-002", message="未找到规则集：" + RULES_DIR + "/" + RULESET_FILE)
    raw = p.read_bytes()
    try:
        obj = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        _bad_input("规则集不是合法 UTF-8 JSON：" + str(exc))
    try:
        validate_ruleset(obj)
    except ValueError as exc:
        _bad_input("规则集结构非法：" + str(exc))
    return obj, sha256_hex(raw), raw


def _rule_view(rule: dict) -> dict:
    return {"id": rule["id"], "title": rule["title"], "description": rule["description"],
            "why": rule["why"], "severity": rule["severity"], "blocking": rule["severity"] == "error",
            "category": rule["category"], "examples": [{"bad": e["bad"], "good": e["good"]} for e in rule["examples"]]}


def rules(root: Path) -> dict:
    root = Path(root)
    ruleset, rd, _raw = load_ruleset(root)
    out = {"schema": RULES_SCHEMA,
           "ruleset": {"id": ruleset["id"], "version": ruleset["version"], "digest": rd},
           "rules": [_rule_view(r) for r in ruleset["rules"]],
           "terms": [{"term": t["term"], "preferred": t["preferred"], "why": t["why"]} for t in ruleset["terms"]],
           "count": len(ruleset["rules"])}
    out["rules_digest"] = digest(out)
    return out


# ---------------------------------------------------------------- docs / positions
def _strip_doc_ref(t: str) -> str:
    prefix = "nf://live-lint-doc/"
    if t.startswith(prefix):
        t = t[len(prefix):]
        if "#" in t:
            t = t.split("#", 1)[0]
    return t


def find_doc(root: Path, target: Any) -> tuple[str, bytes, str, bool]:
    """返回 (doc_id, raw bytes, 展示 path, 是否 root 内 live-lint-docs 文档)。"""
    root = Path(root)
    if target is None or not str(target).strip():
        _bad_input("缺少文档 id/路径")
    t = _strip_doc_ref(str(target).strip())
    name = None
    if t.startswith(DOCS_DIR + "/"):
        tail = t[len(DOCS_DIR) + 1:]
        if not tail.endswith(".json") or "/" in tail:
            _bad_input("文档路径必须形如 " + DOCS_DIR + "/<id>.json")
        name = tail[:-5]
    elif "/" not in t and "\\" not in t:
        name = t[:-5] if t.endswith(".json") else t
    if name is not None:
        if not _is_doc_id(name):
            _bad_input("文档 id 非法：" + str(target))
        p = root / DOCS_DIR / (name + ".json")
        if not p.is_file():
            raise AppError("NF-LL-002", message="文档不存在：" + str(target))
        return name, p.read_bytes(), DOCS_DIR + "/" + name + ".json", True
    p = Path(t)
    if p.is_file():
        raw = p.read_bytes()
        docid = None
        try:
            obj = json.loads(raw.decode("utf-8"))
            if isinstance(obj, dict) and _is_doc_id(obj.get("id")):
                docid = obj["id"]
        except Exception:
            pass
        if docid is None:
            docid = p.stem if _is_doc_id(p.stem) else "doc"
        return docid, raw, t.replace("\\", "/"), False
    raise AppError("NF-LL-002", message="文档不存在：" + str(target))


def _dataset_doc_ids(root: Path) -> set[str]:
    ids: set[str] = set()
    d = Path(root) / DOCS_DIR
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if _is_doc_id(p.stem):
                ids.add(p.stem)
    return ids


def _esc_ptr(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _string_tokens(raw: str) -> list[dict]:
    tokens: list[dict] = []
    i = 0
    n = len(raw)
    while i < n:
        if raw[i] == chr(34):
            start = i
            i += 1
            while i < n:
                ch = raw[i]
                if ch == chr(92):
                    i += 2
                elif ch == chr(34):
                    break
                else:
                    i += 1
            end = i
            if end >= n:
                break
            try:
                decoded = json.loads(raw[start:end + 1])
            except Exception:
                decoded = None
            j = end + 1
            while j < n and raw[j] in " \t\r\n":
                j += 1
            tokens.append({"rs": start + 1, "re": end, "decoded": decoded, "is_key": j < n and raw[j] == ":"})
            i = end + 1
        else:
            i += 1
    return tokens


_SIMPLE_ESC = {chr(34): chr(34), chr(92): chr(92), "/": "/", "b": chr(8), "f": chr(12), "n": chr(10), "r": chr(13), "t": chr(9)}


def _decode_offsets(raw: str, rs: int, re_: int) -> tuple[str, list[int]]:
    out: list[str] = []
    offs: list[int] = []
    i = rs
    while i < re_:
        ch = raw[i]
        if ch != chr(92):
            out.append(ch)
            offs.append(i)
            i += 1
            continue
        if i + 1 >= re_:
            break
        esc = raw[i + 1]
        if esc in _SIMPLE_ESC:
            out.append(_SIMPLE_ESC[esc])
            offs.append(i)
            i += 2
        elif esc == "u" and i + 6 <= re_:
            try:
                cp = int(raw[i + 2:i + 6], 16)
            except ValueError:
                break
            start_i = i
            i += 6
            if 0xD800 <= cp <= 0xDBFF and i + 6 <= re_ and raw[i:i + 2] == chr(92) + "u":
                try:
                    lo = int(raw[i + 2:i + 6], 16)
                except ValueError:
                    lo = 0
                if 0xDC00 <= lo <= 0xDFFF:
                    cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00)
                    i += 6
            out.append(chr(cp))
            offs.append(start_i)
        else:
            out.append(esc)
            offs.append(i)
            i += 2
    return "".join(out), offs


def _line_starts(raw: str) -> list[int]:
    starts = [0]
    for i, ch in enumerate(raw):
        if ch == chr(10):
            starts.append(i + 1)
    return starts


def _line_col(starts: list[int], idx: int) -> tuple[int, int]:
    import bisect
    line = bisect.bisect_right(starts, idx)
    if line < 1:
        line = 1
    return line, idx - starts[line - 1] + 1


def _text_tokens(raw: str, doc: Any) -> dict[int, dict]:
    """把 blocks[i].text 的 JSON 字符串值 token（含 raw 位置）映射出来；尽力而为。"""
    tokens = _string_tokens(raw)
    result: dict[int, dict] = {}
    blocks = doc.get("blocks") if isinstance(doc, dict) else None
    if not isinstance(blocks, list):
        return result
    cursor = 0
    for bi, blk in enumerate(blocks):
        if not isinstance(blk, dict):
            continue
        text = blk.get("text")
        if not isinstance(text, str):
            continue
        found = None
        bid = blk.get("id")
        if isinstance(bid, str):
            for k in range(cursor, len(tokens) - 1):
                if tokens[k]["is_key"] and tokens[k]["decoded"] == "id" and not tokens[k + 1]["is_key"] and tokens[k + 1]["decoded"] == bid:
                    for m in range(k + 2, len(tokens) - 1):
                        if tokens[m]["is_key"] and tokens[m]["decoded"] == "id":
                            break
                        if tokens[m]["is_key"] and tokens[m]["decoded"] == "text" and not tokens[m + 1]["is_key"] and tokens[m + 1]["decoded"] == text:
                            found = m + 1
                            break
                    if found is not None:
                        break
        if found is None:
            for k in range(cursor, len(tokens)):
                if not tokens[k]["is_key"] and tokens[k]["decoded"] == text:
                    found = k
                    break
        if found is not None:
            result[bi] = tokens[found]
            cursor = found + 1
    return result


# ---------------------------------------------------------------- lint
def _compute_report(root: Path, doc_id: str, raw: bytes, rel_path: str, stored: bool,
                    ruleset: dict, ruleset_digest: str) -> dict:
    rmap = {r["id"]: r for r in ruleset["rules"]}
    terms = ruleset["terms"]
    block_types = set(ruleset["block_types"])
    issues: list[dict] = []

    def add(rule_id: str, pointer: str, message: str, why: str, fix: dict | None = None,
            rng: dict | None = None, ordinal: str | None = None) -> None:
        ident = {"rule_id": rule_id, "pointer": pointer, "message": message, "range": rng, "fix": fix}
        if ordinal is not None:
            ident["ordinal"] = ordinal
        iss: dict[str, Any] = {"id": "iss_" + digest(ident)[:16], "rule_id": rule_id,
                               "severity": rmap[rule_id]["severity"], "path": rel_path, "pointer": pointer,
                               "message": message, "why": why,
                               "doc_ref": "nf://live-lint-doc/" + doc_id + "#" + pointer}
        if rng is not None:
            iss["range"] = rng
        if fix is not None:
            iss["fix"] = fix
        issues.append(iss)

    try:
        text: str | None = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        text = None
        parse_err: str | None = "不是合法 UTF-8：" + str(exc)
    else:
        parse_err = None
    obj: Any = None
    if text is not None:
        try:
            obj = json.loads(text)
        except Exception as exc:
            parse_err = str(exc)
    if parse_err is not None:
        add("doc-json", "/", "文档不是合法的 UTF-8 JSON：" + parse_err,
            "live lint 只能解析合法 JSON 对象；语法错误会让所有结构与位置检查失效",
            {"description": "修正 JSON 语法（引号/逗号/括号）后重新 check"})
        obj = None
        text = None
    elif not isinstance(obj, dict):
        add("doc-schema", "/", "文档根必须是 JSON 对象", "nf-live-doc/1 的根是 {schema,id,title,blocks} 对象",
            {"description": "把文档根改为 nf-live-doc/1 对象"})
        obj = None

    doc_meta: dict[str, Any] = {"id": doc_id, "path": rel_path, "digest": sha256_hex(raw)}
    if isinstance(obj, dict) and _is_int(obj.get("revision")) and obj["revision"] >= 0:
        doc_meta["revision"] = obj["revision"]

    seen_blocks: dict[str, int] = {}
    if isinstance(obj, dict):
        for k in obj:
            if k not in DOC_KEYS:
                add("unknown-field", "/" + _esc_ptr(k), "未知字段「" + str(k) + "」",
                    "nf-live-doc/1 顶层只允许 schema/id/title/blocks/revision；未知字段不会被任何消费者读取",
                    {"description": "删除未知字段或改为 schema 允许的字段"})
        if "schema" not in obj:
            add("required-field", "/schema", "缺少必填字段 schema", "文档必须声明 schema=nf-live-doc/1 以便识别类型",
                {"description": "在文档根加入 schema: " + DOC_SCHEMA})
        elif obj.get("schema") != DOC_SCHEMA:
            add("doc-schema", "/schema", "schema 必须为 " + DOC_SCHEMA + "（实际 " + str(obj.get("schema")) + "）",
                "schema 字段决定文档协议版本；不匹配会被消费者拒绝",
                {"description": "把 schema 改为 " + DOC_SCHEMA})
        if "id" not in obj:
            add("required-field", "/id", "缺少必填字段 id", "文档 id 是 xref 目标与 doc_ref 的稳定标识",
                {"description": "在文档根加入符合 [a-z][a-z0-9_-]{0,63} 的 id"})
        elif not _is_doc_id(obj.get("id")):
            add("doc-schema", "/id", "文档 id 非法：" + str(obj.get("id")),
                "id 必须匹配 [a-z][a-z0-9_-]{0,63}（小写字母开头，仅小写字母/数字/下划线/连字符）",
                {"description": "把 id 改为合法标识，例如 install-guide"})
        elif stored and obj.get("id") != doc_id:
            add("doc-schema", "/id", "文档 id「" + str(obj.get("id")) + "」与文件名「" + doc_id + "」不一致",
                "live-lint-docs/<id>.json 的文件名即文档 id；不一致会让 xref 与 doc_ref 指向错误目标",
                {"description": "改 id 或改文件名，使二者一致"})
        if "title" not in obj:
            add("required-field", "/title", "缺少必填字段 title", "每篇文档必须有非空标题供索引与阅读者识别",
                {"description": "在文档根加入非空字符串 title"})
        elif not isinstance(obj.get("title"), str) or not obj["title"].strip():
            add("title-empty", "/title", "title 不能为空或全为空白", "空标题会让文档在目录和搜索结果中不可识别",
                {"description": "把 title 改为描述文档主题的非空文本"})
        if "revision" in obj and (not _is_int(obj.get("revision")) or obj["revision"] < 0):
            add("doc-schema", "/revision", "revision 必须是非负整数", "revision 用于标识文档版本，只接受非负整数",
                {"description": "删除 revision 或改为 >=0 的整数"})

        blocks = obj.get("blocks")
        blocks_list: list = []
        if "blocks" not in obj:
            add("required-field", "/blocks", "缺少必填字段 blocks", "文档必须有 blocks 数组承载正文内容",
                {"description": "在文档根加入 blocks 数组"})
        elif not isinstance(blocks, list):
            add("doc-schema", "/blocks", "blocks 必须是数组", "blocks 是正文块的有序列表；非数组无法逐块检查",
                {"description": "把 blocks 改为数组"})
        elif len(blocks) == 0:
            add("blocks-empty", "/blocks", "blocks 为空数组", "没有任何块的文档没有可阅读/可引用内容",
                {"description": "至少加入一个 block（如 paragraph）"})
        else:
            blocks_list = blocks
        xref_checks: list[tuple[int, str]] = []
        for i, blk in enumerate(blocks_list):
            bp = "/blocks/" + str(i)
            if not isinstance(blk, dict):
                add("doc-schema", bp, "block 必须是对象", "每个 block 必须是含 id/type 的 JSON 对象",
                    {"description": "把该 block 改为对象 {id,type,text?,attrs?}"})
                continue
            for k in blk:
                if k not in BLOCK_KEYS:
                    add("unknown-field", bp + "/" + _esc_ptr(k), "block 存在未知字段「" + str(k) + "」",
                        "block 只允许 id/type/text/attrs；未知字段不会被读取",
                        {"description": "删除未知字段或移到 attrs 中"})
            bid = blk.get("id")
            if "id" not in blk:
                add("required-field", bp + "/id", "block 缺少必填字段 id", "每个 block 需要稳定 id 供 xref 与定位使用",
                    {"description": "为该 block 加入符合 [a-z][a-z0-9_-]{0,63} 的 id"})
            elif not _is_doc_id(bid):
                add("doc-schema", bp + "/id", "block id 非法：" + str(bid),
                    "block id 必须匹配 [a-z][a-z0-9_-]{0,63}",
                    {"description": "把 block id 改为小写字母开头的合法标识"})
            elif bid in seen_blocks:
                add("doc-schema", bp + "/id", "block id「" + bid + "」重复（首次在 /blocks/" + str(seen_blocks[bid]) + "）",
                    "同一文档内 block id 必须唯一，否则 xref 与定位会有歧义",
                    {"description": "为重复的 block 改用唯一 id"})
            else:
                seen_blocks[bid] = i
            btype = blk.get("type")
            if "type" not in blk:
                add("required-field", bp + "/type", "block 缺少必填字段 type", "block 必须有类型以便消费者解释结构",
                    {"description": "为 block 加入 type（" + "/".join(ruleset["block_types"]) + "）"})
            elif not isinstance(btype, str) or btype not in block_types:
                add("invalid-block-type", bp + "/type", "不允许的 block 类型「" + str(btype) + "」",
                    "可用的 block 类型：" + "、".join(ruleset["block_types"]) + "；未知类型不会被渲染",
                    {"description": "把 type 改为可用类型之一：" + "/".join(ruleset["block_types"])})
            text_val = blk.get("text")
            if btype in ("paragraph", "heading", "xref"):
                if "text" not in blk:
                    add("required-field", bp + "/text", "block 缺少必填字段 text",
                        str(btype) + " 块必须有正文 text，否则渲染为空",
                        {"description": "为该 block 加入非空字符串 text"})
                elif not isinstance(text_val, str):
                    add("doc-schema", bp + "/text", "block.text 必须是字符串", "text 承载正文；非字符串无法做规范词与范围定位",
                        {"description": "把 text 改为字符串"})
            elif "text" in blk and not isinstance(text_val, str):
                add("doc-schema", bp + "/text", "block.text 必须是字符串", "text 承载正文；非字符串无法做规范词与范围定位",
                    {"description": "把 text 改为字符串"})
            attrs = blk.get("attrs")
            if "attrs" in blk and not isinstance(attrs, dict):
                add("doc-schema", bp + "/attrs", "block.attrs 必须是对象", "attrs 承载 alt/target 等块级属性",
                    {"description": "把 attrs 改为对象"})
            if isinstance(attrs, dict):
                for k in attrs:
                    if k not in ATTR_KEYS:
                        add("unknown-field", bp + "/attrs/" + _esc_ptr(k), "attrs 存在未知字段「" + str(k) + "」",
                            "attrs 只允许 alt（image）与 target（xref）",
                            {"description": "删除未知 attrs 字段"})
                    elif k == "alt" and btype != "image":
                        add("unknown-field", bp + "/attrs/alt", "attrs.alt 只能用于 image 块",
                            "alt 是图片替代文本，只对 image 块有意义；其他块上的 alt 不会被读取",
                            {"description": "删除非 image 块上的 attrs.alt"})
                    elif k == "target" and btype != "xref":
                        add("unknown-field", bp + "/attrs/target", "attrs.target 只能用于 xref 块",
                            "target 是引用目标，只对 xref 块有意义；其他块上的 target 不会被解析",
                            {"description": "删除非 xref 块上的 attrs.target"})
            if btype == "image":
                alt = attrs.get("alt") if isinstance(attrs, dict) else None
                if not isinstance(alt, str) or not alt.strip():
                    add("image-alt", bp + "/attrs/alt", "图片块缺少 alt 文本",
                        "屏幕阅读器依赖 alt 描述图片内容；image 块必须带非空 attrs.alt",
                        {"description": "为 image 块的 attrs.alt 写入非空的图片替代文本"})
            if btype == "xref":
                if not isinstance(attrs, dict) or "target" not in attrs:
                    add("required-field", bp + "/attrs/target", "xref 块缺少 attrs.target",
                        "xref 必须声明要引用的块 id 或文档 id",
                        {"description": "为 xref 块的 attrs.target 写入已存在的块 id 或文档 id"})
                else:
                    tgt = attrs.get("target")
                    if not isinstance(tgt, str) or not tgt.strip():
                        add("broken-xref", bp + "/attrs/target", "xref 目标为空或不是字符串",
                            "xref 的 attrs.target 必须是非空的块 id 或文档 id 字符串",
                            {"description": "把 attrs.target 改为已存在的块 id 或文档 id"})
                    else:
                        xref_checks.append((i, tgt))
        valid_targets = set(seen_blocks) | _dataset_doc_ids(root) | {doc_id}
        for i, tgt in xref_checks:
            if tgt not in valid_targets:
                add("broken-xref", "/blocks/" + str(i) + "/attrs/target",
                    "xref 目标「" + tgt + "」不存在",
                    "引用的目标在当前文档块 id 与 " + DOCS_DIR + "/ 文档 id 中均未找到",
                    {"description": "改为已存在的块 id 或文档 id，或先创建目标文档"})

        # 规范词：只扫 block 正文 text，逐处命中，给出精确 raw 行列范围与替换建议
        tok_map = _text_tokens(text, obj) if isinstance(text, str) else {}
        starts = _line_starts(text) if isinstance(text, str) else []
        for i, blk in enumerate(blocks_list):
            if not isinstance(blk, dict):
                continue
            txt = blk.get("text")
            if not isinstance(txt, str):
                continue
            tok = tok_map.get(i)
            dec = None
            offs: list[int] = []
            if tok is not None and isinstance(text, str):
                dec, offs = _decode_offsets(text, tok["rs"], tok["re"])
                if dec != txt:
                    dec = None
            for tr in terms:
                term = tr["term"]
                pref = tr["preferred"]
                why = tr["why"]
                pos = 0
                occ = 0
                while True:
                    o = txt.find(term, pos)
                    if o < 0:
                        break
                    rng = None
                    if dec is not None and o + len(term) <= len(offs):
                        rs_i = offs[o]
                        re_i = offs[o + len(term)] if o + len(term) < len(offs) else tok["re"]
                        l1, c1 = _line_col(starts, rs_i)
                        l2, c2 = _line_col(starts, re_i)
                        rng = {"line": l1, "column": c1, "end_line": l2, "end_column": c2}
                    add("preferred-term", "/blocks/" + str(i) + "/text",
                        "使用了不推荐术语「" + term + "」，建议改为「" + pref + "」", why,
                        {"suggestion": pref}, rng, ordinal=str(i) + ":" + term + ":" + str(occ))
                    occ += 1
                    pos = o + len(term)

    sev_rank = {"error": 0, "warn": 1, "info": 2}

    def sort_key(iss: dict):
        r = iss.get("range") or {}
        return (sev_rank[iss["severity"]], r.get("line", 10 ** 9), r.get("column", 0), iss["pointer"], iss["rule_id"], iss["message"], iss["id"])

    issues.sort(key=sort_key)
    counts = {"error": 0, "warn": 0, "info": 0}
    for iss in issues:
        counts[iss["severity"]] += 1
    blocked = sorted({iss["rule_id"] for iss in issues if iss["severity"] == "error"})
    can_save = counts["error"] == 0
    if not issues:
        summary = "未发现问题，可以保存"
    elif can_save:
        summary = "发现 " + str(counts["warn"]) + " 个提醒、" + str(counts["info"]) + " 个提示，无错误，可以保存（提醒不阻断保存）"
    else:
        summary = ("发现 " + str(counts["error"]) + " 个错误、" + str(counts["warn"]) + " 个提醒、" + str(counts["info"])
                   + " 个提示；保存被阻止：" + ", ".join(blocked))
    report: dict[str, Any] = {"schema": LINT_SCHEMA, "doc": doc_meta,
                              "ruleset": {"id": ruleset["id"], "version": ruleset["version"], "digest": ruleset_digest},
                              "issues": issues, "counts": counts, "can_save": can_save,
                              "save_blocked_by": blocked, "summary": summary}
    report["id"] = "lint_" + digest(report)[:16]
    report["digest"] = digest(report)
    return report


def check(root: Path, target: Any) -> dict:
    root = Path(root)
    ruleset, rd, _raw = load_ruleset(root)
    doc_id, raw, rel, stored = find_doc(root, target)
    return _compute_report(root, doc_id, raw, rel, stored, ruleset, rd)


# ---------------------------------------------------------------- verify
def _validate_report_structure(report: Any) -> None:
    if not isinstance(report, dict):
        _tamper("结果根不是对象")
    if set(report) != REPORT_KEYS:
        _tamper("结果字段集合不符")
    if report.get("schema") != LINT_SCHEMA:
        _tamper("schema 不是 " + LINT_SCHEMA)
    doc = report.get("doc")
    if not isinstance(doc, dict) or not {"id", "path", "digest"}.issubset(set(doc)) or not set(doc).issubset({"id", "path", "digest", "revision"}):
        _tamper("doc 元信息结构非法")
    if not _is_doc_id(doc.get("id")) or not isinstance(doc.get("path"), str) or not doc["path"] or not _is_hex64(doc.get("digest")):
        _tamper("doc 元信息字段非法")
    if "revision" in doc and (not _is_int(doc["revision"]) or doc["revision"] < 0):
        _tamper("doc.revision 非法")
    rs = report.get("ruleset")
    if not isinstance(rs, dict) or set(rs) != {"id", "version", "digest"} or not _is_doc_id(rs.get("id")) or not _is_int(rs.get("version")) or rs["version"] < 1 or not _is_hex64(rs.get("digest")):
        _tamper("ruleset 元信息非法")
    issues = report.get("issues")
    if not isinstance(issues, list):
        _tamper("issues 不是数组")
    tally = {"error": 0, "warn": 0, "info": 0}
    err_rules = set()
    for i, iss in enumerate(issues):
        if not isinstance(iss, dict) or not ISSUE_REQUIRED.issubset(set(iss)) or not set(iss).issubset(ISSUE_KEYS):
            _tamper("issues[" + str(i) + "] 字段集合非法")
        if not isinstance(iss.get("id"), str) or len(iss["id"]) != 20 or not iss["id"].startswith("iss_") or any(ch not in "0123456789abcdef" for ch in iss["id"][4:]):
            _tamper("issues[" + str(i) + "].id 非法")
        if not _is_doc_id(iss.get("rule_id")):
            _tamper("issues[" + str(i) + "].rule_id 非法")
        if iss.get("severity") not in SEVERITIES:
            _tamper("issues[" + str(i) + "].severity 非法")
        if iss.get("path") != doc["path"]:
            _tamper("issues[" + str(i) + "].path 与 doc.path 不一致")
        ptr = iss.get("pointer")
        if not isinstance(ptr, str) or not ptr.startswith("/"):
            _tamper("issues[" + str(i) + "].pointer 非法")
        for k in ("message", "why"):
            if not isinstance(iss.get(k), str) or not iss[k]:
                _tamper("issues[" + str(i) + "]." + k + " 非法")
        if iss.get("doc_ref") != "nf://live-lint-doc/" + doc["id"] + "#" + ptr:
            _tamper("issues[" + str(i) + "].doc_ref 与 doc/pointer 不一致")
        if "range" in iss:
            rng = iss["range"]
            if not isinstance(rng, dict) or set(rng) != RANGE_KEYS or any(not _is_int(rng[k]) or rng[k] < 1 for k in RANGE_KEYS):
                _tamper("issues[" + str(i) + "].range 非法")
            if rng["end_line"] < rng["line"] or (rng["end_line"] == rng["line"] and rng["end_column"] <= rng["column"]):
                _tamper("issues[" + str(i) + "].range 起止倒置")
        if "fix" in iss:
            fx = iss["fix"]
            if not isinstance(fx, dict) or not fx or not set(fx).issubset(FIX_KEYS) or any(not isinstance(v, str) or not v for v in fx.values()):
                _tamper("issues[" + str(i) + "].fix 非法")
        tally[iss["severity"]] += 1
        if iss["severity"] == "error":
            err_rules.add(iss["rule_id"])
    counts = report.get("counts")
    if not isinstance(counts, dict) or set(counts) != {"error", "warn", "info"} or any(not _is_int(counts[k]) or counts[k] < 0 for k in counts):
        _tamper("counts 非法")
    if counts != tally:
        _tamper("counts 与 issues 不一致")
    if not isinstance(report.get("can_save"), bool) or report["can_save"] != (counts["error"] == 0):
        _tamper("can_save 与 error 计数不一致")
    sbb = report.get("save_blocked_by")
    if not isinstance(sbb, list) or any(not isinstance(x, str) for x in sbb) or sbb != sorted(err_rules):
        _tamper("save_blocked_by 与 error issues 不一致")
    if not isinstance(report.get("summary"), str) or not report["summary"]:
        _tamper("summary 非法")
    if not _is_hex64(report.get("digest")):
        _tamper("digest 非法")
    body = {k: v for k, v in report.items() if k != "digest"}
    if digest(body) != report["digest"]:
        _tamper("digest 复算不符")
    base = {k: v for k, v in report.items() if k not in ("id", "digest")}
    want_id = "lint_" + digest(base)[:16]
    if report.get("id") != want_id:
        _tamper("id 派生不符")


def _summary_of(report: dict) -> dict:
    return {"doc_id": report["doc"]["id"], "path": report["doc"]["path"], "report_id": report["id"],
            "report_digest": report["digest"], "errors": report["counts"]["error"],
            "warnings": report["counts"]["warn"], "infos": report["counts"]["info"], "can_save": report["can_save"]}


def verify(root: Path, target: Any = None, result: Any = None) -> dict:
    root = Path(root)
    ruleset, rd, _raw = load_ruleset(root)
    rs_meta = {"id": ruleset["id"], "version": ruleset["version"], "digest": rd}
    if result is not None:
        _validate_report_structure(result)
        rep_doc = result["doc"]
        if target is not None:
            t_id, _raw2, _rel2, _st2 = find_doc(root, target)
            if t_id != rep_doc["id"]:
                _bad_input("--result 的 doc.id 与 TARGET 不是同一文档")
        doc_id, raw, rel, stored = find_doc(root, rep_doc["id"])
        if sha256_hex(raw) != rep_doc["digest"]:
            raise AppError("NF-LL-003", message="lint 结果已过期（stale）：文档自上次 check 后已被修改")
        if rd != result["ruleset"]["digest"] or rs_meta["id"] != result["ruleset"]["id"] or rs_meta["version"] != result["ruleset"]["version"]:
            raise AppError("NF-LL-003", message="lint 结果已过期（stale）：规则集自上次 check 后已变化")
        fresh = _compute_report(root, doc_id, raw, rel, stored, ruleset, rd)
        if fresh["digest"] != result["digest"]:
            raise AppError("NF-LL-004", message="lint 结果与当前文档/规则集重算不一致（tamper）：摘要、issues 或元信息被改动")
        scope: dict[str, Any] = {"kind": "result"}
        if target is not None:
            scope["target"] = doc_id
        out: dict[str, Any] = {"schema": VERIFY_SCHEMA, "verified": True, "scope": scope,
                               "counts": {"docs": 1, "errors": fresh["counts"]["error"], "warnings": fresh["counts"]["warn"], "infos": fresh["counts"]["info"]},
                               "ruleset": rs_meta,
                               "checks": ["report-closed", "report-digest", "id-derivation", "counts-consistent",
                                          "doc-digest-current", "ruleset-digest-current", "recomputed-digest"],
                               "reports": [_summary_of(fresh)],
                               "result": {"id": fresh["id"], "digest": fresh["digest"], "doc_id": doc_id, "can_save": fresh["can_save"]}}
    else:
        docs_spec: list[tuple[str, bytes, str, bool]] = []
        if target is not None:
            docs_spec.append(find_doc(root, target))
            scope = {"kind": "doc", "target": docs_spec[0][0]}
        else:
            scope = {"kind": "all"}
            d = root / DOCS_DIR
            if d.is_dir():
                for p in sorted(d.glob("*.json")):
                    if _is_doc_id(p.stem):
                        docs_spec.append((p.stem, p.read_bytes(), DOCS_DIR + "/" + p.stem + ".json", True))
        summaries = []
        tot = {"errors": 0, "warnings": 0, "infos": 0}
        for doc_id, raw, rel, stored in docs_spec:
            rep = _compute_report(root, doc_id, raw, rel, stored, ruleset, rd)
            summaries.append(_summary_of(rep))
            tot["errors"] += rep["counts"]["error"]
            tot["warnings"] += rep["counts"]["warn"]
            tot["infos"] += rep["counts"]["info"]
        out = {"schema": VERIFY_SCHEMA, "verified": True, "scope": scope,
               "counts": {"docs": len(docs_spec), "errors": tot["errors"], "warnings": tot["warnings"], "infos": tot["infos"]},
               "ruleset": rs_meta, "checks": ["ruleset-valid", "docs-scanned", "reports-recomputed"],
               "reports": summaries}
    out["verify_digest"] = digest(out)
    return out


# ---------------------------------------------------------------- explain
def explain(root: Path, target: Any, result: Any = None) -> dict:
    root = Path(root)
    ruleset, rd, _raw = load_ruleset(root)
    rmap = {r["id"]: r for r in ruleset["rules"]}
    rs_meta = {"id": ruleset["id"], "version": ruleset["version"], "digest": rd}
    if target is None or not str(target).strip():
        _bad_input("explain 需要规则 id 或 issue id")
    t = str(target).strip()
    if t.startswith("iss_"):
        rep = None
        issue = None
        if result is not None:
            _validate_report_structure(result)
            rep = result
            for cand in result["issues"]:
                if cand["id"] == t:
                    issue = cand
                    break
            if issue is None:
                raise AppError("NF-LL-002", message="lint 结果中没有该 issue id：" + t)
        else:
            d = root / DOCS_DIR
            if d.is_dir():
                for p in sorted(d.glob("*.json")):
                    if not _is_doc_id(p.stem):
                        continue
                    cand_rep = _compute_report(root, p.stem, p.read_bytes(), DOCS_DIR + "/" + p.stem + ".json", True, ruleset, rd)
                    for cand in cand_rep["issues"]:
                        if cand["id"] == t:
                            rep = cand_rep
                            issue = cand
                            break
                    if issue is not None:
                        break
            if issue is None:
                raise AppError("NF-LL-002", message="未知 issue id：" + t + "（当前文档中没有该 issue；可传 --result）")
        rule = rmap.get(issue["rule_id"])
        if rule is None:
            _tamper("issue 的 rule_id 不在当前规则集中：" + issue["rule_id"])
        out: dict[str, Any] = {"schema": EXPLAIN_SCHEMA, "target": t, "target_kind": "issue",
                               "ruleset": rs_meta, "rule": _rule_view(rule), "issue": issue,
                               "doc": rep["doc"]}
    else:
        rule = rmap.get(t)
        if rule is None:
            raise AppError("NF-LL-002", message="未知规则 id：" + t + "；可用 nf live-lint rules 查看全部规则")
        out = {"schema": EXPLAIN_SCHEMA, "target": t, "target_kind": "rule",
               "ruleset": rs_meta, "rule": _rule_view(rule)}
    out["explain_digest"] = digest(out)
    return out


# ---------------------------------------------------------------- resolve (click / jump)
def _resolve_pointer(doc: Any, pointer: str) -> Any:
    if pointer == "/":
        return doc
    cur = doc
    for seg in pointer[1:].split("/"):
        key = seg.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if key not in cur:
                raise AppError("NF-LL-002", message="指针不存在：" + pointer)
            cur = cur[key]
        elif isinstance(cur, list):
            if not key.isdigit():
                raise AppError("NF-LL-002", message="指针不是合法数组下标：" + pointer)
            idx = int(key)
            if idx >= len(cur):
                raise AppError("NF-LL-002", message="指针越界：" + pointer)
            cur = cur[idx]
        else:
            raise AppError("NF-LL-002", message="指针无法继续解析：" + pointer)
    return cur


def resolve(root: Path, ref: Any, pointer: str | None = None) -> dict:
    root = Path(root)
    if ref is None or not str(ref).strip():
        _bad_input("resolve 需要 doc_ref（nf://live-lint-doc/<id>#<pointer>）或文档 id")
    t = str(ref).strip()
    frag = None
    if t.startswith("nf://live-lint-doc/"):
        rest = t[len("nf://live-lint-doc/"):]
        if "#" in rest:
            rest, frag = rest.split("#", 1)
        target: Any = rest
    elif t.startswith("nf://"):
        _bad_input("不支持的引用协议：" + t + "（只支持 nf://live-lint-doc/<id>#<pointer>）")
    else:
        target = t
    if frag is not None and pointer is not None and frag != pointer:
        _bad_input("doc_ref 片段指针与 --pointer 不一致")
    ptr = pointer if pointer is not None else (frag if frag is not None else "/")
    if not isinstance(ptr, str):
        _bad_input("pointer 必须是字符串")
    if ptr == "":
        ptr = "/"
    if ptr != "/" and not ptr.startswith("/"):
        _bad_input("pointer 必须是以 / 开头的 JSON pointer（根为 /）：" + ptr)
    doc_id, raw, rel, _stored = find_doc(root, target)
    try:
        obj = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        _bad_input("文档不是合法 UTF-8 JSON，无法解析指针：" + str(exc))
    value = _resolve_pointer(obj, ptr)
    out: dict[str, Any] = {"schema": RESOLVE_SCHEMA, "resolved": True,
                           "doc_ref": "nf://live-lint-doc/" + doc_id + "#" + ptr, "doc_id": doc_id,
                           "path": rel, "pointer": ptr, "digest": sha256_hex(raw), "value": value}
    parts = ptr.split("/")
    if len(parts) >= 3 and parts[1] == "blocks" and parts[2].isdigit():
        idx = int(parts[2])
        blocks = obj.get("blocks") if isinstance(obj, dict) else None
        if isinstance(blocks, list) and idx < len(blocks) and isinstance(blocks[idx], dict):
            blk = blocks[idx]
            binfo: dict[str, Any] = {"index": idx}
            if isinstance(blk.get("id"), str):
                binfo["id"] = blk["id"]
            if isinstance(blk.get("type"), str):
                binfo["type"] = blk["type"]
            out["block"] = binfo
    out["resolve_digest"] = digest(out)
    return out

