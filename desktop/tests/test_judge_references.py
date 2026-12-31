"""**指认判据必须在场**：代码与文档里点名 `test_x.py` / `test_x.test_y` 时，被判据要真的存在。

依据（2026-10-01）：`AGENTS.md` 记着一次「文档承诺由 `validatePath` 拦截、仓库里却根本没有该实现」
的**虚假保证**；同一类风险是指认一个**不存在或已改名**的判据——读者按图索骥找不到，更糟的是
以为某条纪律有常驻判据、其实没有（本轮就核出一次这类错位：`interp_diet` 说「由 test_launcher
钉住」确有其事，但覆盖窄到挡不住它要挡的回归）。

口径（**只认可解析的两种形式**，不认散文里偶然出现的 `test_` 词）：`test_<名>.py` 与
`test_<文件>.<成员>`（成员允许以 `*` 结尾表示一族，按前缀判定）。当前实盘：代码面与
文档面的指认全部解析到位。

解析面（2026-12-14 对齐实况）：判据文件不只在 `desktop/tests/`——app 面判据在
`app/tests/`（production_cards 与 results/app 历史记录真实指认），另有原型自带单测
`app/prototypes/**/test_*.py`。只扫 desktop/tests 会把**在场**判据误判成「不在场」。
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

TESTS = ROOT / "desktop" / "tests"
#: 判据树：desktop 判据 + app 面判据（+ 原型自带单测，见 `_test_sources`）。
TEST_DIRS = (TESTS, ROOT / "app" / "tests")
#: 已知的外部/历史指认 → 理由（当前为空；有例外必须逐条写明）。
KNOWN_EXTERNAL: dict = {
    "test_timing_fixture": "windows_defect_hunter 生成的合成夹具文件名（写临时根，非仓内判据）",
    "test_copy_fixture": "windows_defect_hunter 生成的合成夹具文件名（写临时根，非仓内判据）",
    "test_weak_fixture": "windows_defect_hunter 生成的合成夹具文件名（写临时根，非仓内判据）",
    "test_mut_helper": "windows_defect_hunter 生成的合成夹具文件名（写临时根，非仓内判据）",
    "test_windows_a": "windows_docs_stats 的样例统计口径（例名，不是判据）",
    "test_file": "windows_risk_ledger 的负例路径样例 no/such/test_file.py（不是判据）",
}

_FILE_REF = re.compile(r"\b(test_[a-z0-9_]+)\.py\b")
_MEMBER_REF = re.compile(r"\b(test_[a-z0-9_]+)\.(test_[a-z0-9_]+|Test[A-Za-z0-9_]*)\*?")
#: **元变量**（散文里举例用的占位名）：`test_x.py` / `test_foo.py` 这类不是指认，跳过。
#: 依据（2026-10-01，本判据自己抓到的）：CHANGELOG 里写「文档点名 `test_x.py` 时……」被当成真指认。
_PLACEHOLDER = re.compile(r"^test_(x|y|z|a|b|c|foo|bar|baz)$")


def _test_sources():
    for d in TEST_DIRS:
        if d.is_dir():
            yield from sorted(d.glob("test_*.py"))
    proto = ROOT / "app" / "prototypes"
    if proto.is_dir():
        yield from sorted(proto.rglob("test_*.py"))


def _test_texts() -> dict:
    texts: dict = {}
    for p in _test_sources():
        texts[p.stem] = texts.get(p.stem, "") + p.read_text(encoding="utf-8", errors="replace")
    return texts


def resolve(rel: str, member: str, texts: dict) -> str:
    """→ 问题描述（可解析返回空串）。"""
    if _PLACEHOLDER.match(rel):
        return ""
    if rel in KNOWN_EXTERNAL:
        return ""
    if rel not in texts:
        return "判据文件 %s.py 不在场" % rel
    if member:
        stem = member.rstrip("*")
        if stem and stem not in texts[rel]:
            return "%s.py 里没有 %s" % (rel, member)
    return ""


class JudgeReferenceTest(unittest.TestCase):
    def _code_files(self):
        return (sorted((ROOT / "desktop" / "src" / "core").glob("*.py"))
                + sorted((ROOT / "scripts").glob("*.py"))
                + sorted((ROOT / ".github" / "scripts").glob("*.py")))

    def _docs(self):
        out = []
        for pat in ("*.md", "docs/*.md", "skills/**/*.md", "community/**/*.md", "results/**/*.md"):
            out += sorted(ROOT.glob(pat))
        return out

    def test_code_side_judge_references_resolve(self):
        texts = _test_texts()
        bad, checked = [], 0
        for p in self._code_files():
            text = p.read_text(encoding="utf-8", errors="replace")
            for m in _FILE_REF.finditer(text):
                checked += 1
                issue = resolve(m.group(1), "", texts)
                if issue:
                    bad.append("%s → %s（%s）" % (p.name, m.group(0), issue))
            for m in _MEMBER_REF.finditer(text):
                checked += 1
                issue = resolve(m.group(1), m.group(2), texts)
                if issue:
                    bad.append("%s → %s（%s）" % (p.name, m.group(0), issue))
        self.assertGreaterEqual(checked, 3, "没扫到代码面的判据指认（判据可能已失效）")
        self.assertEqual([],
 bad,
 "指认的判据不存在（修复指引：改指认，或把文件/成员补回来）：%s" % bad)

    def test_doc_side_judge_references_resolve(self):
        texts = _test_texts()
        bad, checked = [], 0
        for p in self._docs():
            for m in _FILE_REF.finditer(p.read_text(encoding="utf-8", errors="replace")):
                checked += 1
                issue = resolve(m.group(1), "", texts)
                if issue:
                    bad.append("%s → %s（%s）" % (p.relative_to(ROOT).as_posix(),
 m.group(0),
 issue))
        self.assertGreaterEqual(checked, 30, "没扫到文档面的判据指认（判据可能已失效）")
        self.assertEqual([], bad, "文档指认的判据不存在：%s" % bad)

    def test_exemptions_are_not_stale(self):
        texts = _test_texts()
        stale = sorted(k for k in KNOWN_EXTERNAL if k in texts)
        self.assertEqual([], stale, "KNOWN_EXTERNAL 里有已在场的判据（该划掉了）：%s" % stale)


if __name__ == "__main__":
    unittest.main()
