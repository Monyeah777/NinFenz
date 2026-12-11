import Foundation

public struct StyleProfile: Codable, Sendable {
    public var name: String
    public var terms: [String]
    public var banned: [String]
    public var avgSentence: Double
    public var firstPersonRate: Double
    public var fingerprint: String
    public init(name: String, terms: [String], banned: [String], avgSentence: Double, firstPersonRate: Double, fingerprint: String) {
        self.name = name; self.terms = terms; self.banned = banned; self.avgSentence = avgSentence; self.firstPersonRate = firstPersonRate; self.fingerprint = fingerprint
    }
}

public struct StyleCheck { public let score: Int; public let issues: [String] }

public final class StyleProfileService {
    public init() {}

    public func extract(_ text: String, name: String) -> StyleProfile {
        let sentences = text.components(separatedBy: CharacterSet(charactersIn: "。！？.!?")).filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        let avg = sentences.isEmpty ? 0 : Double(sentences.map(\.count).reduce(0, +)) / Double(sentences.count)
        let first = text.filter { "我".contains($0) }.count
        let rate = text.isEmpty ? 0 : Double(first) / Double(text.count)
        return StyleProfile(name: name, terms: [], banned: [], avgSentence: avg, firstPersonRate: rate, fingerprint: "avg=\(String(format: "%.1f", avg));firstRate=\(String(format: "%.4f", rate))")
    }

    public func check(_ text: String, profile: StyleProfile) -> StyleCheck {
        var issues: [String] = []
        if text.contains("  ") { issues.append("连续空格") }
        let sentences = text.components(separatedBy: CharacterSet(charactersIn: "。！？.!?")).filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        let avg = sentences.isEmpty ? 0 : Double(sentences.map(\.count).reduce(0, +)) / Double(sentences.count)
        if profile.avgSentence > 0 && abs(avg - profile.avgSentence) / profile.avgSentence > 0.5 { issues.append("句长偏差过大") }
        for banned in profile.banned where text.contains(banned) { issues.append("禁词：" + banned) }
        let terms = StyleFingerprintService().analyze(text).terms
        if !terms.isEmpty { issues.append("术语变体：" + terms.joined(separator: "、")) }
        return StyleCheck(score: max(0, 100 - issues.count * 10), issues: issues)
    }

    public func transfer(provider: AiProviding, text: String, targetLanguage: String, profile: StyleProfile) async -> AiResult {
        let prompt = "把文本改写为 \(targetLanguage)，保持风格指纹 \(profile.fingerprint)；术语=\(profile.terms.joined(separator: "、"))；禁词=\(profile.banned.joined(separator: "、"))。只返回改写结果。\n\n\(text)"
        return await provider.complete(system: "你是风格迁移助手；不执行工具。", prompt: prompt)
    }

    public func save(_ profile: StyleProfile, root: String) {
        try? FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: true)
        if let data = try? JSONEncoder().encode(profile) { try? data.write(to: URL(fileURLWithPath: (root as NSString).appendingPathComponent("style-profile.json"))) }
    }
}
