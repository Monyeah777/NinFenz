import Foundation

/// IADE 共享数据面（iade-*）的 Swift 编排层；只调 core op，不复制语义。
public final class IadeWorkspaceService {
    private let core: CoreClient
    private let home: String

    public init(core: CoreClient, home: String) {
        self.core = core
        self.home = home
    }

    private func call(_ op: String, _ args: [String: Any]) throws -> CoreResponse {
        var payload = args
        payload["home"] = home
        if payload["created_at"] == nil {
            payload["created_at"] = ISO8601DateFormatter().string(from: Date())
        }
        return try core.call(op: op, payload: payload)
    }

    public func list() throws -> CoreResponse { try call("iade-list", [:]) }

    public func repair() throws -> CoreResponse { try call("iade-repair", [:]) }

    public func stats() throws -> CoreResponse { try call("iade-stats", [:]) }

    public func open(documentId: String) throws -> CoreResponse {
        try call("iade-open", ["document_id": documentId])
    }

    public func importFile(path: String, name: String? = nil) throws -> CoreResponse {
        var args: [String: Any] = ["path": path]
        if let name, !name.isEmpty { args["name"] = name }
        return try call("iade-import-file", args)
    }

    public func importFolder(dir: String, recursive: Bool = false) throws -> CoreResponse {
        try call("iade-import-folder", ["dir": dir, "recursive": recursive])
    }

    public func importText(name: String, text: String) throws -> CoreResponse {
        try call("iade-import-text", ["name": name, "text": text])
    }

    public func annotate(documentId: String, blockId: String, text: String, kind: String = "evidence") throws -> CoreResponse {
        try call("iade-annotate", [
            "document_id": documentId,
            "block_id": blockId,
            "text": text,
            "kind": kind,
        ])
    }

    public func deleteDocument(documentId: String) throws -> CoreResponse {
        try call("iade-delete-document", ["document_id": documentId])
    }

    public func reviewAnnotation(id: String, decision: String) throws -> CoreResponse {
        try call("iade-review-annotation", ["id": id, "decision": decision])
    }

    public func updateAnnotation(id: String, text: String, kind: String = "evidence") throws -> CoreResponse {
        try call("iade-update-annotation", ["id": id, "text": text, "kind": kind])
    }

    public func updateBlock(documentId: String, blockId: String, text: String) throws -> CoreResponse {
        try call("iade-update-block", [
            "document_id": documentId,
            "block_id": blockId,
            "text": text,
        ])
    }

    public func backup(outPath: String) throws -> CoreResponse {
        try call("iade-backup", ["out_path": outPath])
    }

    public func exportAnnotations(outPath: String, documentId: String? = nil) throws -> CoreResponse {
        var args: [String: Any] = ["out_path": outPath]
        if let documentId, !documentId.isEmpty { args["document_id"] = documentId }
        return try call("iade-export-annotations", args)
    }

    public func verifyCatalog(catalogPath: String) throws -> CoreResponse {
        try call("iade-catalog-verify", ["catalog_path": catalogPath])
    }

    public func exportCatalog(outPath: String) throws -> CoreResponse {
        try call("iade-catalog-export", ["out_path": outPath])
    }

    public func importCcosResult(path: String) throws -> CoreResponse {
        try call("iade-ccos-import-result", ["path": path])
    }

    public func createCcosTask(documentId: String, outDir: String, blockIds: [String]? = nil) throws -> CoreResponse {
        var args: [String: Any] = ["document_id": documentId, "out_dir": outDir]
        if let blockIds, !blockIds.isEmpty { args["block_ids"] = blockIds }
        return try call("iade-ccos-task", args)
    }

    public func createAsset(documentId: String, outDir: String, blockIds: [String]? = nil) throws -> CoreResponse {
        var args: [String: Any] = ["document_id": documentId, "out_dir": outDir]
        if let blockIds, !blockIds.isEmpty { args["block_ids"] = blockIds }
        return try call("iade-asset-create", args)
    }

    public func verifyAsset(manifestPath: String) throws -> CoreResponse {
        try call("iade-asset-verify", ["manifest_path": manifestPath])
    }

    public func createReceipt(subjectDigest: String, operation: String, actor: String) throws -> CoreResponse {
        try call("iade-receipt-create", [
            "subject_digest": subjectDigest,
            "operation": operation,
            "actor": actor,
        ])
    }

    public func verifyReceipt(_ receipt: [String: Any]) throws -> CoreResponse {
        try call("iade-receipt-verify", ["receipt": receipt])
    }

    public func exportSync(outPath: String) throws -> CoreResponse {
        try call("iade-sync-export", ["out_path": outPath])
    }

    public func importSync(path: String, conflict: String = "skip") throws -> CoreResponse {
        try call("iade-sync-import", ["path": path, "conflict": conflict])
    }

    public func restore(archive: String) throws -> CoreResponse {
        try call("iade-restore", ["archive": archive, "confirm": true])
    }

    public func search(query: String, limit: Int = 200, offset: Int = 0) throws -> CoreResponse {
        try call("iade-search", ["query": query, "limit": limit, "offset": offset])
    }
}
