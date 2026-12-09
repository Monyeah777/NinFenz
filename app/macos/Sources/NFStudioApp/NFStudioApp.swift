import SwiftUI
import NFStudioCore

@main
struct NFStudioApp: App {
    @StateObject private var model = StudioModel()

    var body: some Scene {
        WindowGroup("NF Studio") {
            ContentView()
                .environmentObject(model)
                .frame(minWidth: 960, minHeight: 640)
        }
    }
}

final class StudioModel: ObservableObject {
    @Published var route = "Import"
    @Published var path = ""
    @Published var title = "未命名"
    @Published var text = ""
    @Published var message = ""
    @Published var error = ""
    @Published var outDir = ""
    @Published var format = "md"
    @Published var coreStatus = "未加载"
    @Published var projects: [ProjectSummary] = []

    private(set) var workbench: ProductionWorkbench?
    private let projectStore = ProjectStore()

    init() {
        let path = ProcessInfo.processInfo.environment["NF_CORE_DLL"] ?? "nf_app_core.dylib"
        do {
            let client = try CoreClient(libraryPath: path)
            let service = ProductionService(client: client)
            let workbench = ProductionWorkbench(service: service)
            self.workbench = workbench
            coreStatus = "core \(client.abiVersion())"
        } catch {
            coreStatus = "core 未加载：\(error.localizedDescription)"
        }
    }

    func refreshProjects() { projects = projectStore.list() }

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
    }

    func export() {
        guard let workbench else { error = coreStatus; return }
        let ok = workbench.export(to: outDir, format: format)
        message = ok ? workbench.message : ""
        error = ok ? "" : workbench.error
    }
}

struct ContentView: View {
    @EnvironmentObject private var model: StudioModel

    var body: some View {
        NavigationSplitView {
            List(selection: $model.route) {
                Label("Library", systemImage: "books.vertical").tag("Library")
                Label("Import", systemImage: "square.and.arrow.down").tag("Import")
                Label("Editor", systemImage: "square.and.pencil").tag("Editor")
                Label("Export", systemImage: "square.and.arrow.up").tag("Export")
                Label("Settings", systemImage: "gearshape").tag("Settings")
            }
            .navigationTitle("NF Studio")
        } detail: {
            switch model.route {
            case "Library": LibraryView()
            case "Editor": EditorView()
            case "Export": ExportView()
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
            VStack(alignment: .leading) {
                Text(project.title).font(.headline)
                Text(project.status + " · " + project.id).foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("Library")
        .onAppear { model.refreshProjects() }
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
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            TextField("标题", text: $model.title)
            TextEditor(text: $model.text).frame(minHeight: 300)
            Button("Build") { model.build() }
            if !model.message.isEmpty { Text(model.message) }
            if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
        }
        .padding()
        .navigationTitle("Editor")
    }
}

struct ExportView: View {
    @EnvironmentObject private var model: StudioModel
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
                Button("Export") { model.export() }
                if !model.message.isEmpty { Text(model.message) }
                if !model.error.isEmpty { Text(model.error).foregroundStyle(.red) }
            }
        }
        .padding()
        .navigationTitle("Export")
    }
}

struct SettingsView: View {
    @EnvironmentObject private var model: StudioModel
    var body: some View {
        Form {
            Section("Settings") {
                Text("版本：\(nfProductVersion)")
                Text("核心：\(model.coreStatus)")
                Text("无账号、无遥测；数据在本机。").foregroundStyle(.secondary)
            }
        }
        .padding()
        .navigationTitle("Settings")
    }
}
