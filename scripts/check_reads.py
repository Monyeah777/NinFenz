#!/usr/bin/env python3
# nf-io: inputs=verify.sh outputs=protocol/check_reads.json
"""**check 读面推导**（阶段 E 的影响闭包；不改门禁判据）。

它做什么
--------
从 `verify.sh` 静态抽每条 check（`check1()`…`check57()`）里出现的仓库路径，生成
`protocol/check_reads.json`：`check → 它读的文件/目录/glob`。

- `--write`  重新生成（唯一写点就是这个文件）
- `--check`  重新推导并与提交态比对（漂移即 exit 1；golden 口径同其他生成物）
- `--affected <path…>`  列出某次改动会碰到的 check（含 always_run）
- `--explain <n>`  打印某条 check 的读面

纪律（为什么这么做）
--------------------
- **只做推导，不做判定**：这里不决定"某 check 是否该跑"，只回答"它读了什么"。
- **抽取不到读面的 check 标 `always_run`**：宁可在选择时多跑，也不假装"这条 check 不关心任何文件"。
- **路径必须真的存在**：抽出来的 token 若解析不到任何文件/目录，就不进映射（防脚本里的示例串或
  已删除路径变成假读面）；测试会复核这一条。

不做什么
--------
不改 `verify.sh`、不加 `--only`、不参与门禁结论。要真按 check 选跑，得先给 verify.sh 加
fail-closed 的子集开关（下一刀），本脚本只提供读面事实。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop" / "src"))

from core import atomic_write  # noqa: E402

VERIFY = ROOT / "verify.sh"
OUT = ROOT / "protocol" / "check_reads.json"
SCHEMA = "nf-check-reads/1"

#: 只在仓库这些顶层目录下认路径（其余 token 多半是文本/示例）
TOPS = (
    "desktop", "app", "scripts", "protocol", "docs", "community", "results", "library",
    "clients", "packaging", "spec", "site", "engine", "tui", "wiki", "skills", "audit",
    "decisions", "handovers", "patterns", "postmortems", "integrations", "examples",
    "03_管线库", "04_模块库", "05_资产库",
)
#: 路径 token 要允许 CJK 文件名（仓库里大量 `03_管线库/P00_通用文档生成管线.md` 这种）；尾部标点交给 _clean
PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])(" + "|".join(re.escape(t) for t in TOPS) + r")/[^\s'\"`,;:()<>]+"
)
MARKER = re.compile(r"echo '== \[(\d+)/")


def _clean(token: str) -> str:
    tok = token.strip().strip("'\"`")
    # 去掉句中尾随标点；保留 glob 的 * ? [ ]
    while tok and tok[-1] in ".,;:!)]}":
        tok = tok[:-1]
    return tok


def _resolvable(tok: str) -> bool:
    """能落到真实文件/目录才算读面（glob 至少命中一个）。"""
    # 构建产物不是读面依赖；干净检出时这些目录不存在，不能让它们进 golden。
    bare = tok.rstrip("/")
    if bare.endswith(("/obj", "/target", "/bin", "/node_modules", "/.gradle", "/build")):
        return False
    if any(ch in tok for ch in "*?[]"):
        return any(ROOT.glob(tok))
    return (ROOT / tok).exists()


def split_sections(text: str) -> dict[int, str]:
    """按 `echo '== [N/…` 切段；check N 的函数体就是它到下一个 marker 之间。"""
    marks: list[tuple[int, int]] = []
    for m in MARKER.finditer(text):
        n = int(m.group(1))
        # 只认函数定义里的那一个 marker（每个 check 一条 echo），同一 N 取首个
        if not marks or marks[-1][0] != n:
            marks.append((n, m.start()))
    prev: dict[int, int] = {}
    dedup: list[tuple[int, int]] = []
    for n, pos in marks:
        if n in prev:
            continue
        prev[n] = pos
        dedup.append((n, pos))
    dedup.sort(key=lambda x: x[1])
    out: dict[int, str] = {}
    for i, (n, pos) in enumerate(dedup):
        end = dedup[i + 1][1] if i + 1 < len(dedup) else len(text)
        out[n] = text[pos:end]
    return out


def derive() -> dict:
    text = VERIFY.read_text(encoding="utf-8")
    sections = split_sections(text)
    checks: dict[str, dict] = {}
    for n in sorted(sections):
        found: set[str] = set()
        # 用 finditer 取 group(0)：正则里的顶层目录是捕获组，findall 只会回目录名。
        for m in PATH_RE.finditer(sections[n]):
            tok = _clean(m.group(0))
            if not tok or not _resolvable(tok):
                continue
            found.add(tok)
        reads = sorted(found)
        checks[str(n)] = {"always_run": not reads, "reads": reads}
    return {
        "schema": SCHEMA,
        "source": {"file": "verify.sh", "sha256": hashlib.sha256(VERIFY.read_bytes()).hexdigest()},
        "checks": checks,
    }


def render(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def affected(doc: dict, changed: list[str]) -> list[int]:
    norm = [c.replace("\\", "/").lstrip("./") for c in changed]
    hits: set[int] = set()
    for key, rec in doc["checks"].items():
        if rec["always_run"]:
            hits.add(int(key))
            continue
        for read in rec["reads"]:
            if any(ch in read for ch in "*?[]"):
                if any(Path(n).match(read) for n in norm):
                    hits.add(int(key))
                    break
            else:
                base = read.rstrip("/")
                if any(n == base or n.startswith(base + "/") for n in norm):
                    hits.add(int(key))
                    break
    return sorted(hits)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # 不支持的流没有 reconfigure ⇒ 保持原编码
            pass
    ap = argparse.ArgumentParser(description="check 读面推导与影响闭包（只读仓库，只写 protocol/check_reads.json）")
    ap.add_argument("--write", action="store_true", help="重新生成 protocol/check_reads.json")
    ap.add_argument("--check", action="store_true", help="与提交态比对（漂移 exit 1）")
    ap.add_argument("--affected", nargs="+", metavar="PATH", help="给定改动路径，列出受影响 check")
    ap.add_argument("--explain", type=int, metavar="N", help="打印某条 check 的读面")
    ap.add_argument("--command", nargs="+", metavar="PATH",
                    help="把受影响 check 渲染成 verify.sh 的子集命令（需 --only-check 已落地，否则只作提示）")
    args = ap.parse_args(argv)

    doc = derive()
    if args.write:
        atomic_write.write_text(OUT, render(doc))
        always = sum(1 for r in doc["checks"].values() if r["always_run"])
        print(f"wrote {OUT.relative_to(ROOT)}：{len(doc['checks'])} 条 check，其中 always_run {always} 条")
        return 0
    if args.check:
        want = render(doc)
        got = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
        if want != got:
            print("FAIL: protocol/check_reads.json 与 verify.sh 不一致（请跑 --write）")
            return 1
        print(f"check_reads ok（{len(doc['checks'])} 条）")
        return 0
    if args.explain is not None:
        rec = doc["checks"].get(str(args.explain))
        if rec is None:
            print(f"没有 check {args.explain}", file=sys.stderr)
            return 2
        print(f"check {args.explain}：always_run={rec['always_run']}")
        for r in rec["reads"]:
            print("  " + r)
        return 0
    if args.affected:
        hits = affected(doc, args.affected)
        print("受影响 check：" + (", ".join(str(h) for h in hits) if hits else "（无）"))
        return 0
    if args.command:
        hits = affected(doc, args.command)
        if not hits:
            print("没有受影响的 check（改动只落在没人读的路径上）")
            return 0
        print("bash verify.sh --only-check " + ",".join(str(h) for h in hits))
        print(
            "# 注：--only-check 需要作者批准（verify.sh 被 conformance/审计/批准记录三重锁）；"
            "未落地时这条只是「该看哪些 check」的提示，门禁仍用全量档。",
            file=sys.stderr,
        )
        return 0
    print(render(doc), end="")
    return 0


if __name__ == "__main__":
    # Windows 管道默认按 locale（GBK）编码：入口自钉 UTF-8 stdio，
    # 否则中文/结论行进管道后，按 UTF-8 读的消费方（CI/测试）会解码失败。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
