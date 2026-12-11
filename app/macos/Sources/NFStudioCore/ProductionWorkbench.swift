import Foundation

/// P0 状态机：import → build → export；只编排 core。
public final class ProductionWorkbench {
    private let service: ProductionService
    public private(set) var title = "未命名"
    public private(set) var text = ""
    public private(set) var sourcePath: String?
    public private(set) var markdown = ""
    public private(set) var message = ""
    public private(set) var error = ""

    public init(service: ProductionService) {
        self.service = service
    }

    public var productionService: ProductionService { service }

    public func setTitle(_ value: String) { title = value }
    public func setText(_ value: String) { text = value }

    @discardableResult
    public func importFile(_ path: String) -> Bool {
        do {
            let response = try service.importFile(path)
            guard response.ok else {
                error = response.error?.message ?? "导入失败"
                return false
            }
            sourcePath = path
            if let object = response.result as? [String: Any] {
                text = object["text"] as? String ?? ""
                title = object["title"] as? String ?? URL(fileURLWithPath: path).deletingPathExtension().lastPathComponent
            } else {
                text = try String(contentsOfFile: path, encoding: .utf8)
            }
            message = "已导入 \(URL(fileURLWithPath: path).lastPathComponent)（\(text.count) 字符）"
            error = ""
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    @discardableResult
    public func build() -> Bool {
        do {
            let response = try service.build(title: title, text: text)
            guard response.ok else {
                error = response.error?.message ?? "装配失败"
                return false
            }
            markdown = ProductionService.markdown(of: response)
            guard !markdown.isEmpty else {
                error = "装配结果没有 Markdown"
                return false
            }
            message = "装配完成：Markdown \(markdown.count) 字符"
            error = ""
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    @discardableResult
    public func export(to outDir: String, format: String = "md") -> Bool {
        do {
            let response = try service.export(title: title, markdown: markdown, outDir: outDir, format: format)
            guard response.ok else {
                error = response.error?.message ?? "导出失败"
                return false
            }
            message = "已导出 \(format) 到 \(outDir)"
            error = ""
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    public var displayVersion: String { nfProductVersion }
}
