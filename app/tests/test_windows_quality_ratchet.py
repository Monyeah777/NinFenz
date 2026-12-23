"""Windows IADE 代码质量棘轮：把本轮修补后的质量规则钉成可复跑的 pytest（只降不升）。"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
PAGES = SRC / "NFStudio.App" / "Pages"


def _cs_files() -> list[Path]:
    return [p for p in SRC.rglob("*.cs") if "bin" not in p.parts and "obj" not in p.parts]


def _texts() -> dict[Path, str]:
    return {p: p.read_text(encoding="utf-8", errors="ignore") for p in _cs_files()}


def test_no_local_S_Err_helper_duplication() -> None:
    """S() / Err() 只应有 PageUi 的一份实现（本轮从 47+47 份收敛到 1）。"""
    page_texts = {p: t for p, t in _texts().items() if p.parent == PAGES and p.name != "PageUi.cs"}
    defs_s = sum(len(re.findall(r"(?m)^\s*(?:private|internal|public)?\s*static\s+string\s+S\s*\(", t)) for t in page_texts.values())
    defs_err = sum(len(re.findall(r"(?m)^\s*(?:private|internal|public)?\s*static\s+string\s+Err\s*\(", t)) for t in page_texts.values())
    assert defs_s == 0, f"page 里又出现了本地 S() 定义：{defs_s}"
    assert defs_err == 0, f"page 里又出现了本地 Err() 定义：{defs_err}"
    assert (PAGES / "PageUi.cs").is_file(), "PageUi.cs 共享助手缺失"


def test_no_stringly_typed_true_comparisons() -> None:
    bad = sum(len(re.findall(r'S\([^()]*\)\s*[!=]=\s*"True"', t)) for t in _texts().values())
    assert bad == 0, f"又出现了 S(x) == \"True\" 比较：{bad}"


def test_no_bare_File_WriteAllText() -> None:
    bad = sum(len(re.findall(r"(?<!Atomic)File\.WriteAllText\(", t)) for p, t in _texts().items() if p.name != "AtomicFile.cs")
    assert bad == 0, f"共享状态写又绕过 AtomicFile：{bad}"


def test_async_void_handlers_are_guarded() -> None:
    texts = list(_texts().values())
    handlers = sum(len(re.findall(r"async\s+void\s+\w+\s*\(", t)) for t in texts)
    guarded = sum(t.count("ReportUiException(") for t in texts)
    assert guarded >= handlers, f"async void={handlers} guarded={guarded}：所有 async void 都应被 ReportUiException 兜底"


def test_empty_catch_ratchet() -> None:
    bad = sum(len(re.findall(r"catch\s*\{\s*\}", t)) for t in _texts().values())
    assert bad <= 5, f"空 catch 反弹：{bad}（本轮已从 62 降到 5；只许降）"


def test_workbench_page_stays_split() -> None:
    main = PAGES / "WorkbenchPage.xaml.cs"
    lines = len(main.read_text(encoding="utf-8").splitlines())
    assert lines <= 1600, f"WorkbenchPage.xaml.cs 又膨胀：{lines} 行"
    for name in ("Agent", "Code", "Ade", "Assemble"):
        assert (PAGES / f"WorkbenchPage.{name}.cs").is_file(), f"缺少 partial 文件 WorkbenchPage.{name}.cs"


def test_appservices_reference_ratchet() -> None:
    total = sum(t.count("AppServices.") for t in _texts().values())
    assert total <= 80, f"AppServices 静态引用反弹：{total}（1187 → 146 → 本轮 ~65；后续只降）"
    pages = [pp for pp in PAGES.glob("*.xaml.cs") if "AppServices." in pp.read_text(encoding="utf-8").replace("AppServices.Current", "")]
    assert not pages, f"页面又直接摸 AppServices：{[p.name for p in pages][:5]}"



def test_call_wrapper_deduped_into_extension() -> None:
    """38 份 `private CoreResponse Call(...) => _client.Call(...)` 已收成 CoreClientExtensions.CallOp。"""
    wrappers = sum(len(re.findall(r"private CoreResponse Call\(string op", tt)) for pp, tt in _texts().items() if pp.name != "IadeWorkspaceService.cs")
    assert wrappers == 0, f"又出现本地 Call 包装：{wrappers}"
    assert (SRC / "NFStudio.App.Core" / "CoreClientExtensions.cs").is_file()
    assert sum(tt.count("_client.CallOp(") for tt in _texts().values()) >= 250


def test_onback_handlers_deduped() -> None:
    """48 份逐字相同的 OnBack 已收进 PageBack.g.cs → PageUi.Back(Frame)。"""
    bad = sum(len(re.findall(r"void OnBack\(object sender", tt)) for pp, tt in _texts().items() if pp.name not in ("PageBack.g.cs", "PageUi.cs"))
    assert bad == 0, f"又有页面手写 OnBack body：{bad}"
    assert (PAGES / "PageBack.g.cs").is_file()


def test_workbench_page_uses_service_graph_snapshot() -> None:
    """Q-04 第一刀：WorkbenchPage 不再各方法直接摸 AppServices，只保留一处 AppServices.Current 初始化 _svc。"""
    for name in ("WorkbenchPage.xaml.cs", "WorkbenchPage.Ade.cs", "WorkbenchPage.Agent.cs", "WorkbenchPage.Assemble.cs", "WorkbenchPage.Code.cs"):
        text = (PAGES / name).read_text(encoding="utf-8")
        hits = text.count("AppServices.")
        assert hits == 0, f"{name} 仍有 AppServices 直取 {hits}"
    wb = (PAGES / "WorkbenchPage.xaml.cs").read_text(encoding="utf-8")
    assert "ServiceGraph _svc = ServiceGraph.Current" in wb
    assert (SRC / "NFStudio.App" / "ServiceGraph.cs").is_file()

def test_service_graph_is_navigation_injected_instance() -> None:
    texts = [pp.read_text(encoding="utf-8") for pp in PAGES.glob("*.xaml.cs")]
    assert sum(x.count("private static ServiceGraph _svc") for x in texts) == 0, "还有静态 _svc 属性"
    assert sum(x.count("private ServiceGraph _svc = ServiceGraph.Current;") for x in texts) >= 80
    all_texts = texts + [(PAGES / "PageInjection.g.cs").read_text(encoding="utf-8")]
    assert sum(x.count("_svc = e.Parameter as ServiceGraph ?? _svc;") for x in all_texts) >= 80
    assert (PAGES / "PageInjection.g.cs").is_file()

def test_sr08_order_id_guards() -> None:
    ordsvc = (SRC / "NFStudio.App.Core" / "ProductionOrderService.cs").read_text(encoding="utf-8")
    assert "SetParams id guard" in ordsvc
    mapping = (PAGES / "MappingPage.xaml.cs").read_text(encoding="utf-8")
    assert "SR-08" in mapping and "id.IndexOfAny" in mapping


def test_servicegraph_atomic_catalog_publish() -> None:
    sg = (SRC / "NFStudio.App" / "ServiceGraph.cs").read_text(encoding="utf-8")
    appsvc = (SRC / "NFStudio.App" / "AppServices.cs").read_text(encoding="utf-8")
    assert "Volatile.Read(ref _catalog)" in sg
    assert "Volatile.Write(ref _catalog, next)" in sg
    assert "private set => ServiceGraph.Current" not in appsvc
    assert (SRC / "NFStudio.App" / "ServiceCatalog.cs").is_file()
    assert "var next = new ServiceCatalog()" in appsvc
    assert appsvc.count("ServiceGraph.Publish(next)") >= 4
