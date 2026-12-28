"""setparams-cas + session-conflict-ui 静态面：C# 订单锁/CAS 接线、工作台会话冲突显式选择与双语资源。"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def test_setparams_uses_order_lock_and_read_version_cas() -> None:
    svc = _read(CORE / "ProductionOrderService.cs")
    set_start = svc.index("public CoreResponse SetParams(")
    locked_start = svc.index("private CoreResponse SetParamsLocked(")
    guard_start = svc.index("private CoreResponse CheckExpectedParamsVersion(")
    set_body = svc[set_start:locked_start]
    assert "OrderFileLock.TryAcquire" in set_body, "SetParams 必须在订单统一 <id>.lock 内"
    assert "using var locked" in set_body, "SetParams 必须 acquire/release 订单锁"
    assert "SetParamsLocked(path, raw, doc" in set_body, "读-校验-写必须在锁内基于最新 doc"
    locked_body = svc[locked_start:guard_start]
    assert "CheckExpectedParamsVersion(doc, expectedRevision, expectedDigest)" in locked_body
    assert "expected_revision" in locked_body, "expected revision 必须进入 core order-edit 校验"
    guard_body = svc[guard_start:]
    # conftest 的兼容读会把旧测试模块看到的 CoreOps.op_* 名字重写成连字符 op 名。
    assert ('"order-check"' in guard_body or "op_order_check" in guard_body) and "canonical_digest" in guard_body
    assert guard_body.count("NF-ORD-004") >= 2, "旧 revision / 旧 canonical_digest 都必须 NF-ORD-004"
    assert "AtomicFile.WriteAllTextIfUnchanged" in locked_body, "锁内保留非配合写者的第二道内容复核"


def test_csharp_order_lock_matches_python_nf_file_lock_1() -> None:
    py_lock = _read(ROOT / "app" / "cli" / "nf_app" / "file_lock.py")
    py_order = _read(ROOT / "app" / "cli" / "nf_app" / "commands" / "order_cmd.py")
    assert 'LOCK_FORMAT = "nf-file-lock/1"' in py_lock
    assert 'lock_path = orders_dir / f"{order_id}.lock"' in py_order
    svc = _read(CORE / "ProductionOrderService.cs")
    lock_src = svc[svc.index("public sealed class OrderFileLock"):]
    assert 'LockFormat = "nf-file-lock/1"' in lock_src
    for field in ("format", "lock_id", "pid", "host", "acquired_at", "lease_seconds", "expires_at"):
        assert '"' + field + '"' in lock_src, f"C# nf-file-lock/1 缺 field {field}"
    assert "FileMode.CreateNew" in lock_src, "锁文件/guard 必须 O_EXCL 原子建"
    assert "path + \".guard\"" in lock_src, "必须复用 Python 的 <lock>.guard 串行协议"
    assert "OwnsLock(_path, lockId)" in lock_src, "释放必须只删 lock_id 属于自己的锁"
    assert "IsPidAlive" in lock_src and "TryReadLegacyLock" in lock_src, "同机死 PID 回收 + 旧 {pid,at} 锁兼容"


def test_orders_contract_and_detail_vm_pass_read_version() -> None:
    contracts = _read(CORE / "Domain" / "Orders" / "OrderServiceContracts.cs")
    assert "long? ExpectedRevision = null, string? ExpectedDigest = null" in contracts
    assert "long? expectedRevision = null, string? expectedDigest = null" in contracts
    vm = _read(CORE / "Domain" / "Orders" / "OrderDetailViewModel.cs")
    assert "View.Revision, View.CanonicalDigest" in vm
    assert "SaveOrderParams(request.OrderId, request.Inputs, request.ExpectedRevision, request.ExpectedDigest)" in vm
    fake = _read(CORE / "Domain" / "Orders" / "FakeOrdersService.cs")
    assert "new OrderParamSaveRequest(orderId, inputs.ToArray(), expectedRevision, expectedDigest)" in fake
    svc = _read(CORE / "ProductionOrderService.cs")
    assert "SaveOrderParams(string orderId, IReadOnlyList<OrderParamInput> inputs, long? expectedRevision = null, string? expectedDigest = null)" in svc
    assert "SetParams(orderId, OrderParamValues.Build(inputs), expectedRevision, expectedDigest)" in svc


def test_workbench_page_shows_explicit_conflict_choices() -> None:
    page = _read(APP / "Pages" / "WorkbenchPage.xaml.cs")
    ade = _read(APP / "Pages" / "WorkbenchPage.Ade.cs")
    assert "_sessionStore.Save(session);" not in page, "旧的无视返回值 Save 必须消失"
    assert "SessionFlow.TrySave(session)" in page, "SaveSession 必须消费 Save 的 bool"
    assert "ShowSessionConflictAsync" in page and "ShowSessionConflictAsync" in ade
    assert "ContentDialog" in ade and "ShowAsync()" in ade, "冲突必须显式对话框提示"
    assert "DefaultButton = ContentDialogButton.Close" in ade, "Enter/默认按钮不能直接选重新载入（会丢弃本地会话）"
    assert "DefaultButton = ContentDialogButton.Primary" not in ade, "旧的默认重新载入必须撤销"
    assert "SessionFlow.KeepLocal()" in ade, "必须提供保留本地（显式覆盖）分支"
    assert "RestoreSession()" in ade, "必须提供重新载入分支"
    assert "UxCode_Workbench_SessionConflictTitle" in ade
    assert "UxCode_Workbench_SessionConflictReload" in ade and "UxCode_Workbench_SessionConflictKeepLocal" in ade
    store = _read(CORE / "WorkbenchSessionStore.cs")
    assert "public sealed class WorkbenchSessionConflictFlow" in store
    assert "public bool KeepLocal()" in store and "public WorkbenchSession Reload()" in store
    assert "_store.Load();" in store, "保留本地先刷新基线再做显式 CAS Save"
    assert "HasConflict = true" in store and "PendingLocal = session" in store


def _resw(lang: str) -> dict[str, str]:
    root = ET.parse(ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings" / lang / "Resources.resw").getroot()
    return {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}


def test_conflict_and_cas_resources_bilingual_with_explicit_copy() -> None:
    zh, en = _resw("zh-CN"), _resw("en-US")
    assert set(zh) == set(en), "zh/en resw key 集合不一致"
    keys = [k for k in zh if k.startswith("UxCode_Workbench_SessionConflict")] + [
        "UxCode_ProdOrder_LockBusyMessage", "UxCode_ProdOrder_LockBusyFix",
        "UxCode_ProdOrder_RevisionMismatchMessage", "UxCode_ProdOrder_CasMismatchMessage",
        "UxCode_ProdOrder_CasMismatchFix",
    ]
    for key in keys:
        assert key in zh and key in en, key
        assert zh[key].strip() and en[key].strip(), key
        assert not re.search(r"[\u4e00-\u9fff]", en[key]), f"en-US 仍含中文: {key}"
        assert zh[key] != en[key], f"未翻译: {key}"
        assert sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", zh[key])) == sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", en[key])), key
    assert "另一窗口已修改" in zh["UxCode_Workbench_SessionConflictTitle"]
    assert "重新载入" in zh["UxCode_Workbench_SessionConflictReload"] and "放弃本地会话" in zh["UxCode_Workbench_SessionConflictReload"]
    assert "保留本地" in zh["UxCode_Workbench_SessionConflictKeepLocal"] and "覆盖磁盘" in zh["UxCode_Workbench_SessionConflictKeepLocal"]
    assert "Cancel" == en["UxCode_Workbench_SessionConflictCancel"]
