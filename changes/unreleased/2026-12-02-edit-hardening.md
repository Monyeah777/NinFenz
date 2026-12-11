type: fix
note: 收紧 `nf-edit/1` 两条判据：①`target.doc` 必须等于 `basis.digest`（一条编辑只能基于它改的那份文档，否则是"改 A 却声称基于 B"）；②`actor.kind=ai` 时 `approval.by` 不能是操作者自己（此前只校验非空，AI 可以自己签自己）。两处在 append 与 replay 两侧都生效；新增 2 条用例（含"人签放行"的正例）
surface: app/core
