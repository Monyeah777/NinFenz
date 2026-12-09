import Foundation

public protocol CoreCalling {
    func call(op: String, payload: [String: Any]) throws -> CoreResponse
}

extension CoreClient: CoreCalling {}

/// P0 生产链：import → draft-create → quick-assemble → export；只编排 core。
public final class ProductionService {
    private let client: CoreCalling

    public init(client: CoreCalling) {
        self.client = client
    }

    public func importFile(_ path: String) throws -> CoreResponse {
        let url = URL(fileURLWithPath: path).standardizedFileURL
        return try client.call(op: "import", payload: [
            "file": url.path,
            "source": ["kind": "file", "name": url.lastPathComponent]
        ])
    }

    public func build(title: String, text: String) throws -> CoreResponse {
        if text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-003", message: "正文为空", fix: "先导入或输入正文", exit: 2))
        }
        let draft = try client.call(op: "draft-create", payload: [
            "title": title.isEmpty ? "未命名" : title,
            "text": text
        ])
        guard draft.ok, let draftObject = draft.result as? [String: Any] else { return draft }
        return try client.call(op: "quick-assemble", payload: ["draft": draftObject])
    }

    public func export(title: String, markdown: String, outDir: String, format: String = "md") throws -> CoreResponse {
        guard ["md", "docx", "zip", "json"].contains(format) else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-003", message: "不支持的导出格式: \(format)", fix: "用 md/docx/zip/json", exit: 2))
        }
        return try client.call(op: "export", payload: [
            "format": format,
            "out_dir": URL(fileURLWithPath: outDir).standardizedFileURL.path,
            "markdown": markdown,
            "title": title.isEmpty ? "NF Export" : title
        ])
    }

    public static func markdown(of response: CoreResponse) -> String {
        (response.result as? [String: Any])?["markdown"] as? String ?? ""
    }
}
