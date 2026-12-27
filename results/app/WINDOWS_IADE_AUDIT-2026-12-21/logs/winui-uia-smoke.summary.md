# WinUI UIA real-window smoke - generated summary

- result: **PASS** (63 passed / 0 failed / 63 checks)
- started: 2026-12-27T11:09:33Z; finished: 2026-12-27T11:09:53Z
- repo HEAD: adcf6ec06e1794fe018cfe2e9315355735502fdd; branch: v5-meta-capabilities-2026-12-06; dirty paths recorded: 162
- exe: D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe
- exe sha256: AB6164BFACD3AB499C233544035AAAEAC3C86D1C533664BAA110817026C93867
- core dll sha256: F8CEADD1122A7AEBABD12DBD27FEAF16B02F32DD615753E5C1F3C1AFE46C4D1F
- dataRoot: D:\NinFenz\.nf-logs\winui-uia-runs\20261227-190933-18740 (kept=True)
- process: pid=15560; session=1
- window: hwnd=2556134; class=WinUIDesktopWin32WindowClass; ownerPid=15560; isWindow=True; isVisible=True

| check | result | detail |
|---|---|---|
| launch.process_alive | PASS | pid=15560; hasExited=False |
| window.hwnd_created | PASS | hwnd=2556134; childMainWindowTitle=NF Studio |
| window.real_win32_window | PASS | IsWindow=True; IsWindowVisible=True; ownerPid=15560; class=WinUIDesktopWin32WindowClass |
| window.title | PASS | uiaRootName=NF Studio; processMainWindowTitle=NF Studio |
| window.uia_root | PASS | controlType=ControlType.Window; bounds=1280x800; offscreen=False |
| shell.ready | PASS | ActionStatusText present in the UIA tree |
| a11y.shell_context_home | PASS | ShellContextText=主页 |
| a11y.undo_name_has_shortcut | PASS | name=撤销（Ctrl+Z）：编辑槽位 · drafts/doc.json; controlType=ControlType.Hyperlink |
| a11y.redo_name_has_shortcut | PASS | name=重做（Ctrl+Y）· 没有可重做的动作; controlType=ControlType.Hyperlink |
| a11y.nav_toggle_name_has_shortcut | PASS | name=打开导航抽屉（Ctrl+B）；Esc 关闭; controlType=ControlType.Hyperlink |
| a11y.help_link_has_name | PASS | name=help.shell_link_tip; controlType=ControlType.Hyperlink |
| shortcut.undo_hint_visible | PASS | ActionStatusText=可撤销：编辑槽位 · drafts/doc.json |
| shortcut.undo_hint_names_kind_target | PASS | ActionStatusText=可撤销：编辑槽位 · drafts/doc.json |
| shortcut.undo_initial_enabled | PASS | undo=True; redo=False |
| focus.undo_link | PASS | FocusedElement=UndoLink; name=撤销（Ctrl+Z）：编辑槽位 · drafts/doc.json |
| shortcut.ctrl_z_status | PASS | ActionStatusText=已撤销：编辑槽位 · drafts/doc.json（Ctrl+Y 可重做） |
| shortcut.ctrl_z_reverted_target_bytes | PASS | drafts/doc.json read back after Ctrl+Z |
| shortcut.after_undo_button_state | PASS | undo=False; redo=True |
| shortcut.ctrl_y_status | PASS | ActionStatusText=已重做：编辑槽位 · drafts/doc.json |
| shortcut.ctrl_y_reapplied_target_bytes | PASS | drafts/doc.json read back after Ctrl+Y |
| shortcut.after_redo_button_state | PASS | undo=True; redo=False |
| shortcut.ctrl_shift_z_redoes | PASS | ActionStatusText=已重做：编辑槽位 · drafts/doc.json |
| nav.expert_workbench_opens | PASS | ExpertWorkbenchToggle opened the expert navigation overlay |
| a11y.myactions_nav_name | PASS | name=打开我的动作（V6-60）：把已注册 op 组合成命名参数化动作 保存 列出 展示 改版 运行；每步可见可改 op args 是否写；只读步骤直接 写步骤需显式批准与会话授权且有效参数显式 confirm reason 缺则在该步 blocked 不继续；失败定位 step op code message fix 与已完成步 摘要；不写脚本 同层执行; controlType=ControlType.Button |
| nav.page_switched_to_my_actions | PASS | ShellContextText=我的动作 |
| a11y.specbox_name | PASS | name=动作规格 JSON 输入框：{name,description?,params?,steps}；可由查看步骤回填后修改再更新为新版本; controlType=ControlType.Edit |
| input.myactions_dirty_state | PASS | ShellSaveText=未保存的修改 |
| input.confirm_check_toggled | PASS | ConfirmCheck ToggleState=On |
| focus.specbox | PASS | FocusedElement=SpecBox; name=动作规格 JSON 输入框：{name,description?,params?,steps}；可由查看步骤回填后修改再更新为新版本 |
| shortcut.ctrl_z_in_textbox_does_not_undo_shell | PASS | doc unchanged; ActionStatusText=可撤销：编辑槽位 · drafts/doc.json |
| shortcut.ctrl_s_myactions_saved | PASS | ShellSaveText=已保存：read-proof |
| shortcut.ctrl_s_myactions_ran_save_op | PASS | ResultText=保存或更新结果：my-action save action_id=ma_bc27924c685af54a name=read-proof version=1 previous_version= already=false changed=true action_digest=514f0419654df4387e6e8cf5275098ef4c9031b748eb67b4b326ea00b3d24fb1 receipt_digest=6a4ae378b96628fc95ff835cb0e5da448e4db7489529b1a5afe003e2413ac723 saved=my-actions/actions/ma_bc27924c685af54a.json history=[{"action_digest":"514f0419654df4387e6e8cf5275098ef4c9031b748eb67b4b326ea00b3d24fb1","by":"studio","path":"my-actions/versions/ma_bc27924c685af54a/v1.json","updated_at":"2026-12-27T11:09:38Z","version":1}] name=read-proof description=V6-60 fixture：命名参数化只读组合（无脚本，仅注册 op） by=studio created_at=2026-12-27T11:09:38Z updated_at=2026-12-27T11:09:38Z   step id=s1 op=canonical args={"value":{"topic":"{{topic}}"}}   step id=s2 op=canonical args={"value":{"limit":"{{limit}}","topic":"{{topic}}"}}  |
| shortcut.ctrl_s_myactions_shell_state | PASS | ShellSaveText=已保存：read-proof |
| input.myactions_wrote_action_file | PASS | files=1 [ma_bc27924c685af54a.json] |
| nav.page_switched_to_workbench | PASS | ShellContextText=工作台 |
| nav.stale_shell_save_cleared | PASS | ShellSaveText= |
| a11y.workbench_list_names | PASS | DocList name=文档列表 |
| a11y.workbench_blocklist_name | PASS | BlockList name=语义块列表 |
| a11y.block_text_name | PASS | BlockText name=块正文编辑框 |
| focus.block_text | PASS | FocusedElement=BlockText; name=块正文编辑框 |
| shortcut.ctrl_s_workbench_saved | PASS | ShellSaveText=已保存：b_iade-cdf-0 |
| shortcut.ctrl_s_workbench_saved_block | PASS | expected=已保存：b_iade-cdf-0; actual=已保存：b_iade-cdf-0 |
| workbench.block_updated_on_disk | PASS | blockFile=iade-cdfc8293f324.json |
| workbench.status_line_visible | PASS | LeftStatus=已打开：3 块 / 0 标注 |
| nav.expert_workbench_reopens_for_editor | PASS | expert overlay reopened |
| a11y.editor_title_name | PASS | TitleBox name=标题; controlType=ControlType.Edit |
| a11y.editor_body_name | PASS | TextBox name=正文; controlType=ControlType.Edit |
| editor.build_assembled_markdown | PASS | Editor StatusText=装配完成：Markdown 77 字符 |
| nav.expert_workbench_reopens_for_share | PASS | expert overlay reopened (share) |
| a11y.share_copy_name | PASS | CopyButton name=Copy Markdown; controlType=ControlType.Button |
| nav.share_no_stale_save_state | PASS | ShellSaveText= |
| focus.copy_button | PASS | FocusedElement=CopyButton; name=Copy Markdown |
| shortcut.ctrl_s_share_saved_status | PASS | Share StatusText=已保存 D:\NinFenz\.nf-logs\winui-uia-runs\20261227-190933-18740\share\share-20261227-190947.md |
| export.share_md_written | PASS | files=1 |
| export.share_md_contains_assembled_body | PASS | shareFile=share-20261227-190947.md; bytes=81 |
| shortcut.ctrl_s_share_shell_state | PASS | ShellSaveText=已保存：share-20261227-190947.md |
| a11y.goal_save_statement_button | PASS | FromGoalSaveStatementButton name=保存需求陈述修改 |
| orders.proposal_has_no_durable_save_state | PASS | ShellSaveText= |
| shortcut.ctrl_s_orders_goal_save_statement | PASS | FromGoalStatusText=已改写 req:1 的 statement |
| orders.goal_requirement_row_reflects_edit | PASS | row=req:1 · [proposed/observed] · Rewritten requirement for Ctrl+S UIA. |
| orders.proposal_edit_does_not_claim_durable_save | PASS | ShellSaveText= |
| session.process_alive_at_end | PASS | pid=15560; hasExited=False |
| session.window_closed | PASS | CloseMainWindow=True; exitedGracefully=True |

## Artifacts (hash captured before fixture cleanup)
- my-actions-action-json: D:\NinFenz\.nf-logs\winui-uia-runs\20261227-190933-18740\my-actions\actions\ma_bc27924c685af54a.json (801 bytes, sha256 20F9EDABD80C8070D44416FFB9E9B3D1C1E9FB7EE091C72BB996971F52CCEE44)
- iade-blocks-json: D:\NinFenz\.nf-logs\winui-uia-runs\20261227-190933-18740\iade\blocks\iade-cdfc8293f324.json (1074 bytes, sha256 8216C8E1CA942C2F78AED38C984B4EBDB9788F2FB49139103B638EDF36C6A512)
- share-markdown-export: D:\NinFenz\.nf-logs\winui-uia-runs\20261227-190933-18740\share\share-20261227-190947.md (81 bytes, sha256 BC0DED849A7FD43CC644804D6DCB5B9B4EC718D469F6DA2FC25B4D710A009DFF)

## Observations (non-gating)
- HelpLink accessible name is the raw resource key "help.shell_link_tip" (not localized user text) at startup; recorded by UIA, not counted as a journey check failure.

## Limitations
- Real process, real HWND, real UIAutomationClient tree and real foreground keyboard input (SendKeys) - no mocked UI.
- OrdersGoal Ctrl+S is the existing in-memory proposal SaveStatement path: it must NOT claim a durable ShellSaveText save.
- Requires an unlocked interactive desktop session; not runnable on a headless runner without one.
