import SwiftUI
import AppKit
import NFStudioCore

@main
struct NFStudioApp: App {
    @StateObject private var model = StudioModel()

    var body: some Scene {
        WindowGroup("NF Studio", id: "main") {
            ContentView()
                .environmentObject(model)
                .preferredColorScheme(model.themeMode == "Dark" ? .dark : model.themeMode == "Light" ? .light : nil)
                .frame(minWidth: 960, minHeight: 640)
        }
    }
}

struct IadeDocRow: Identifiable { let id: String; let name: String }
struct IadeBlockRow: Identifiable { let id: String; let kind: String; let text: String }
struct IadeAnnotationRow: Identifiable { let id: String; let text: String; let reviewStatus: String }
struct IadeHitRow: Identifiable { let id: String; let documentId: String; let blockId: String; let text: String }

final class StudioModel: ObservableObject {
    @Published var route = "Import"
    @Published var mode = "Expert"
    @Published var path = ""
    @Published var title = "未命名"
    @Published var text = ""
    @Published var message = ""
    @Published var error = ""
    @Published var outDir = ""
    @Published var format = "md"
    @Published var batchIn = ""
    @Published var batchOut = ""
    @Published var batchMessage = ""
    @Published var batchManifest = ""
    @Published var boardIn = ""
    @Published var boardOut = ""
    @Published var boardMessage = ""
    @Published var boardJobs: [JobRecord] = []
    private var boardController: BatchController?
    private let jobStore = JobStore(root: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio").path)
    @Published var batchMaxItems = "100"
    private var batchController: BatchController?
    @Published var iadeSubject = ""
    @Published var iadeOperation = "iade.document.export"
    @Published var iadeActor = "local"
    @Published var iadeMessage = ""
    @Published var iadeDocs: [IadeDocRow] = []
    @Published var iadeBlocks: [IadeBlockRow] = []
    @Published var iadeAnnotations: [IadeAnnotationRow] = []
    @Published var iadeDocId = ""
    @Published var iadeBlockId = ""
    @Published var iadeBlockText = ""
    @Published var iadeAnnotationText = ""
    @Published var iadeEditingAnnotationId = ""
    @Published var iadeSearchQuery = ""
    @Published var iadeHits: [IadeHitRow] = []
    private var iadeSearchOffset = 0
    private var iadeSearchTotal = 0
    private var iadeLastSearch = ""
    @Published var ccosProject = ""
    @Published var ccosTask = "ccos-local-1"
    @Published var ccosCreated = "2026-12-09T00:00:00Z"
    @Published var ccosSeconds = "60"
    @Published var ccosMessage = ""
    @Published var ccosResult = ""
    @Published var ccosReviewer = ""
    @Published var ccosNote = ""
    @Published var agentPath = ""
    @Published var agentMessage = ""
    @Published var aiInstruction = ""
    @Published var aiResult = ""
    @Published var aiMessage = ""
    @Published var aiBase = ""
    @Published var aiModel = ""
    @Published var aiKey = ""
    @Published var aiNetwork = false
    @Published var translateTarget = "English"
    @Published var translateResult = ""
    @Published var translateMessage = ""
    @Published var translateSource = ""
    @Published var translateRtl = false
    @Published var translateGlossary = ""
    @Published var translateSection = 0
    private let translationMemory = TranslationMemory(root: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio").path)
    @Published var mergeLeft = ""
    @Published var mergeRight = ""
    @Published var mergeOut = ""
    @Published var mergeMessage = ""
    @Published var incOld = ""
    @Published var incNew = ""
    @Published var incOut = ""
    @Published var incMessage = ""
    @Published var migrationFrom = "nf-draft/1"
    @Published var migrationTo = "nf-doc/1"
    @Published var migrationDoc = ""
    @Published var migrationPlan = ""
    @Published var migrationMessage = ""
    @Published var validationPath = ""
    @Published var validationMessage = ""
    @Published var backupMessage = ""
    @Published var commandQuery = ""
    @Published var commandHistory: [String] = []
    @Published var commandPlan = ""
    private let workspace = StudioWorkspace()
    var commands: [StudioRoute] { workspace.commands(commandQuery) }
    @Published var coreStatus = "未加载"
    @Published var projects: [ProjectSummary] = []
    @Published var packs: [PackSummary] = []
    @Published var recipes: [RecipeSummary] = []
    @Published var searchQuery = ""
    @Published var perfMessage = ""
    @Published var readerFontSize: Double = 16
    @Published var readerRtl = false
    @Published var editorFontSize: Double = 16
    @Published var editorRtl = false
    @Published var themeMode = "System"
    @Published var exportHistory: [ExportRecord] = []

    private(set) var iadeWorkspace: IadeWorkspaceService?
    private(set) var workbench: ProductionWorkbench?
    private(set) var projectEditor: ProjectEditor?
    private(set) var productionService: ProductionService?
    private(set) var ccosService: CcosService?
    private(set) var validator: ProjectValidator?
    private(set) var agentService: AgentService?
    private(set) var migrationService: MigrationService?
    private(set) var incrementalService: IncrementalService?
    private let projectStore = ProjectStore()
    private let packStore = PackStore()
    private let recipeStore = RecipeStore()
    private let iadeHome = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio")

    init() {
        let env = ProcessInfo.processInfo.environment["NF_CORE_DLL"]
        let bundleDir = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS").path
        let path = [env, bundleDir + "/nf_app_core.dylib", "nf_app_core.dylib"]
            .compactMap { $0 }
            .first { FileManager.default.fileExists(atPath: $0) } ?? "nf_app_core.dylib"
        do {
            let client = try CoreClient(libraryPath: path)
            self.iadeWorkspace = IadeWorkspaceService(core: client, home: iadeHome.path)
            let service = ProductionService(client: client)
            let workbench = ProductionWorkbench(service: service)
            self.workbench = workbench
            self.productionService = service
            self.ccosService = CcosService(client: client)
            self.validator = ProjectValidator(client: client)
            self.agentService = AgentService(client: client)
            self.migrationService = MigrationService(client: client)
            self.incrementalService = IncrementalService(client: client)
            self.projectEditor = ProjectEditor(client: client)
            coreStatus = "core \(client.abiVersion())"
        } catch {
            coreStatus = "core 未加载：\(error.localizedDescription)"
        }
    }

    func refreshProjects() { projects = projectStore.list() }
    func refreshPacks() { packs = packStore.list(); recipes = recipeStore.list() }

    func measureP0() {
        guard let service = productionService else { perfMessage = coreStatus; return }
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("nf-perf-" + UUID().uuidString)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let input = dir.appendingPathComponent("input.md")
        try? ("# Perf\n\n" + String(repeating: "正文 ", count: 200)).write(to: input, atomically: true, encoding: .utf8)
        let start = Date()
        let workbench = ProductionWorkbench(service: service)
        let imported = workbench.importFile(input.path)
        let built = imported && workbench.build()
        let exported = built && workbench.export(to: dir.appendingPathComponent("out").path)
        let ms = Int(Date().timeIntervalSince(start) * 1000)
        perfMessage = "\(imported ? "import ok" : "import fail") · \(built ? "build ok" : "build fail") · \(exported ? "export ok" : "export fail") · \(ms) ms"
    }
    var searchResults: [String] {
        let q = searchQuery.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty else { return [] }
        return projects.filter { $0.title.localizedCaseInsensitiveContains(q) || $0.id.localizedCaseInsensitiveContains(q) }.map { "project · " + $0.title + " · " + $0.id } +
               packs.filter { $0.title.localizedCaseInsensitiveContains(q) || $0.id.localizedCaseInsensitiveContains(q) }.map { "pack · " + $0.title + " · " + $0.id }
    }

    private func iadeFail(_ response: CoreResponse) -> String {
        if let error = response.error { return error.code + ": " + error.message }
        return "IADE core 返回失败"
    }

    func repairIade() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        do {
            let response = try service.repair()
            if !response.ok { iadeMessage = iadeFail(response); return }
            let result = response.result as? [String: Any]
            let rebuilt = result?["rebuilt_blocks"] as? Int ?? 0
            let missing = (result?["missing_objects"] as? [String])?.count ?? 0
            let orphans = (result?["orphan_annotations"] as? [String])?.count ?? 0
            iadeMessage = "修复：重建 \(rebuilt) 块，缺失对象 \(missing)，孤儿标注 \(orphans)"
            refreshIade()
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func refreshIade() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        do {
            let response = try service.list()
            guard response.ok, let result = response.result as? [String: Any] else {
                iadeMessage = iadeFail(response); return
            }
            iadeDocs = (result["documents"] as? [[String: Any]] ?? []).compactMap { row in
                guard let id = row["id"] as? String, let name = row["name"] as? String else { return nil }
                return IadeDocRow(id: id, name: name)
            }
            if let stats = try? service.stats(), stats.ok, let counts = stats.result as? [String: Any] {
                let docs = counts["documents"] as? Int ?? iadeDocs.count
                let blocks = counts["blocks"] as? Int ?? 0
                let annotations = counts["annotations"] as? Int ?? 0
                let candidates = counts["candidates"] as? Int ?? 0
                iadeMessage = "文档 \(docs) · 块 \(blocks) · 标注 \(annotations)（候选 \(candidates)）"
            } else {
                iadeMessage = "文档 \(iadeDocs.count) 篇"
            }
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func openIade(_ id: String) {
        guard let service = iadeWorkspace else { return }
        do {
            let response = try service.open(documentId: id)
            guard response.ok, let result = response.result as? [String: Any] else {
                iadeMessage = iadeFail(response); return
            }
            iadeDocId = id
            iadeBlocks = (result["blocks"] as? [[String: Any]] ?? []).compactMap { row in
                guard let blockId = row["id"] as? String, let kind = row["kind"] as? String, let text = row["text"] as? String else { return nil }
                return IadeBlockRow(id: blockId, kind: kind, text: text)
            }
            iadeAnnotations = (result["annotations"] as? [[String: Any]] ?? []).compactMap { row in
                guard let annotationId = row["id"] as? String, let text = row["text"] as? String else { return nil }
                let status = row["review_status"] as? String ?? "candidate"
                return IadeAnnotationRow(id: annotationId, text: text, reviewStatus: status)
            }
            iadeBlockId = iadeBlocks.first?.id ?? ""
            iadeBlockText = iadeBlocks.first?.text ?? ""
            iadeMessage = "已打开：\(iadeBlocks.count) 块 / \(iadeAnnotations.count) 标注"
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func importIadeSample() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        do {
            let text = """
# IADE 示例

Q3 revenue was 100, growth 10%.

Q1 and Q2 are out of scope.
"""
            let response = try service.importText(name: "iade-sample.md", text: text)
            if !response.ok { iadeMessage = iadeFail(response); return }
            refreshIade()
            if let doc = (response.result as? [String: Any])?["document"] as? [String: Any], let id = doc["id"] as? String {
                openIade(id)
            }
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func importIadeFolder() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let response = try service.importFolder(dir: url.path, recursive: true)
            if !response.ok { iadeMessage = iadeFail(response); return }
            let result = response.result as? [String: Any]
            let imported = result?["imported"] as? Int ?? 0
            let skipped = result?["skipped"] as? Int ?? 0
            let errors = (result?["errors"] as? [[String: Any]])?.count ?? 0
            iadeMessage = "导入文件夹：新增 \(imported)，跳过 \(skipped)，失败 \(errors)"
            refreshIade()
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func importIadeFile() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = []
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        do {
            let response = try service.importFile(path: url.path)
            if !response.ok { iadeMessage = iadeFail(response); return }
            refreshIade()
            if let doc = (response.result as? [String: Any])?["document"] as? [String: Any], let id = doc["id"] as? String {
                openIade(id)
            }
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func saveIadeBlock() {
        guard let service = iadeWorkspace, !iadeDocId.isEmpty, !iadeBlockId.isEmpty else { return }
        do {
            let response = try service.updateBlock(documentId: iadeDocId, blockId: iadeBlockId, text: iadeBlockText)
            if !response.ok { iadeMessage = iadeFail(response); return }
            openIade(iadeDocId)
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func deleteIadeDocument() {
        guard let service = iadeWorkspace, !iadeDocId.isEmpty else { return }
        let alert = NSAlert()
        alert.messageText = "删除文档？"
        alert.informativeText = "文档、块、标注和相关审阅状态会被删除。"
        alert.addButton(withTitle: "删除")
        alert.addButton(withTitle: "取消")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        do {
            let response = try service.deleteDocument(documentId: iadeDocId)
            if !response.ok { iadeMessage = iadeFail(response); return }
            iadeDocs.removeAll { $0.id == iadeDocId }
            iadeBlocks = []
            iadeAnnotations = []
            iadeDocId = ""
            iadeMessage = "文档已删除"
            refreshIade()
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func reviewIadeAnnotation(_ decision: String) {
        guard let service = iadeWorkspace, !iadeEditingAnnotationId.isEmpty else { return }
        do {
            let response = try service.reviewAnnotation(id: iadeEditingAnnotationId, decision: decision)
            if !response.ok { iadeMessage = iadeFail(response); return }
            iadeMessage = decision == "accept" ? "候选已接受" : "候选已拒绝"
            if !iadeDocId.isEmpty { openIade(iadeDocId) }
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func updateIadeAnnotation() {
        guard let service = iadeWorkspace, !iadeEditingAnnotationId.isEmpty else { return }
        let text = iadeAnnotationText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        do {
            let response = try service.updateAnnotation(id: iadeEditingAnnotationId, text: text)
            if !response.ok { iadeMessage = iadeFail(response); return }
            iadeEditingAnnotationId = ""
            iadeAnnotationText = ""
            if !iadeDocId.isEmpty { openIade(iadeDocId) }
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func addIadeAnnotation() {
        guard let service = iadeWorkspace, !iadeDocId.isEmpty, !iadeBlockId.isEmpty else { return }
        let text = iadeAnnotationText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        do {
            let response = try service.annotate(documentId: iadeDocId, blockId: iadeBlockId, text: text)
            if !response.ok { iadeMessage = iadeFail(response); return }
            iadeAnnotationText = ""
            iadeEditingAnnotationId = ""
            openIade(iadeDocId)
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func openIadeHit(_ documentId: String, _ blockId: String) {
        openIade(documentId)
        if let block = iadeBlocks.first(where: { $0.id == blockId }) {
            iadeBlockId = block.id
            iadeBlockText = block.text
        }
    }

    func searchIade() {
        let q = iadeSearchQuery.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return }
        iadeLastSearch = q
        iadeSearchOffset = 0
        loadIadeSearchPage()
    }

    func nextIadeSearchPage() {
        guard !iadeLastSearch.isEmpty, iadeSearchOffset + 50 < iadeSearchTotal else { return }
        iadeSearchOffset += 50
        loadIadeSearchPage()
    }

    private func loadIadeSearchPage() {
        guard let service = iadeWorkspace else { return }
        do {
            let response = try service.search(query: iadeLastSearch, limit: 50, offset: iadeSearchOffset)
            guard response.ok, let result = response.result as? [String: Any] else {
                iadeMessage = iadeFail(response); return
            }
            iadeHits = (result["hits"] as? [[String: Any]] ?? []).compactMap { row in
                guard let documentId = row["document_id"] as? String,
                      let blockId = row["block_id"] as? String,
                      let name = row["name"] as? String,
                      let text = row["text"] as? String else { return nil }
                return IadeHitRow(id: documentId + ":" + blockId, documentId: documentId, blockId: blockId, text: name + " · " + text)
            }
            iadeSearchTotal = result["total"] as? Int ?? iadeHits.count
            iadeMessage = "显示 \(iadeSearchOffset + 1)-\(iadeSearchOffset + iadeHits.count)/\(iadeSearchTotal) 个命中"
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func backupIade() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "iade-backup.zip"
        panel.allowedFileTypes = ["zip"]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let response = try service.backup(outPath: url.path)
            iadeMessage = response.ok ? "备份已写入：" + url.path : iadeFail(response)
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func verifyIadeCatalog() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSOpenPanel()
        panel.allowedFileTypes = ["json"]
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let response = try service.verifyCatalog(catalogPath: url.path)
            iadeMessage = response.ok ? "资产目录校验通过" : iadeFail(response)
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func exportIadeCatalog() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "catalog.json"
        panel.allowedFileTypes = ["json"]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let response = try service.exportCatalog(outPath: url.path)
            iadeMessage = response.ok ? "资产目录已导出：" + url.path : iadeFail(response)
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func importIadeCcosResult() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSOpenPanel()
        panel.allowedFileTypes = ["json"]
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let response = try service.importCcosResult(path: url.path)
            if !response.ok { iadeMessage = iadeFail(response); return }
            let result = response.result as? [String: Any]
            let imported = result?["imported"] as? Int ?? 0
            let candidates = result?["candidates"] as? Int ?? 0
            let conflicts = (result?["conflicts"] as? [[String: Any]])?.count ?? 0
            iadeMessage = "CCOS 结果：候选 \(imported)/\(candidates)，冲突 \(conflicts)；均需人审"
            refreshIade()
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func createIadeCcosTask() {
        guard let service = iadeWorkspace, !iadeDocId.isEmpty else { iadeMessage = "先选择文档"; return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let blocks = iadeBlockId.isEmpty ? nil : [iadeBlockId]
            let response = try service.createCcosTask(documentId: iadeDocId, outDir: url.path, blockIds: blocks)
            if !response.ok { iadeMessage = iadeFail(response); return }
            let path = (response.result as? [String: Any])?["path"] as? String ?? ""
            iadeMessage = "CCOS 任务已导出：" + path
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func createIadeAsset() {
        guard let service = iadeWorkspace, !iadeDocId.isEmpty else { iadeMessage = "先选择文档"; return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let blocks = iadeBlockId.isEmpty ? nil : [iadeBlockId]
            let response = try service.createAsset(documentId: iadeDocId, outDir: url.path, blockIds: blocks)
            if !response.ok { iadeMessage = iadeFail(response); return }
            let path = (response.result as? [String: Any])?["path"] as? String ?? ""
            iadeMessage = "资产已导出：" + path
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func verifyIadeAsset() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSOpenPanel()
        panel.allowedFileTypes = ["json"]
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let response = try service.verifyAsset(manifestPath: url.path)
            iadeMessage = response.ok ? "资产校验通过" : iadeFail(response)
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func exportIadeAnnotations() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "iade-annotations.csv"
        panel.allowedFileTypes = ["csv"]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let response = try service.exportAnnotations(outPath: url.path, documentId: iadeDocId.isEmpty ? nil : iadeDocId)
            if response.ok {
                iadeMessage = "标注已导出：" + url.path
            } else {
                iadeMessage = iadeFail(response)
            }
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func exportIadeSync() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "iade-sync.json"
        panel.allowedFileTypes = ["json"]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let response = try service.exportSync(outPath: url.path)
            iadeMessage = response.ok ? "同步包已写入：" + url.path : iadeFail(response)
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func importIadeSync() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSOpenPanel()
        panel.allowedFileTypes = ["json"]
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            var response = try service.importSync(path: url.path)
            if !response.ok { iadeMessage = iadeFail(response); return }
            var result = response.result as? [String: Any]
            let conflicts = (result?["conflicts"] as? [[String: Any]])?.count ?? 0
            if conflicts > 0 {
                let alert = NSAlert()
                alert.messageText = "同步冲突"
                alert.informativeText = "有 \(conflicts) 篇文档正文摘要不同。默认保留本地；是否覆盖本地？"
                alert.addButton(withTitle: "保留本地")
                alert.addButton(withTitle: "覆盖冲突")
                if alert.runModal() == .alertSecondButtonReturn {
                    response = try service.importSync(path: url.path, conflict: "overwrite")
                    if !response.ok { iadeMessage = iadeFail(response); return }
                    result = response.result as? [String: Any]
                }
            }
            let imported = result?["imported"] as? Int ?? 0
            let skipped = result?["skipped"] as? Int ?? 0
            let overwritten = result?["overwritten"] as? Int ?? 0
            iadeMessage = "同步导入：新增 \(imported)，跳过 \(skipped)，覆盖 \(overwritten)，冲突 \(conflicts)"
            refreshIade()
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func restoreIade() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        let panel = NSOpenPanel()
        panel.allowedFileTypes = ["zip"]
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        let alert = NSAlert()
        alert.messageText = "恢复 IADE 备份？"
        alert.informativeText = "当前 IADE 工作区会被备份内容替换。"
        alert.addButton(withTitle: "恢复")
        alert.addButton(withTitle: "取消")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        do {
            let response = try service.restore(archive: url.path)
            iadeMessage = response.ok ? "已恢复：" + url.path : iadeFail(response)
            if response.ok { refreshIade() }
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func createIade() {
        guard let service = iadeWorkspace else { iadeMessage = coreStatus; return }
        do {
            let response = try service.createReceipt(
                subjectDigest: iadeSubject,
                operation: iadeOperation,
                actor: iadeActor
            )
            if !response.ok { iadeMessage = iadeFail(response); return }
            let path = (response.result as? [String: Any])?["path"] as? String ?? ""
            iadeMessage = path.isEmpty ? "已生成回执" : "已生成回执 " + path
        } catch {
            iadeMessage = error.localizedDescription
        }
    }

    func runBatch() {
        guard let service = productionService else { batchMessage = coreStatus; return }
        let files = (try? FileManager.default.contentsOfDirectory(atPath: batchIn))?.sorted().compactMap { name -> String? in
            let ext = URL(fileURLWithPath: name).pathExtension.lowercased()
            guard ["md", "txt", "json"].contains(ext) else { return nil }
            return URL(fileURLWithPath: batchIn).appendingPathComponent(name).path
        } ?? []
        let controller = BatchController()
        batchController = controller
        let maxItems = Int(batchMaxItems) ?? 100
        Task {
            do {
                let result = try BatchJobService(production: service).run(files: files, outDir: batchOut, controller: controller, maxItems: maxItems)
                self.batchManifest = result.manifestPath
                self.batchMessage = "\(result.results.filter(\.ok).count)/\(result.results.count) ok；manifest \(result.manifestPath)"
            } catch {
                self.batchMessage = error.localizedDescription
            }
        }
    }

    func pauseBatch() { batchController?.pause() }
    func resumeBatch() { batchController?.resume() }
    func cancelBatch() { batchController?.cancel() }

    func replayBatch() {
        guard let service = productionService, !batchManifest.isEmpty else { return }
        Task {
            do {
                let result = try BatchJobService(production: service).replay(manifestPath: batchManifest, outDir: batchOut + "/replay")
                self.batchMessage = "重放 \(result.results.count) 项"
            } catch { self.batchMessage = error.localizedDescription }
        }
    }



    func refreshJobs() { boardJobs = jobStore.list() }

    func runBoardJob() {
        guard let production = productionService else { boardMessage = coreStatus; return }
        let files = (try? FileManager.default.contentsOfDirectory(atPath: boardIn))?.sorted().compactMap { name -> String? in
            let ext = URL(fileURLWithPath: name).pathExtension.lowercased()
            guard ["md", "txt", "json"].contains(ext) else { return nil }
            return URL(fileURLWithPath: boardIn).appendingPathComponent(name).path
        } ?? []
        guard !files.isEmpty else { boardMessage = "输入文件夹没有 md/txt/json。"; return }
        let controller = BatchController(); boardController = controller
        let job = JobRecord(title: "Batch " + String(Int(Date().timeIntervalSince1970)), outDir: boardOut, files: files)
        Task {
            let result = BoardJobService(batch: BatchJobService(production: production), store: jobStore).run(job, controller: controller)
            self.boardMessage = result.status + " · " + result.manifest
            self.refreshJobs()
        }
    }

    func replayBoard(_ job: JobRecord) {
        guard let production = productionService else { return }
        let controller = BatchController()
        Task {
            let result = BoardJobService(batch: BatchJobService(production: production), store: jobStore).replay(job, controller: controller)
            self.boardMessage = "回放 " + result.status
            self.refreshJobs()
        }
    }

    func pauseBoard() { boardController?.pause() }
    func resumeBoard() { boardController?.resume() }

    func buildCcos() {
        guard let ccosService else { ccosMessage = coreStatus; return }
        guard let seconds = Int(ccosSeconds), seconds > 0 else { ccosMessage = "max_seconds 非法"; return }
        do {
            let response = try ccosService.buildTask(projectPath: ccosProject, taskId: ccosTask, createdAt: ccosCreated, maxSeconds: seconds)
            ccosMessage = response.ok ? "已生成 CCOS 任务" : (response.error?.message ?? "失败")
        } catch {
            ccosMessage = error.localizedDescription
        }
    }

    func importCcosResult() {
        guard let ccosService else { ccosMessage = coreStatus; return }
        do {
            let response = try ccosService.importResult(taskPath: ccosTaskPath, resultPath: ccosResult)
            ccosMessage = response.ok ? "结果校验通过（未执行 agent）" : (response.error?.message ?? "失败")
        } catch {
            ccosMessage = error.localizedDescription
        }
    }

    func reviewCcosResult(_ approve: Bool) {
        guard let ccosService else { ccosMessage = coreStatus; return }
        do {
            let response = try ccosService.reviewResult(taskPath: ccosTaskPath, resultPath: ccosResult, approve: approve, reviewer: ccosReviewer, note: ccosNote)
            ccosMessage = response.ok ? (approve ? "结果已通过并写回" : "结果已驳回并写回") : (response.error?.message ?? "失败")
        } catch {
            ccosMessage = error.localizedDescription
        }
    }

    private var ccosTaskPath: String {
        URL(fileURLWithPath: ccosProject).deletingLastPathComponent()
            .appendingPathComponent("ccos/tasks/" + ccosTask + ".json").path
    }

    func createBackup() {
        do {
            let home = FileManager.default.homeDirectoryForCurrentUser
            let path = try BackupService().create(root: home.appendingPathComponent("NFStudio").path)
            backupMessage = "已备份：" + path
        } catch {
            backupMessage = "备份失败：" + error.localizedDescription
        }
    }

    func validateProject() {
        guard let validator else { validationMessage = coreStatus; return }
        do {
            let response = try validator.validate(path: validationPath)
            validationMessage = response.ok ? "校验通过" : (response.error?.message ?? "失败")
        } catch {
            validationMessage = error.localizedDescription
        }
    }

    func checkAgentPlan() {
        guard let agentService else { agentMessage = coreStatus; return }
        do {
            let response = try agentService.checkPlan(path: agentPath)
            agentMessage = response.ok ? "计划校验通过" : (response.error?.message ?? "失败")
        } catch {
            agentMessage = error.localizedDescription
        }
    }

    func mergeMarkdown() {
        do {
            let left = try String(contentsOfFile: mergeLeft, encoding: .utf8)
            let right = try String(contentsOfFile: mergeRight, encoding: .utf8)
            try MergeService().merge(left: left, right: right).write(toFile: mergeOut, atomically: true, encoding: .utf8)
            mergeMessage = "已合并到 " + mergeOut
        } catch {
            mergeMessage = "合并失败：" + error.localizedDescription
        }
    }

    func compareIncremental() {
        guard let incrementalService else { incMessage = coreStatus; return }
        do {
            let response = try incrementalService.compare(oldGraphPath: incOld, newGraphPath: incNew, outDir: incOut)
            incMessage = response.ok ? (response.result.map { String(describing: $0) } ?? "ok") : (response.error?.message ?? "失败")
        } catch {
            incMessage = error.localizedDescription
        }
    }

    func generateAI() async {
        let config = AiProviderConfig()
        config.baseUrl = aiBase
        config.model = aiModel
        config.apiKey = aiKey
        config.networkEnabled = aiNetwork
        let provider: AiProviding = config.isConfigured ? OpenAiCompatibleProvider(config: config) : OfflineAiProvider()
        let context = String((workbench?.text ?? "").prefix(6000))
        let prompt = "标题：\(workbench?.title ?? "")\n\n正文：\n\(context)\n\n指令：\(aiInstruction)"
        let result = await provider.complete(system: "你是写作助手；只返回建议文本，不执行工具。", prompt: prompt)
        aiResult = result.text
        aiMessage = result.ok ? "已生成建议（未自动写入正文）" : result.error
    }

    func executeAgentPlan() {
        guard let agentService else { agentMessage = coreStatus; return }
        do {
            let response = try agentService.executePlan(path: agentPath)
            agentMessage = response.ok ? "只读执行完成" : (response.error?.message ?? "失败")
        } catch {
            agentMessage = error.localizedDescription
        }
    }

    func translateBody() async {
        let config = AiProviderConfig()
        config.baseUrl = aiBase
        config.model = aiModel
        config.apiKey = aiKey
        config.networkEnabled = aiNetwork
        guard config.isConfigured else { translateMessage = "未配置 AI/联网；离线模式不翻译。"; return }
        translateSource = workbench?.text ?? ""
        if let hit = translationMemory.lookup(translateSource, language: translateTarget) {
            translateResult = hit; translateMessage = "命中翻译记忆"; return
        }
        let result = await TranslationService(provider: OpenAiCompatibleProvider(config: config))
            .translate(text: translateSource, targetLanguage: translateTarget)
        translateResult = result.text
        if result.ok { translationMemory.remember(translateSource, target: result.text, language: translateTarget) }
        translateMessage = result.ok ? "已生成译文；已写翻译记忆" : result.error
    }

    func resolveCommandNL(_ query: String) -> String? {
        let text = query.lowercased()
        let phrases: [(String, String)] = [("导入", "Import"), ("import", "Import"), ("编辑", "Editor"), ("editor", "Editor"), ("阅读", "Reader"), ("reader", "Reader"), ("导出", "Export"), ("export", "Export"), ("搜索", "Search"), ("search", "Search"), ("设置", "Settings"), ("settings", "Settings"), ("批量", "Batch"), ("batch", "Batch")]
        return phrases.first { text.contains($0.0) }?.1
    }

    func recordCommand(_ id: String) {
        commandHistory.removeAll { $0 == id }
        commandHistory.insert(id, at: 0)
        if commandHistory.count > 20 { commandHistory.removeLast() }
    }

    func translateBlock() async {
        let config = AiProviderConfig(); config.baseUrl = aiBase; config.model = aiModel; config.apiKey = aiKey; config.networkEnabled = aiNetwork
        guard config.isConfigured else { translateMessage = "未配置 AI/联网；离线不翻译。"; return }
        let sections = BatchTranslationService.splitSections(workbench?.text ?? "")
        guard sections.indices.contains(translateSection) else { translateMessage = "没有可用章节"; return }
        translateSource = sections[translateSection]
        if let hit = translationMemory.lookup(translateSource, language: translateTarget) { translateResult = hit; translateMessage = "命中翻译记忆"; return }
        let result = await TranslationService(provider: OpenAiCompatibleProvider(config: config)).translate(text: translateSource, targetLanguage: translateTarget + Glossary.prompt(translateGlossary))
        translateResult = result.text
        if result.ok { translationMemory.remember(translateSource, target: result.text, language: translateTarget) }
        translateMessage = result.ok ? "已翻译所选块" : result.error
    }

    func importFile() {
        guard let workbench else { error = coreStatus; return }
        let ok = workbench.importFile(path)
        if ok {
            title = workbench.title
            text = workbench.text
            message = workbench.message
            error = ""
        } else {
            error = workbench.error
        }
    }

    func build() {
        guard let workbench else { error = coreStatus; return }
        workbench.setTitle(title)
        workbench.setText(text)
        let ok = workbench.build()
        message = ok ? workbench.message : ""
        error = ok ? "" : workbench.error
        let history = ExportHistory(root: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio").path)
        history.record(ExportRecord(outDir: outDir, format: format, status: ok ? "ok" : "failed", message: message, at: ISO8601DateFormatter().string(from: Date())))
        exportHistory = history.list()
    }

    func exportAll() {
        guard let workbench else { error = coreStatus; return }
        var ok = 0
        for format in ["md", "docx", "zip", "json"] where workbench.export(to: outDir, format: format) { ok += 1 }
        message = "已导出 \(ok)/4 种格式"
        error = ok == 4 ? "" : "部分格式失败"
        let history = ExportHistory(root: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio").path)
        for format in ["md", "docx", "zip", "json"] { history.record(ExportRecord(outDir: outDir, format: format, status: ok == 4 ? "ok" : "partial", message: message, at: ISO8601DateFormatter().string(from: Date()))) }
        exportHistory = history.list()
    }

    func export() {
        guard let workbench else { error = coreStatus; return }
        let ok = workbench.export(to: outDir, format: format)
        message = ok ? workbench.message : ""
        error = ok ? "" : workbench.error
        let history = ExportHistory(root: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio").path)
        history.record(ExportRecord(outDir: outDir, format: format, status: ok ? "ok" : "failed", message: message, at: ISO8601DateFormatter().string(from: Date())))
        exportHistory = history.list()
    }
}

struct ContentView: View {
    @EnvironmentObject private var model: StudioModel
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        NavigationSplitView {
            VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 8) {
                Picker("模式", selection: $model.mode) {
                    Text("Quick").tag("Quick")
                    Text("Studio").tag("Studio")
                    Text("Expert").tag("Expert")
                }.pickerStyle(.menu).padding(.horizontal)
                Text("\(model.mode) · \(model.coreStatus)").font(.caption).foregroundStyle(.secondary).padding(.horizontal)
            }
            List(selection: $model.route) {
                Label("Library", systemImage: "books.vertical").tag("Library")
                Label("Import", systemImage: "square.and.arrow.down").tag("Import")
                Label("Editor", systemImage: "square.and.pencil").tag("Editor")
                Label("Reader", systemImage: "book").tag("Reader")
                Label("Export", systemImage: "square.and.arrow.up").tag("Export")
                Label("Settings", systemImage: "gearshape").tag("Settings")
                if model.mode != "Quick" {
                    Label("Board", systemImage: "rectangle.grid.2x2").tag("Board")
                    Label("Perf", systemImage: "speedometer").tag("Perf")
                    Label("Search", systemImage: "magnifyingglass").tag("Search")
                    Label("Recipes", systemImage: "list.bullet.rectangle").tag("Recipes")
                    Label("Packs", systemImage: "shippingbox").tag("Packs")
                    Label("Batch", systemImage: "square.stack.3d.up").tag("Batch")
                    Label("Outline", systemImage: "list.bullet.indent").tag("Outline")
                    Label("Blocks", systemImage: "square.grid.2x2").tag("Blocks")
                    Label("Validation", systemImage: "checkmark.seal").tag("Validation")
                Label("Style", systemImage: "paintpalette").tag("Style")
                Label("Security", systemImage: "lock.shield").tag("Security")
                    Label("Commands", systemImage: "command").tag("Commands")
                    Label("Share", systemImage: "square.and.arrow.up").tag("Share")
                    Label("Backup", systemImage: "externaldrive").tag("Backup")
                Label("Portable", systemImage: "shippingbox.and.arrow.backward").tag("Portable")
                Label("Migration", systemImage: "arrow.triangle.branch").tag("Migration")
                Label("Delivery", systemImage: "shippingbox").tag("Delivery")
                }
                if model.mode == "Expert" {
                    Label("IADE", systemImage: "signature").tag("IADE")
                    Label("CCOS", systemImage: "wand.and.stars").tag("CCOS")
                    Label("Merge", systemImage: "arrow.triangle.merge").tag("Merge")
                    Label("Incremental", systemImage: "arrow.triangle.2.circlepath").tag("Incremental")
                    Label("AI", systemImage: "sparkles").tag("AI")
                    Label("Translate", systemImage: "character.book.closed").tag("Translate")
                    Label("Agent", systemImage: "cpu").tag("Agent")
                }
            }
            }
            .navigationTitle("NF Studio")
            .toolbar {
                Button("New Window") { openWindow(id: "main") }
                Button("Commands") { model.route = "Commands" }.keyboardShortcut("k", modifiers: .command)
            }
        } detail: {
            switch model.route {
            case "Library": LibraryView()
            case "Board": BoardView()
            case "Perf": PerformanceView()
            case "Search": SearchView()
            case "Recipes": RecipesView()
            case "Packs": PacksView()
            case "Batch": BatchView()
            case "IADE": IadeView()
            case "CCOS": CcosView()
            case "Merge": MergeView()
            case "Incremental": IncrementalView()
            case "AI": AiView()
            case "Translate": TranslateView()
            case "Agent": AgentView()
            case "Editor": EditorView()
            case "Reader": ReaderView()
            case "Outline": OutlineView()
            case "Blocks": BlocksView()
            case "Validation": ValidationView()
            case "Style": StyleView()
            case "Security": SecurityView()
            case "Export": ExportView()
            case "Commands": CommandPaletteView()
            case "Share": ShareView()
            case "Backup": BackupView()
            case "Portable": PortableView()
            case "Migration": MigrationView()
            case "Delivery": DeliveryView()
            case "Settings": SettingsView()
            default: ImportView()
            }
        }
    }
}

struct LibraryView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        List(model.projects) { project in
            NavigationLink(project.title) {
                ProjectDetailView(project: project)
            }
        }
        .padding()
        .navigationTitle("Library")
        .onAppear { model.refreshProjects() }
    }
}

struct ProjectDetailView: View {
    let project: ProjectSummary
    @EnvironmentObject private var model: StudioModel
    @State private var reviewer = ""
    @State private var note = ""
    @State private var message = ""

    var body: some View {
        Form {
            Section("Project") {
                Text(project.title).font(.headline)
                Text(project.id).foregroundStyle(.secondary)
                Text(project.status)
            }
            Section("Refs") {
                ForEach(Array(ProjectStore().refs(path: project.path).enumerated()), id: \.offset) { _, ref in
                    Text(ref.slot + " · " + ref.id + " · " + ref.version)
                }
            }
            Section("Assets") {
                ForEach(Array(ProjectStore().assets(path: project.path).enumerated()), id: \.offset) { _, asset in
                    Text(asset.name + " · \(asset.bytes) B")
                }
            }
            Section("History") {
                ForEach(Array(ProjectStore().history(path: project.path).enumerated()), id: \.offset) { _, entry in
                    Text(entry.op + " · " + entry.at + " · " + String(entry.digest.prefix(12)))
                }
            }
            Section("Review") {
                TextField("评审人", text: $reviewer)
                TextField("评审意见", text: $note)
                HStack {
                    Button("Approve") { review(true) }
                    Button("Reject") { review(false) }
                }
                if !message.isEmpty { Text(message).foregroundStyle(.secondary) }
            }
        }
        .padding()
        .navigationTitle("Project")
    }

    private func review(_ approve: Bool) {
        guard let editor = model.projectEditor else { message = "core 未加载"; return }
        do {
            let response = try editor.review(path: project.path, approve: approve, reviewer: reviewer, note: note)
            message = response.ok ? (approve ? "已通过并写回" : "已驳回并写回") : (response.error?.message ?? "失败")
        } catch {
            message = error.localizedDescription
        }
    }
}

struct BoardView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("\(model.projects.count) 个项目 · \(model.packs.count) 个 Pack").font(.title2)
            TextField("输入文件夹", text: $model.boardIn)
            TextField("输出文件夹", text: $model.boardOut)
            HStack {
                Button("Queue job") { model.runBoardJob() }
                Button("Pause") { model.pauseBoard() }
                Button("Resume") { model.resumeBoard() }
            }
            if !model.boardMessage.isEmpty { Text(model.boardMessage) }
            List(model.boardJobs) { job in
                VStack(alignment: .leading) {
                    HStack {
                        Text(job.title + " · " + job.status)
                        Button("Replay") { model.replayBoard(job) }
                    }
                    ForEach(job.events.suffix(3), id: \.message) { Text($0.at + " " + $0.status + " " + $0.message).font(.caption) }
                }
            }
        }
        .padding()
        .navigationTitle("Board")
        .onAppear { model.refreshProjects(); model.refreshPacks(); model.refreshJobs() }
    }
}

struct PerformanceView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("本机 P0 导入→装配→导出计时；不是基准承诺。").foregroundStyle(.secondary)
            Button("Measure P0") { model.measureP0() }
            if !model.perfMessage.isEmpty { Text(model.perfMessage) }
        }
        .padding()
        .navigationTitle("Perf")
    }
}

struct SearchView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            TextField("项目 / Pack", text: $model.searchQuery)
            List(model.searchResults, id: \.self) { Text($0) }
            Text(model.searchResults.count == 0 ? "输入关键词；本机搜索。" : "\(model.searchResults.count) 条结果")
                .foregroundStyle(.secondary)
        }
        .padding()
        .navigationTitle("Search")
        .onAppear { model.refreshProjects(); model.refreshPacks() }
    }
}

struct RecipesView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        List(model.recipes) { recipe in
            VStack(alignment: .leading) {
                Text(recipe.title).font(.headline)
                Text(recipe.version + " · " + recipe.id).foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("Recipes")
        .onAppear { model.refreshPacks() }
    }
}

struct PacksView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        List(model.packs) { pack in
            VStack(alignment: .leading) {
                Text(pack.title).font(.headline)
                Text(pack.version + " · " + pack.id).foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("Packs")
        .onAppear { model.refreshPacks() }
    }
}

struct BatchView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Batch") {
                TextField("输入文件夹", text: $model.batchIn)
                TextField("输出文件夹", text: $model.batchOut)
                TextField("最多处理项", text: $model.batchMaxItems)
                HStack {
                    Button("Run") { model.runBatch() }
                    Button("Pause") { model.pauseBatch() }
                    Button("Resume") { model.resumeBatch() }
                    Button("Cancel") { model.cancelBatch() }
                }
                TextField("Manifest", text: $model.batchManifest)
                Button("Replay manifest") { model.replayBatch() }
                if !model.batchMessage.isEmpty { Text(model.batchMessage) }
            }
        }
        .padding()
        .navigationTitle("Batch")
    }
}

struct IadeView: View {
    @EnvironmentObject private var model: StudioModel

    var body: some View {
        Form {
            Section("IADE 资料库（共享 Rust core）") {
                HStack {
                    Button("Import file…") { model.importIadeFile() }
                    Button("Import folder…") { model.importIadeFolder() }
                    Button("载入示例") { model.importIadeSample() }
                    Button("刷新") { model.refreshIade() }
                    Button("修复工作区") { model.repairIade() }
                    Button("备份…") { model.backupIade() }
                    Button("恢复…") { model.restoreIade() }
                    Button("导出同步…") { model.exportIadeSync() }
                    Button("导入同步…") { model.importIadeSync() }
                    Button("导出标注…") { model.exportIadeAnnotations() }
                    Button("导出资产…") { model.createIadeAsset() }
                    Button("校验资产…") { model.verifyIadeAsset() }
                    Button("导出 CCOS 任务…") { model.createIadeCcosTask() }
                    Button("导入 CCOS 结果…") { model.importIadeCcosResult() }
                    Button("导出资产目录…") { model.exportIadeCatalog() }
                    Button("校验资产目录…") { model.verifyIadeCatalog() }
                }
                if !model.iadeMessage.isEmpty { Text(model.iadeMessage).foregroundStyle(.secondary) }
            }
            Section("文档") {
                if model.iadeDocs.isEmpty { Text("尚无文档").foregroundStyle(.secondary) }
                ForEach(model.iadeDocs) { doc in
                    Button(doc.name + " · " + doc.id) { model.openIade(doc.id) }
                }
                Button("删除当前文档") { model.deleteIadeDocument() }
            }
            Section("语义块") {
                ForEach(model.iadeBlocks) { block in
                    Button("[" + block.kind + "] " + block.text) {
                        model.iadeBlockId = block.id
                        model.iadeBlockText = block.text
                    }
                }
                TextEditor(text: $model.iadeBlockText)
                    .frame(minHeight: 120)
                HStack {
                    Button("保存块") { model.saveIadeBlock() }
                    Text(model.iadeBlockId).foregroundStyle(.secondary)
                }
            }
            Section("标注") {
                TextField("证据/待核", text: $model.iadeAnnotationText)
                HStack {
                    Button("添加标注") { model.addIadeAnnotation() }
                    Button("更新选中标注") { model.updateIadeAnnotation() }
                    Button("接受候选") { model.reviewIadeAnnotation("accept") }
                    Button("拒绝候选") { model.reviewIadeAnnotation("reject") }
                }
                ForEach(model.iadeAnnotations) { annotation in
                    Button(annotation.reviewStatus + " · " + annotation.text) {
                        model.iadeEditingAnnotationId = annotation.id
                        model.iadeAnnotationText = annotation.text
                    }
                }
            }
            Section("搜索") {
                HStack {
                    TextField("搜索块", text: $model.iadeSearchQuery)
                    Button("搜索") { model.searchIade() }
                    Button("下一页") { model.nextIadeSearchPage() }
                }
                ForEach(model.iadeHits) { hit in
                    Button(hit.text) { model.openIadeHit(hit.documentId, hit.blockId) }
                        .font(.caption)
                }
            }
            Section("IADE Receipt") {
                TextField("subject_digest (64 hex)", text: $model.iadeSubject)
                TextField("operation", text: $model.iadeOperation)
                TextField("actor", text: $model.iadeActor)
                Button("Create receipt") { model.createIade() }.accessibilityLabel("Create IADE receipt")
                if !model.iadeMessage.isEmpty { Text(model.iadeMessage).foregroundStyle(.secondary) }
            }
        }
        .padding()
        .navigationTitle("IADE")
        .onAppear { model.refreshIade() }
    }
}

struct CcosView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("CCOS task") {
                TextField("项目 JSON 路径", text: $model.ccosProject)
                TextField("task_id", text: $model.ccosTask)
                TextField("created_at", text: $model.ccosCreated)
                TextField("max_seconds", text: $model.ccosSeconds)
                Button("Build task") { model.buildCcos() }
                TextField("结果 JSON 路径", text: $model.ccosResult)
                HStack {
                    Button("校验结果") { model.importCcosResult() }
                    Button("Approve") { model.reviewCcosResult(true) }
                    Button("Reject") { model.reviewCcosResult(false) }
                }
                TextField("reviewer", text: $model.ccosReviewer)
                TextField("note", text: $model.ccosNote)
                if !model.ccosMessage.isEmpty { Text(model.ccosMessage) }
            }
        }
        .padding()
        .navigationTitle("CCOS")
    }
}

struct AgentView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Agent plan check") {
                TextField("计划 JSON 路径", text: $model.agentPath)
                HStack {
                    Button("Check plan") { model.checkAgentPlan() }
                    Button("Execute read-only") { model.executeAgentPlan() }
                }
                if !model.agentMessage.isEmpty { Text(model.agentMessage) }
                Text("只校验，不执行 agent。").foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("Agent")
    }
}

struct MergeView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Merge") {
                TextField("左侧 Markdown 路径", text: $model.mergeLeft)
                TextField("右侧 Markdown 路径", text: $model.mergeRight)
                TextField("输出路径", text: $model.mergeOut)
                Button("Merge") { model.mergeMarkdown() }
                if !model.mergeMessage.isEmpty { Text(model.mergeMessage) }
                Text("冲突写标准标记；不自动裁决。").foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("Merge")
    }
}

struct IncrementalView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Incremental") {
                TextField("旧 graph JSON", text: $model.incOld)
                TextField("新 graph JSON", text: $model.incNew)
                TextField("产物目录（可选）", text: $model.incOut)
                Button("Compare") { model.compareIncremental() }
                if !model.incMessage.isEmpty { Text(model.incMessage).textSelection(.enabled) }
            }
        }
        .padding()
        .navigationTitle("Incremental")
    }
}

struct AiView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Inline AI (optional)") {
                TextField("指令", text: $model.aiInstruction)
                HStack {
                    Button("Generate") { Task { await model.generateAI() } }
                    Button("Apply to editor") {
                        guard !model.aiResult.isEmpty else { return }
                        model.text += "\n\n" + model.aiResult
                    }
                }
                if !model.aiMessage.isEmpty { Text(model.aiMessage) }
                Text(model.aiResult).textSelection(.enabled)
                Text("默认离线；只有 Settings 开启网络并点击 Generate 才请求。").foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("AI")
    }
}

struct TranslateView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Translate (optional)") {
                Picker("目标语言", selection: $model.translateTarget) {
                    Text("English").tag("English")
                    Text("中文").tag("中文")
                    Text("日本語").tag("日本語")
                }
                Button("Translate current body") { Task { await model.translateBody() } }
                TextField("术语表（term=译名）", text: $model.translateGlossary)
                Picker("块", selection: $model.translateSection) {
                    ForEach(Array(BatchTranslationService.splitSections(model.text).enumerated()), id: \.offset) { index, section in
                        Text(section.components(separatedBy: "\n").first ?? "块").tag(index)
                    }
                }
                Button("Translate selected block") { Task { await model.translateBlock() } }
                Button("Batch translate sections") {
                    Task {
                        let config = AiProviderConfig(); config.baseUrl = model.aiBase; config.model = model.aiModel; config.apiKey = model.aiKey; config.networkEnabled = model.aiNetwork
                        guard config.isConfigured else { model.translateMessage = "未配置 AI/联网；离线不批量翻译。"; return }
                        let r = await BatchTranslationService(provider: OpenAiCompatibleProvider(config: config)).translate(markdown: model.text, target: model.translateTarget, glossary: model.translateGlossary)
                        model.translateResult = r.text; model.translateMessage = r.ok ? "已翻译 \(r.sections.count) 节" : r.error
                    }
                }
                if !model.translateMessage.isEmpty { Text(model.translateMessage) }
                HStack(alignment: .top) {
                    Text(model.translateSource).frame(maxWidth: .infinity, alignment: .leading)
                    Text(model.translateResult).frame(maxWidth: .infinity, alignment: .leading).environment(\.layoutDirection, model.translateRtl ? .rightToLeft : .leftToRight)
                }
                Toggle("RTL", isOn: $model.translateRtl)
                Button("Bilingual check") {
                    let report = BilingualAligner().analyze(source: model.translateSource, target: model.translateResult, glossary: model.translateGlossary)
                    model.translateMessage = "对齐 \(report.pairs.count) 段 · 风格偏差 \(String(format: "%.2f", report.styleDelta))" + (report.glossaryIssues.isEmpty ? " · 术语通过" : " · " + report.glossaryIssues.joined(separator: "；"))
                }
                Text("默认离线；只有配置 API 并开启网络才发送正文。").foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("Translate")
    }
}

struct ImportView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Import") {
                TextField("本地文件路径", text: $model.path)
                Button("Import") { model.importFile() }
                if !model.message.isEmpty { Text(model.message).foregroundStyle(.secondary) }
                if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
            }
        }
        .padding()
        .navigationTitle("Import")
    }
}

struct EditorView: View {
    @EnvironmentObject private var model: StudioModel
    private func insert(_ kind: String) { model.text = MarkdownBlocks.insert(model.text, kind: kind) }
    @State private var find = ""
    @State private var replace = ""
    @State private var replaceStatus = ""
    @State private var useRegex = false
    @State private var headingLevel = 0
    @State private var previews: [FindPreview] = []
    @State private var selectedLine: Int?
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            TextField("标题", text: $model.title)
            HStack {
                Button("H1") { insert("h1") }.keyboardShortcut("1", modifiers: .command)
                Button("H2") { insert("h2") }.keyboardShortcut("2", modifiers: .command)
                Button("List") { insert("list") }.keyboardShortcut("l", modifiers: .command)
                Button("Quote") { insert("quote") }.keyboardShortcut("q", modifiers: .command)
                Button("Code") { insert("code") }.keyboardShortcut("0", modifiers: .command)
                Button("A200") { model.editorFontSize = model.editorFontSize >= 32 ? 16 : 32 }
                Button("RTL") { model.editorRtl.toggle() }
            }
            TextEditor(text: $model.text)
                .accessibilityLabel("正文编辑器")
                .font(.system(size: model.editorFontSize))
                .environment(\.layoutDirection, model.editorRtl ? .rightToLeft : .leftToRight).frame(minHeight: 300)
            HStack {
                TextField("查找 / h1 / regex:", text: $find)
                TextField("替换为", text: $replace)
                Toggle("正则", isOn: $useRegex)
                Picker("标题级", selection: $headingLevel) {
                    Text("不限").tag(0)
                    Text("H1").tag(1)
                    Text("H2").tag(2)
                    Text("H3").tag(3)
                }
                Button("Replace all") {
                    let service = FindReplaceService()
                    var options = service.parseQuery(find)
                    if headingLevel > 0 { options = FindOptions(pattern: options.pattern, useRegex: options.useRegex, headingLevel: headingLevel) }
                    if useRegex { options = FindOptions(pattern: options.pattern, useRegex: true, headingLevel: options.headingLevel) }
                    let count = service.matches(model.text, options: options).count
                    model.text = service.replace(model.text, options: options, replacement: replace)
                    replaceStatus = "已替换 \(count) 行"
                }
                Button("Preview") {
                    let service = FindReplaceService()
                    var options = service.parseQuery(find)
                    if headingLevel > 0 { options = FindOptions(pattern: options.pattern, useRegex: options.useRegex, headingLevel: headingLevel) }
                    if useRegex { options = FindOptions(pattern: options.pattern, useRegex: true, headingLevel: options.headingLevel) }
                    previews = service.preview(model.text, options: options, replacement: replace)
                    replaceStatus = "\(previews.count) 行匹配"
                }
            }
            if !previews.isEmpty {
                List(previews, selection: $selectedLine) { item in
                    Text("\(item.lineIndex): \(item.replaced)")
                }.frame(height: 120)
                Button("Replace selected") {
                    guard let line = selectedLine else { replaceStatus = "先选一条匹配"; return }
                    let service = FindReplaceService()
                    var options = service.parseQuery(find)
                    if useRegex { options = FindOptions(pattern: options.pattern, useRegex: true, headingLevel: options.headingLevel) }
                    model.text = service.replaceAt(model.text, lineIndex: line, options: options, replacement: replace)
                    replaceStatus = "已替换第 \(line) 行"
                }
            }
            if !replaceStatus.isEmpty { Text(replaceStatus).foregroundStyle(.secondary) }
            Button("Build") { model.build() }.accessibilityLabel("Assemble document")
            if !model.message.isEmpty { Text(model.message) }
            if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
        }
        .padding()
        .navigationTitle("Editor")
    }
}

struct ReaderView: View {
    @EnvironmentObject private var model: StudioModel
    @State private var query = ""
    @State private var night = false
    @State private var tags: [String] = []
    @State private var tagDraft = ""
    @State private var bookmarks: [Int] = []
    @State private var selectedSection = 0
    @State private var focus = false
    @State private var printPreview = false
    private var printLayout: PrintLayout { PrintLayout() }

    private var sections: [(title: String, text: String)] {
        let lines = (model.workbench?.markdown ?? "").components(separatedBy: "\u{000A}")
        var result: [(String, String)] = []
        var currentTitle = "正文"
        var current: [String] = []
        for line in lines {
            if line.trimmingCharacters(in: .whitespaces).hasPrefix("#") {
                if !current.isEmpty { result.append((currentTitle, current.joined(separator: "\u{000A}"))) }
                currentTitle = line.trimmingCharacters(in: .whitespaces)
                current = [line]
            } else {
                current.append(line)
            }
        }
        if !current.isEmpty { result.append((currentTitle, current.joined(separator: "\u{000A}"))) }
        return result.isEmpty ? [("正文", "先导入并装配，再进入 Reader。")] : result
    }

    private var visibleSections: [(title: String, text: String)] {
        guard !query.isEmpty else { return sections }
        return sections.filter { $0.text.localizedCaseInsensitiveContains(query) }
    }

    var body: some View {
        ScrollViewReader { proxy in
            VStack(alignment: .leading) {
                if !focus {
                    HStack {
                        TextField("阅读内搜索", text: $query)
                        Button(night ? "Day" : "Night") { night.toggle() }
                        Button("Focus") { focus = true }
                        Button(printPreview ? "Exit print" : "Print preview") { printPreview.toggle() }
                        Button("A200") { model.readerFontSize = model.readerFontSize >= 32 ? 16 : 32 }
                        Button("RTL") { model.readerRtl.toggle() }
                    }.padding(.horizontal)
                    HStack {
                        TextField("标签", text: $tagDraft)
                        Button("Add tag") {
                            let tag = tagDraft.trimmingCharacters(in: .whitespaces)
                            if !tag.isEmpty { tags.append(tag); tagDraft = "" }
                        }
                        Button("Bookmark") { bookmarks.append(selectedSection) }
                    }.padding(.horizontal)
                    if !tags.isEmpty { Text(tags.joined(separator: " · ")).foregroundStyle(.secondary).padding(.horizontal) }
                    List(visibleSections.indices, id: \.self) { i in
                        Button(visibleSections[i].title) { selectedSection = i; withAnimation { proxy.scrollTo(i) } }
                    }.frame(height: 100)
                } else {
                    Button("Exit focus") { focus = false }.padding(.horizontal)
                }
                if printPreview {
                    Text("打印预览：A4 内容宽 \(Int(printLayout.contentWidthMm))mm / \(Int(printLayout.contentWidthDips))dip，缩放 \(String(format: "%.2f", printLayout.fitScale))；与屏幕同源。")
                        .font(.caption).foregroundStyle(.secondary).padding(.horizontal)
                }
                ScrollView {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(visibleSections.indices, id: \.self) { i in
                            Text(visibleSections[i].text)
                                .font(.system(size: model.readerFontSize))
                                .textSelection(.enabled)
                                .id(i)
                        }
                    }
                    .frame(width: printPreview ? printLayout.contentWidthDips : nil, alignment: .leading)
                    .environment(\.layoutDirection, model.readerRtl ? .rightToLeft : .leftToRight)
                    .padding()
                }
            }
            .navigationTitle("Reader")
            .preferredColorScheme(night ? .dark : nil)
        }
    }
}

struct OutlineView: View {
    @EnvironmentObject private var model: StudioModel
    @State private var title = ""
    @State private var selected: String?
    @State private var material = ""
    @State private var template = "plain"
    @State private var targetSections = 6
    @State private var targetWords = 6000
    @State private var analysis = ""
    private let service = OutlineService()
    private var headings: [String] { service.headings(model.workbench?.markdown ?? "") }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                TextField("新章节", text: $title)
                Button("Add") { model.text = service.addSection(model.text, title: title); title = "" }
            }
            Text(service.headings(model.text).isEmpty ? "" : {
                let stats = OutlineAnalyzer().analyze(model.text)
                return "总字数 \(stats.words) · 章节 \(stats.sections) · 最短/最长 \(stats.shortest)/\(stats.longest) · 平衡 \(String(format: "%.2f", stats.balance))"
            }()).font(.caption).foregroundStyle(.secondary)
            List(selection: $selected) {
                ForEach(headings, id: \.self) { heading in Text(heading).tag(heading) }
                .onMove { from, to in
                    var order = headings
                    order.move(fromOffsets: from, toOffset: to)
                    model.text = service.reorder(model.text, order: order)
                }
                .onDelete { offsets in
                    for index in offsets.sorted(by: >) { model.text = service.deleteSection(model.text, index: index) }
                }
            }
            TextField("素材", text: $material)
            Picker("模板", selection: $template) { Text("plain").tag("plain"); Text("argument").tag("argument"); Text("steps").tag("steps") }
            Button("Generate section") { model.text = model.text + "\n" + OutlineAnalyzer().generate(title: title, material: material, template: template) }
            HStack {
                Button("Merge next") {
                    guard let heading = selected, let index = headings.firstIndex(of: heading) else { return }
                    model.text = service.mergeWithNext(model.text, index: index)
                }
            }
        }.padding().navigationTitle("Outline")
    }
}

struct BlocksView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        let counts = blockCounts(model.workbench?.markdown ?? "")
        VStack(alignment: .leading, spacing: 12) {
            Text("标题 \(counts.0) · 列表 \(counts.1) · 段落 \(counts.2)")
            Text("只读分类；不伪造富块编辑。").foregroundStyle(.secondary)
        }
        .padding()
        .navigationTitle("Blocks")
    }

    private func blockCounts(_ markdown: String) -> (Int, Int, Int) {
        var h = 0, l = 0, p = 0, inParagraph = false
        for line in markdown.split(separator: "\n", omittingEmptySubsequences: false) {
            let text = line.trimmingCharacters(in: .whitespaces)
            if text.isEmpty { inParagraph = false; continue }
            if text.hasPrefix("#") { h += 1 }
            else if text.hasPrefix("- ") || text.hasPrefix("* ") { l += 1 }
            else if !inParagraph { p += 1; inParagraph = true }
        }
        return (h, l, p)
    }
}

struct ValidationView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Validation") {
                TextField("项目 JSON 路径", text: $model.validationPath)
                Button("Validate project") { model.validateProject() }.accessibilityLabel("Validate project")
                HStack {
                    Button("Analyze text") { let r = TextValidationService().analyze(model.workbench?.markdown ?? ""); model.validationMessage = "评分 \(r.score) · " + r.stats.joined(separator: "；") + " · " + r.issues.joined(separator: "；") }
                    Button("Fix text") { model.text = TextValidationService().fix(model.text); model.validationMessage = "已修复连续空格/多余空行" }
                    Button("Style fingerprint") { let r = StyleFingerprintService().analyze(model.text); model.validationMessage = r.fingerprint + " · " + r.stats.joined(separator: "；") }
                    Button("AI review") {
                        let config = AiProviderConfig(); config.baseUrl = model.aiBase; config.model = model.aiModel; config.apiKey = model.aiKey; config.networkEnabled = model.aiNetwork
                        guard config.isConfigured else { model.validationMessage = "未配置 AI/联网；离线不评审。"; return }
                        Task { let r = await OpenAiCompatibleProvider(config: config).complete(system: "你是编辑；只给问题清单。", prompt: model.text); model.validationMessage = r.ok ? r.text : r.error }
                    }
                }
                if !model.validationMessage.isEmpty { Text(model.validationMessage) }
            }
        }
        .padding()
        .navigationTitle("Validation")
    }
}

struct StyleView: View {
    @EnvironmentObject private var model: StudioModel
    @State private var profile: StyleProfile?
    @State private var name = "default"
    @State private var terms = ""
    @State private var banned = ""
    @State private var message = ""
    private let service = StyleProfileService()
    var body: some View {
        Form {
            Section("Style") {
                TextField("档案名", text: $name)
                TextField("术语（逗号）", text: $terms)
                TextField("禁词（逗号）", text: $banned)
                HStack {
                    Button("Extract profile") {
                        var p = service.extract(model.text, name: name)
                        p.terms = terms.components(separatedBy: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                        p.banned = banned.components(separatedBy: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                        profile = p; message = "已提取：" + p.fingerprint
                    }
                    Button("Save profile") { if let profile { service.save(profile, root: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio").path); message = "已保存" } }
                    Button("Transfer style") {
                        guard let profile else { message = "先提取档案"; return }
                        let config = AiProviderConfig(); config.baseUrl = model.aiBase; config.model = model.aiModel; config.apiKey = model.aiKey; config.networkEnabled = model.aiNetwork
                        guard config.isConfigured else { message = "未配置 AI/联网；离线不迁移。"; return }
                        Task { let r = await service.transfer(provider: OpenAiCompatibleProvider(config: config), text: model.text, targetLanguage: "English", profile: profile); message = r.ok ? r.text : r.error }
                    }
                    Button("Check style") {
                        guard let profile else { message = "先提取档案"; return }
                        let r = service.check(model.text, profile: profile)
                        message = "评分 \(r.score)" + (r.issues.isEmpty ? " · 通过" : " · " + r.issues.joined(separator: "；"))
                    }
                }
                if !message.isEmpty { Text(message) }
                Text("跨语言风格迁移只走可选 AI provider，不默认联网。").font(.caption).foregroundStyle(.secondary)
            }
        }.padding().navigationTitle("Style")
    }
}

struct SecurityView: View {
    @State private var text = ""
    @State private var message = ""
    private let service = SecurityService()
    var body: some View {
        Form {
            Section("Security") {
                TextEditor(text: $text).frame(height: 140)
                HStack {
                    Button("Scan") { let scan = service.scan(text); message = scan.safe ? "未发现注入特征" : scan.issues.joined(separator: "；") }
                    Button("Redact") { text = service.redact(text) }
                    Button("Capabilities") { message = "project-validate=\(service.allow("project-validate")) / export=\(service.allow("export")) / network=\(service.allow("project-validate", networkRequested: true))" }
                }
                if !message.isEmpty { Text(message) }
            }
        }.padding().navigationTitle("Security")
    }
}

struct ExportView: View {
    @EnvironmentObject private var model: StudioModel
    @State private var preview = ""


    private static func recordLine(_ record: ExportRecord) -> String {
        record.at + " · " + record.format + " · " + record.status
    }

    private static func verifyText(_ reports: [ExportVerify]) -> String {
        var lines: [String] = []
        for report in reports {
            if report.exists { lines.append(report.file + ": " + String(report.sha256.prefix(12))) }
            else { lines.append(report.file + ": 缺失") }
        }
        return lines.joined(separator: "\n")
    }
    var body: some View {
        Form {
            Section("Export") {
                TextField("输出目录", text: $model.outDir)
                Picker("格式", selection: $model.format) {
                    Text("md").tag("md")
                    Text("docx").tag("docx")
                    Text("zip").tag("zip")
                    Text("json").tag("json")
                }
                HStack {
                    Button("Export") { model.export() }
                    Button("Export all formats") { model.exportAll() }
                    Button("Preview") { preview = model.workbench?.markdown ?? "" }
                    Button("Retry build") { model.build() }
                    Button("Verify all") {
                        let reports = ExportVerifier().verify(outDir: model.outDir, formats: ["md", "docx", "zip", "json"])
                        model.message = reports.map { $0.exists ? $0.file + ": " + String($0.sha256.prefix(12)) : $0.file + ": 缺失" }.joined(separator: "\n")
                    }
                }
                if !preview.isEmpty {
                    List(preview.components(separatedBy: "\n").filter { $0.trimmingCharacters(in: .whitespaces).hasPrefix("#") }, id: \.self) { Text($0).font(.caption) }.frame(height: 100)
                    Text(preview).font(.caption).textSelection(.enabled)
                }
                if !model.message.isEmpty { Text(model.message) }
                ForEach(model.exportHistory, id: \.at) { record in Text(Self.recordLine(record)).font(.caption) }
                if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
            }
        }
        .padding()
        .navigationTitle("Export")
        
    }
}

struct CommandPaletteView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            TextField("搜索路由 / 命令", text: $model.commandQuery)
                .onSubmit {
                    if let id = model.resolveCommandNL(model.commandQuery) { model.recordCommand(id); model.route = id }
                }
            if !model.commandHistory.isEmpty { Text("最近：" + model.commandHistory.prefix(5).joined(separator: " · ")).font(.caption).foregroundStyle(.secondary) }
            TextField("组合命令（逗号分隔 route）", text: $model.commandQuery)
            Button("Compose plan") {
                let routes = model.commandQuery.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
                let plan = CommandPlanCompiler.compile(routes: routes)
                if let data = try? JSONSerialization.data(withJSONObject: plan, options: [.sortedKeys]) { model.commandPlan = String(data: data, encoding: .utf8) ?? "" }
            }
            if !model.commandPlan.isEmpty { Text(model.commandPlan).font(.caption).textSelection(.enabled) }
            List(model.commands, id: \.id) { route in
                Button(route.title + "  ·  " + route.id) {
                    model.recordCommand(route.id)
                    model.route = route.id
                }
            }
        }
        .padding()
        .navigationTitle("Commands")
    }
}

struct ShareView: View {
    @EnvironmentObject private var model: StudioModel
    @State private var fileURL: URL?
    @State private var cardTheme = "Light"
    @State private var redact = false
    @State private var watermark = ""
    @State private var cards: [URL] = []
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let markdown = model.workbench?.markdown, !markdown.isEmpty {
                ShareLink(item: markdown) { Label("Share Markdown", systemImage: "square.and.arrow.up") }
                Button("Save .md file") {
                    let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio/share")
                    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
                    let url = dir.appendingPathComponent("share-\(Int(Date().timeIntervalSince1970)).md")
                    try? markdown.write(to: url, atomically: true, encoding: .utf8)
                    fileURL = url
                }
                if let fileURL { ShareLink(item: fileURL) { Label("Share file", systemImage: "doc") } }
                Picker("卡片主题", selection: $cardTheme) { Text("Light").tag("Light"); Text("Dark").tag("Dark") }.pickerStyle(.segmented)
                Toggle("脱敏", isOn: $redact)
                TextField("水印", text: $watermark)
                HStack {
                    Button("Save card SVG") {
                        let svg = ShareCardService().render(markdown: markdown, options: ShareCardOptions(theme: cardTheme, redact: redact, watermark: watermark))
                        let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio/share")
                        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
                        let url = dir.appendingPathComponent("card-\(Int(Date().timeIntervalSince1970)).svg")
                        try? svg.write(to: url, atomically: true, encoding: .utf8)
                        cards.append(url)
                    }
                    Button("Undo last card") {
                        guard let url = cards.popLast() else { return }
                        try? FileManager.default.removeItem(at: url)
                    }
                }
            } else {
                Text("先装配，再分享。").foregroundStyle(.secondary)
            }
            Text("系统分享面板；不联网。").foregroundStyle(.secondary)
        }
        .padding()
        .navigationTitle("Share")
    }
}

struct BackupView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Backup") {
                Button("Create backup") { model.createBackup() }
                if !model.backupMessage.isEmpty { Text(model.backupMessage) }
                Text("明文 zip；不含云端。").foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("Backup")
    }
}

struct PortableView: View {
    @State private var root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio").path
    @State private var zip = ""
    @State private var overwrite = false
    @State private var message = ""
    var body: some View {
        Form {
            Section("Portable") {
                TextField("数据目录", text: $root)
                TextField("Bundle zip", text: $zip)
                Toggle("冲突覆盖", isOn: $overwrite)
                HStack {
                    Button("Export") {
                        do { message = "已导出 " + (try PortableService().export(root: root, zipPath: zip)) }
                        catch { message = "导出失败：" + error.localizedDescription }
                    }
                    Button("Import") {
                        do { message = try PortableService().importBundle(zipPath: zip, root: root, overwrite: overwrite).message }
                        catch { message = "导入失败：" + error.localizedDescription }
                    }
                    Button("Merge") {
                        do { message = try PortableService().merge(zipPath: zip, root: root).message }
                        catch { message = "合并失败：" + error.localizedDescription }
                    }
                }
                if !message.isEmpty { Text(message) }
                Text("本地优先；冲突覆盖前备份到 backups/portable。").foregroundStyle(.secondary)
            }
        }.padding().navigationTitle("Portable")
    }
}

struct MigrationView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Migration") {
                Picker("from", selection: $model.migrationFrom) {
                    Text("nf-draft/1").tag("nf-draft/1")
                    Text("nf-doc/1").tag("nf-doc/1")
                }
                Picker("to", selection: $model.migrationTo) {
                    Text("nf-draft/1").tag("nf-draft/1")
                    Text("nf-doc/1").tag("nf-doc/1")
                    Text("nf-sdir/1").tag("nf-sdir/1")
                }
                Button("Plan") {
                    do {
                        let r = try model.migrationService?.plan(from: model.migrationFrom, to: model.migrationTo)
                        if let plan = (r?.result as? [String: Any])?["plan"], let data = try? JSONSerialization.data(withJSONObject: plan) {
                            model.migrationPlan = String(data: data, encoding: .utf8) ?? ""
                        } else {
                            model.migrationPlan = r?.error?.message ?? "失败"
                        }
                    } catch { model.migrationMessage = error.localizedDescription }
                }
                TextField("文档 JSON 路径", text: $model.migrationDoc)
                Button("Apply") {
                    guard let raw = try? JSONSerialization.jsonObject(with: Data(model.migrationPlan.utf8)) else { model.migrationMessage = "先生成计划"; return }
                    do {
                        let r = try model.migrationService?.apply(plan: raw, docPath: model.migrationDoc, confirm: true)
                        model.migrationMessage = r?.ok == true ? "迁移完成" : (r?.error?.message ?? "失败")
                    } catch { model.migrationMessage = error.localizedDescription }
                }
                if !model.migrationMessage.isEmpty { Text(model.migrationMessage) }
            }
        }.padding().navigationTitle("Migration")
    }
}

struct DeliveryView: View {
    @EnvironmentObject private var model: StudioModel
    @State private var title = ""
    @State private var formats = "md,docx,json"
    @State private var cover = ""
    @State private var root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio").path
    @State private var message = ""
    @State private var history: [String] = []
    var body: some View {
        Form {
            Section("Delivery") {
                TextField("标题", text: $title)
                TextField("格式（逗号分隔）", text: $formats)
                TextField("封面说明", text: $cover)
                TextField("数据目录", text: $root)
                Button("Create package") {
                    do {
                        guard let production = model.productionService else { message = model.coreStatus; return }
                        let service = DeliveryService(production: production)
                        let result = try service.create(title: title, markdown: model.workbench?.markdown ?? "", root: root, formats: formats.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }, cover: cover)
                        message = "已生成 \(result.packagePath)（\(result.message)）"
                        history = service.history(root: root)
                    } catch { message = "失败：\(error.localizedDescription)" }
                }
                if !message.isEmpty { Text(message) }
                ForEach(history, id: \.self) { Text($0).font(.caption) }
            }
        }.padding().navigationTitle("Delivery")
    }
}

struct SettingsView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Settings") {
                Text("版本：\(nfProductVersion)")
                Text("核心：\(model.coreStatus)")
                Slider(value: $model.readerFontSize, in: 12...28, step: 1) {
                    Text("阅读字号")
                }
                Text("字号：\(Int(model.readerFontSize))")
                TextField("AI Base URL", text: $model.aiBase)
                TextField("AI Model", text: $model.aiModel)
                SecureField("AI Key（仅内存）", text: $model.aiKey)
                Toggle("允许联网", isOn: $model.aiNetwork)
                Picker("主题", selection: $model.themeMode) {
                    Text("System").tag("System")
                    Text("Light").tag("Light")
                    Text("Dark").tag("Dark")
                }
                Button("Open data folder") {
                    let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("NFStudio")
                    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
                    NSWorkspace.shared.open(dir)
                }
                Text("无账号、无遥测；数据在本机。").foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("Settings")
    }
}
