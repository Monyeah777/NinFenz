import Foundation

public enum StudioGroup: String, CaseIterable, Sendable {
    case library, capture, author, assemble, review, packs, automate, sync, system
}

public struct StudioRoute: Hashable, Sendable {
    public let id: String
    public let title: String
    public let group: StudioGroup
    public let moduleId: String?
}

public enum StudioRoutes {
    public static let home = StudioRoute(id: "library.home", title: "Library", group: .library, moduleId: "C1")
    public static let search = StudioRoute(id: "library.search", title: "Search", group: .library, moduleId: "D2")
    public static let importRoute = StudioRoute(id: "capture.import", title: "Import", group: .capture, moduleId: "A1")
    public static let newProject = StudioRoute(id: "capture.new", title: "New Project", group: .capture, moduleId: "B10")
    public static let quick = StudioRoute(id: "capture.quick", title: "Quick", group: .capture, moduleId: "A2")
    public static let editor = StudioRoute(id: "author.editor", title: "Editor", group: .author, moduleId: "A4")
    public static let reader = StudioRoute(id: "author.reader", title: "Reader", group: .author, moduleId: "C4")
    public static let project = StudioRoute(id: "author.project", title: "Project Detail", group: .author, moduleId: "C5")
    public static let flow = StudioRoute(id: "author.flow", title: "Flow", group: .author, moduleId: "A3")
    public static let delivery = StudioRoute(id: "assemble.delivery", title: "Delivery", group: .assemble, moduleId: "B1")
    public static let plan = StudioRoute(id: "assemble.plan", title: "Plan", group: .assemble, moduleId: "B2")
    public static let export = StudioRoute(id: "assemble.export", title: "Export Center", group: .assemble, moduleId: "C7")
    public static let review = StudioRoute(id: "review.review", title: "Review", group: .review, moduleId: "D1")
    public static let validation = StudioRoute(id: "review.validation", title: "Validation", group: .review, moduleId: "B7")
    public static let decisionLog = StudioRoute(id: "review.decision", title: "Decision Log", group: .review, moduleId: "D4")
    public static let packCenter = StudioRoute(id: "packs.center", title: "Pack Center", group: .packs, moduleId: "C3")
    public static let packBuilder = StudioRoute(id: "packs.builder", title: "Pack Builder", group: .packs, moduleId: "A8")
    public static let packUpdate = StudioRoute(id: "packs.update", title: "Pack Update", group: .packs, moduleId: "C3")
    public static let batch = StudioRoute(id: "automate.batch", title: "Batch", group: .automate, moduleId: "B5")
    public static let series = StudioRoute(id: "automate.series", title: "Series", group: .automate, moduleId: "B5")
    public static let ccos = StudioRoute(id: "automate.ccos", title: "CCOS", group: .automate, moduleId: "D1")
    public static let agent = StudioRoute(id: "automate.agent", title: "Agent", group: .automate, moduleId: "D1")
    public static let tui = StudioRoute(id: "automate.tui", title: "TUI", group: .automate, moduleId: "C8")
    public static let sync = StudioRoute(id: "sync.sync", title: "Sync", group: .sync, moduleId: "C9")
    public static let backup = StudioRoute(id: "sync.backup", title: "Backup", group: .sync, moduleId: "C9")
    public static let settings = StudioRoute(id: "system.settings", title: "Settings", group: .system, moduleId: "C10")
    public static let pro = StudioRoute(id: "system.pro", title: "Pro", group: .system, moduleId: "C10")
    public static let print = StudioRoute(id: "system.print", title: "Print", group: .system, moduleId: "C7")

    public static let all: [StudioRoute] = [
        home, search, importRoute, newProject, quick, editor, reader, project, flow,
        delivery, plan, export, review, validation, decisionLog,
        packCenter, packBuilder, packUpdate, batch, series, ccos, agent, tui,
        sync, backup, settings, pro, print
    ]
}

public final class StudioWorkspace {
    private var tabs: [StudioRoute]
    private var backStack: [StudioRoute] = []
    private var active = 0

    public init(initial: StudioRoute = StudioRoutes.home) {
        tabs = [initial]
    }

    public var current: StudioRoute { tabs[active] }
    public var allTabs: [StudioRoute] { tabs }
    public var canGoBack: Bool { !backStack.isEmpty }

    public func open(_ route: StudioRoute, newTab: Bool = false) {
        backStack.append(current)
        if newTab {
            tabs.append(route)
            active = tabs.count - 1
        } else {
            tabs[active] = route
        }
    }

    @discardableResult
    public func back() -> Bool {
        guard let previous = backStack.popLast() else { return false }
        if let index = tabs.firstIndex(of: previous) {
            active = index
        } else {
            tabs[active] = previous
        }
        return true
    }

    @discardableResult
    public func closeActive() -> Bool {
        guard tabs.count > 1 else { return false }
        tabs.remove(at: active)
        active = min(active, tabs.count - 1)
        backStack.removeAll()
        return true
    }

    public func commands(_ query: String) -> [StudioRoute] {
        let q = query.trimmingCharacters(in: .whitespaces)
        if q.isEmpty { return StudioRoutes.all }
        return StudioRoutes.all.filter {
            $0.title.localizedCaseInsensitiveContains(q) || $0.id.localizedCaseInsensitiveContains(q)
        }
    }
}
