import XCTest
@testable import NFStudioCore

final class StudioCoreTests: XCTestCase {
    func testRouteWorkspaceBackAndTabs() {
        let workspace = StudioWorkspace()
        workspace.open(StudioRoutes.importRoute)
        XCTAssertEqual(workspace.current.id, "capture.import")
        XCTAssertTrue(workspace.back())
        XCTAssertEqual(workspace.current.id, "library.home")
        workspace.open(StudioRoutes.editor, newTab: true)
        XCTAssertEqual(workspace.allTabs.count, 2)
        XCTAssertEqual(workspace.current.id, "author.editor")
        XCTAssertFalse(workspace.commands("export").isEmpty)
    }

    private final class FakeCore: CoreCalling {
        func call(op: String, payload: [String: Any]) throws -> CoreResponse {
            switch op {
            case "import":
                return CoreResponse(ok: true, exit: 0, result: ["text": "# T\n\n正文"], error: nil)
            case "draft-create":
                return CoreResponse(ok: true, exit: 0, result: ["id": "d1"], error: nil)
            case "quick-assemble":
                return CoreResponse(ok: true, exit: 0, result: ["markdown": "# T\n\n正文"], error: nil)
            case "export":
                return CoreResponse(ok: true, exit: 0, result: ["path": "out.md"], error: nil)
            default:
                return CoreResponse(ok: false, exit: 2, result: nil,
                                    error: CoreError(code: "NF-E-003", message: "unknown", fix: "", exit: 2))
            }
        }
    }

    func testP0ProductionFlow() throws {
        let service = ProductionService(client: FakeCore())
        let imported = try service.importFile("/tmp/a.md")
        XCTAssertTrue(imported.ok)
        let text = (imported.result as? [String: Any])?["text"] as? String ?? "# T"
        let built = try service.build(title: "T", text: text)
        XCTAssertTrue(built.ok)
        let exported = try service.export(title: "T", markdown: ProductionService.markdown(of: built), outDir: "/tmp/out")
        XCTAssertTrue(exported.ok)
    }
}
