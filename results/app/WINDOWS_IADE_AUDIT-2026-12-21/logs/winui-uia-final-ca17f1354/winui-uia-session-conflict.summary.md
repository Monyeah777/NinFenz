# WinUI UIA WorkbenchSession conflict smoke - generated summary

- result: **PASS** (32 passed / 0 failed / 32 checks)
- started: 2026-12-27T12:56:09Z; finished: 2026-12-27T12:56:15Z
- repo HEAD: ca17f135416d7e2d2eacf69f298847aa53a2a7da; branch: v5-meta-capabilities-2026-12-06; dirty paths recorded: 1
- exe: D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe
- exe sha256: 649B4828B2DE9847B1A21AEDCAC589E5D1C3F7BB9249F77F9D60A5E1970D37BC
- dataRoot: D:\NinFenz\.nf-logs\winui-uia-runs\conflict-20261227-205609-22408 (kept=True)
- process: pid=7788; session=1
- window: hwnd=1837190; class=WinUIDesktopWin32WindowClass; ownerPid=7788

| check | result | detail |
|---|---|---|
| launch.process_alive | PASS | pid=7788; hasExited=False |
| window.hwnd_created | PASS | hwnd=1837190; childMainWindowTitle=NF Studio |
| window.real_win32_window | PASS | IsWindow=True; IsWindowVisible=True; ownerPid=7788; class=WinUIDesktopWin32WindowClass |
| window.uia_root | PASS | name=NF Studio; controlType=ControlType.Window; bounds=1280x800; offscreen=False |
| shell.ready | PASS | ActionStatusText present in the UIA tree |
| workbench.three_docs_listed | PASS | items=uia-doc-A.md · iade-aa08c8ac8e13 / uia-doc-B.md · iade-29f6b087a156 / uia-doc-C.md · iade-d5a83d913208 |
| workbench.context_is_workbench | PASS | ShellContextText=工作台 |
| conflict.initial_session_auto_saved | PASS | disk document_id=iade-aa08c8ac8e13; expected=iade-aa08c8ac8e13 |
| workbench.initial_selection_doc_a | PASS | selected=uia-doc-A.md · iade-aa08c8ac8e13 |
| conflict.preset_external_writer_changed_session | PASS | document_id=iade-29f6b087a156 (doc B); sha changed |
| conflict.local_change_doc_c_selected | PASS | tried uia-doc-C.md |
| conflict.dialog_title_appears | PASS | found element name=另一窗口已修改工作台会话 |
| conflict.dialog_buttons_present | PASS | primaryId=PrimaryButton found=True; primaryName=重新载入; secondaryName=保留本地 |
| conflict.disk_not_overwritten_before_choice | PASS | disk still document_id=iade-29f6b087a156 (doc B), not local doc C |
| conflict.stale_writer_logged | PASS | conflict log lines=1 |
| conflict.reason_is_stale_writer | PASS | reason=stale-writer; kept_current=True; log={"schema":"nf-workbench-session-conflict/1","at":"2026-12-27T12:56:12.6471673\u002B00:00","reason":"stale-writer","path":"D:\\NinFenz\\.nf-logs\\winui-uia-runs\\conflict-20261227-205609-22408\\workbench-session.json","baseline_sha256":"7b137487309a388838470ab9a4829b22adc925668439c28e88e27cf094da6613","current_sha256":"3b4165f65c81ce01c5faecbf02dbd33c8ece02f8f63072f940dafc650af516d8","kept_current":true} |
| conflict.dialog_closed_after_reload | PASS | dialog title element gone after clicking 重新载入 |
| conflict.reload_status_message | PASS | LeftStatus=已重新载入另一窗口保存的工作台会话 |
| conflict.reload_disk_is_other_window_version | PASS | disk document_id=iade-29f6b087a156; expected doc B iade-29f6b087a156 (local doc C was iade-d5a83d913208) |
| conflict.reload_ui_selected_doc_b | PASS | selected=uia-doc-B.md · iade-29f6b087a156 |
| conflict.second_external_writer_changed_session | PASS | document_id=iade-aa08c8ac8e13 (doc A) |
| conflict.second_dialog_title_appears | PASS | found element name=另一窗口已修改工作台会话 |
| conflict.second_dialog_buttons_present | PASS | primaryId=PrimaryButton found=True; primaryName=重新载入; secondaryName=保留本地 |
| conflict.second_disk_not_overwritten_before_choice | PASS | disk still document_id=iade-aa08c8ac8e13 (doc A), not local doc C |
| conflict.second_stale_writer_logged | PASS | conflict log lines=2 |
| conflict.second_reason_is_stale_writer | PASS | reason=stale-writer; kept_current=True |
| conflict.dialog_closed_after_keep_local | PASS | dialog title element gone after clicking 保留本地 |
| conflict.keep_local_status_message | PASS | LeftStatus=已按你的选择保留本地工作台会话并覆盖磁盘 |
| conflict.keep_local_disk_overwritten_with_local | PASS | disk document_id=iade-d5a83d913208; expected local doc C iade-d5a83d913208 (other writer had doc A iade-aa08c8ac8e13) |
| conflict.keep_local_ui_selected_doc_c | PASS | selected=uia-doc-C.md · iade-d5a83d913208 |
| session.process_alive_at_end | PASS | pid=7788; hasExited=False |
| session.window_closed | PASS | CloseMainWindow=True; exitedGracefully=True |

## Artifacts
- workbench-session-final: D:\NinFenz\.nf-logs\winui-uia-runs\conflict-20261227-205609-22408\workbench-session.json (184 bytes, sha256 0D3FF5DFFD7532111BFBFDDE1FA9FA57B2637DF3EF6C07B786BF17E34E3D7924)
- workbench-session-conflict-log: D:\NinFenz\.nf-logs\winui-uia-runs\conflict-20261227-205609-22408\logs\workbench-session-conflicts.ndjson (814 bytes, sha256 3A795616A168ED2D1E2B85ADB1E014937C4B6931456A4215E03164A47C60B583)

## Notes
- Real NFStudio.App.exe window + UIAutomationClient tree + real ContentDialog buttons (InvokePattern). No mocked dialog.
- Conflict is preset by an external writer of .nf-logs/.../workbench-session.json between the page baseline load and a doc selection. It exercises the same stale-writer CAS path a second window would hit; two real windows were not launched in this run.
- After choosing Reload the disk keeps the other writer version and the UI selects that doc; after choosing KeepLocal the local doc selection is written over the other writer version (verified by reading document_id from disk).
- Requires an unlocked interactive desktop session.
