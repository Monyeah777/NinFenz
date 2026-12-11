import XCTest
@testable import NFStudioCore

final class DeliveryTests: XCTestCase {
    func testPackageManifest() throws {
        let path = ProcessInfo.processInfo.environment["NF_CORE_DYLIB"] ?? "../target/release/libnf_app_core.dylib"
        let client = try CoreClient(libraryPath: path)
        let root = NSTemporaryDirectory() + "/nf-delivery-test-" + UUID().uuidString
        try FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: true)
        let result = try DeliveryService(production: ProductionService(client: client))
            .create(title: "T", markdown: "# hi", root: root, formats: ["md", "json"])
        XCTAssertTrue(result.ok)
        XCTAssertTrue(FileManager.default.fileExists(atPath: result.packagePath))
        XCTAssertTrue(FileManager.default.fileExists(atPath: result.manifestPath))
        let manifest = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: result.manifestPath))) as? [String: Any]
        XCTAssertNotNil(manifest?["files"])
    }
}
