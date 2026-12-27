"""I-02: hardcoded CJK lint gate (XAML must be x:Uid; code-behind literals ratchet)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json"


def test_cjk_lint_check_passes_and_xaml_is_fully_owned() -> None:
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert base["xaml_untagged"] == []
    assert base["cjk_code_literals"] == 0, "i18n 收口后 code-behind CJK 字面量基线必须是 0（只许降）"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "windows_i18n_lint.py"), "--check"], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["ok"] is True and out["xaml_untagged"] == 0 and out["cjk_code_literals"] == 0
    assert out["source_files_scanned"] == base["source"]["files_scanned"]
    assert out["source_cjk_literals"] == base["source"]["cjk_literals"]
    assert out["source_residual_files"] == len(base["source"]["residual_files"])
    assert out["regressed_files"] == []


def _lum(hex6: str) -> float:
    v = [int(hex6[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def _ratio(fg: str, bg: str) -> float:
    a, b = _lum(fg), _lum(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def test_workbench_theme_palette_meets_wcag_aa_contrast() -> None:
    import re
    xaml = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    palettes = {}
    for theme in ("Light", "Dark"):
        block = xaml.split(f'x:Key="{theme}">', 1)[1].split("</ResourceDictionary>", 1)[0]
        palettes[theme] = dict(re.findall(r'x:Key="(Wb\w+)" Color="#([0-9A-Fa-f]{6})"', block))
    pairs = [("WbText", "WbSurface"), ("WbSecondary", "WbSurface"), ("WbText", "WbSurfaceCard"),
             ("WbSecondary", "WbSurfaceCard"), ("WbText", "WbSurfaceVariant"), ("WbSecondary", "WbSurfaceVariant"),
             ("WbInkText", "WbInk")]
    bad = []
    for theme, pal in palettes.items():
        for fg, bg in pairs:
            r = _ratio(pal[fg], pal[bg])
            if r < 4.5:
                bad.append(f"{theme}:{fg}/{bg}={r:.2f}")
    assert not bad, "WCAG AA contrast fail: " + ", ".join(bad)



def _load_gate():
    import importlib.util

    spec = importlib.util.spec_from_file_location("windows_i18n_lint", ROOT / "scripts" / "windows_i18n_lint.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_whole_windows_source_surface_residual_is_quantified() -> None:
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    src = base["source"]
    residual = src["residual_files"]
    assert base["schema"] == "nf-windows-i18n-lint-baseline/2"
    assert src["files_scanned"] >= 600, "全量源面扫描必须覆盖 app/windows/src 的 605 个 .cs（排除 bin/obj）"
    assert src["cjk_literals"] == sum(v["literals"] for v in residual.values())
    assert src["cjk_chars"] == sum(v["chars"] for v in residual.values())
    assert 0 <= src["cjk_literals"] <= 462, "source 面 CJK 字面量棘轮只许降（1115 -> 462 -> 0 可达）"
    assert 0 <= len(residual) <= 49, "残留文件只许降（60 -> 49 -> 0 可达）"
    for rel, v in residual.items():
        assert rel.endswith(".cs") and v["literals"] > 0 and v["chars"] > 0, rel
    for gone in (
        "NFStudio.App.Core/AppNavigation.cs",
        "NFStudio.App.Core/ProductionOrderService.cs",
        "NFStudio.App.Core/Home/HomeCopy.cs",
        "NFStudio.App.Core/Help/HelpCenter.cs",
        "NFStudio.App.Core/ReflowService.cs",
        "NFStudio.App.Core/Domain/Stale/StaleText.cs",
        "NFStudio.App.Core/Domain/Orders/OrderDetailPanelsViewModel.cs",
        "NFStudio.App.Core/Domain/Orders/OrderListViewModel.cs",
        "NFStudio.App.Core/Domain/Orders/OrderDetailView.cs",
        "NFStudio.App.Core/Domain/Orders/OrderListPresentation.cs",
        "NFStudio.App.Core/Domain/Orders/OrderChainPresentation.cs",
    ):
        assert gone not in residual, f"{gone} 不应再有 CJK 字面量"


def test_source_surface_ratchet_fails_on_new_or_regressed_file() -> None:
    gate = _load_gate()
    cur = gate.scan()
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert gate._diff(cur, base)[0] == [], "当前源面与基线一致，不应有回退文件"

    # Per-file ratchet on a synthetic pair: one extra literal/char in an existing file regresses.
    # (After the residual reaches zero there is no real residual file left to tighten.)
    before = {"source": {"cjk_literals": 3, "cjk_chars": 6, "residual_files": {"Probe.cs": {"literals": 3, "chars": 6}}}}
    after = {"source": {"cjk_literals": 4, "cjk_chars": 8, "residual_files": {"Probe.cs": {"literals": 4, "chars": 8}}}}
    assert "Probe.cs" in gate._diff(after, before)[0], "文件字面量回涨必须被棘轮识别"
    assert gate._diff(before, before)[0] == [], "与基线相同的残余不算回退"

    # Tightening the baseline below the current residual must report regressions too.
    if cur["source"]["residual_files"]:
        tightened = json.loads(json.dumps(cur))
        tightened["source"]["residual_files"] = {}
        tightened["source"]["cjk_literals"] = 0
        tightened["source"]["cjk_chars"] = 0
        assert gate._diff(cur, tightened)[0], "当前残余高于收紧后的基线必须报回退"

    extended = json.loads(json.dumps(cur))
    extended["source"]["residual_files"]["NFStudio.App.Core/NewHardcodedFile.cs"] = {"literals": 1, "chars": 2}
    assert "NFStudio.App.Core/NewHardcodedFile.cs" in gate._diff(extended, base)[0], "新增含 CJK 字面量的文件必须被棘轮识别"


def test_source_allowlist_is_exact_counted_live_and_justified() -> None:
    """Pure data / non-user-facing literals stay CJK only via an explicit, audited allowlist."""
    gate = _load_gate()
    assert gate.SOURCE_ALLOWLIST, "纯数据/非用户文案必须逐条登记在 gate allowlist 并写明理由"
    assert gate._allowlist_problems() == [], gate._allowlist_problems()
    total = sum(count for entries in gate.SOURCE_ALLOWLIST.values() for _, count, _, _ in entries)
    assert total > 0
    for rel, entries in gate.SOURCE_ALLOWLIST.items():
        assert rel.endswith(".cs") and entries, rel
        for literal, count, category, reason in entries:
            assert isinstance(count, int) and count >= 1, (rel, literal)
            assert category.strip() and reason.strip(), (rel, literal)
            assert category in {"keyword_data", "match_pattern", "llm_prompt"}, (rel, category)
    cur = gate.scan()
    assert cur["source"]["allowlisted_literals"] == total, "allowlist 的 count 必须被源面恰好用尽（不允许过宽或陈旧条目）"
    assert cur["source"]["allowlisted_chars"] > 0
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert base["source"].get("allowlisted_literals") == cur["source"]["allowlisted_literals"]
    assert base["source"].get("allowlisted_chars") == cur["source"]["allowlisted_chars"]
    # Allowlisting only removes data literals from the source ratchet; every allowlisted file
    # still exists in the 605-file scan and is not counted as residual.
    for rel in gate.SOURCE_ALLOWLIST:
        assert rel not in cur["source"]["residual_files"], rel


def _resw_pairs():
    import xml.etree.ElementTree as ET

    root = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"
    def rw(lang):
        tree = ET.parse(root / lang / "Resources.resw").getroot()
        return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.findall("data")}
    return rw("zh-CN"), rw("en-US")


def test_migrated_core_catalog_has_en_resources_and_placeholder_parity() -> None:
    import re

    zh, en = _resw_pairs()
    assert set(zh) == set(en), "zh-CN / en-US resw key set diverged"
    prefixes = ("UxCode_Nav_", "UxCode_OrderChain_", "UxCode_OrderList_", "UxCode_OrderDetailView_",
                "UxCode_OrderListVm_", "UxCode_OrderPanels_", "UxCode_StaleText_",
                "UxCode_ReflowService_", "UxCode_ProdOrder_",
                # i18n-core final pass: both source-CJK workstreams get the same bilingual/parity check.
                "UxCode_CoreA_", "UxCode_CoreB_")
    keys = [k for k in zh if k.startswith(prefixes) or k.startswith("home.") or k.startswith("help.")]
    assert len(keys) > 500, len(keys)
    han = re.compile(r"[\u4e00-\u9fff]")
    for k in keys:
        z, e = zh[k], en[k]
        assert z and e, k
        assert not han.search(e), f"en-US 仍含中文: {k}"
        assert z != e or not han.search(z), f"未翻译: {k}"
        assert sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", z)) == sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", e)), f"占位符不一致: {k}"


def test_appnavigation_resource_titles_drive_navitem() -> None:
    zh, en = _resw_pairs()
    assert zh["UxCode_Nav_Title_home"] == "主页" and en["UxCode_Nav_Title_home"] == "Home"
    assert zh["UxCode_Nav_Area_Start"] == "开始" and en["UxCode_Nav_Area_Start"] == "Start"
    assert zh["UxCode_Nav_Title_expertAssemblyViewPage"] == "装配视图" and en["UxCode_Nav_Title_expertAssemblyViewPage"] == "Assembly View"
    nav = (ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "AppNavigation.cs").read_text(encoding="utf-8")
    assert 'public sealed record NavItem(' in nav and 'public string Title => NavText(TitleKey);' in nav
    assert 'new("home", "UxCode_Nav_Title_home", "Home", "UxCode_Nav_Area_Start", "UxCode_Nav_Keywords_home", "ImportPage")' in nav
    assert 'new("home", "主页"' not in nav
