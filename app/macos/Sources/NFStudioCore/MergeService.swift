import Foundation

/// 本机 Markdown 行级合并；冲突写标准标记。
public final class MergeService {
    public init() {}

    public func merge(left: String, right: String) -> String {
        let a = left.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        let b = right.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        var out: [String] = []
        var i = 0, j = 0
        while i < a.count && j < b.count {
            if a[i] == b[j] { out.append(a[i]); i += 1; j += 1; continue }
            let ai = i, bj = j
            while i < a.count && j < b.count && a[i] != b[j] { i += 1; j += 1 }
            out.append("<<<<<<< left")
            out.append(contentsOf: a[ai..<i])
            out.append("=======")
            out.append(contentsOf: b[bj..<j])
            out.append(">>>>>>> right")
        }
        out.append(contentsOf: a[i...])
        out.append(contentsOf: b[j...])
        return out.joined(separator: "\n")
    }
}
