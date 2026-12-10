import Foundation

public struct AiResult: Sendable {
    public let ok: Bool
    public let text: String
    public let error: String
}

public final class AiProviderConfig {
    public var baseUrl = ""
    public var model = ""
    public var apiKey = ""
    public var networkEnabled = false
    public var isConfigured: Bool { networkEnabled && !baseUrl.isEmpty && !model.isEmpty }
    public init() {}
}

public protocol AiProviding {
    func complete(system: String, prompt: String) async -> AiResult
}

/// 默认离线：不联网、不伪造建议。
public struct OfflineAiProvider: AiProviding {
    public init() {}
    public func complete(system: String, prompt: String) async -> AiResult {
        AiResult(ok: false, text: "", error: "未启用 AI。到 Settings 配置 API 后才联网；离线模式不生成建议。")
    }
}

/// 用户显式配置后的 OpenAI-compatible chat completions 适配器。
public final class OpenAiCompatibleProvider: AiProviding {
    private let config: AiProviderConfig
    private let session: URLSession

    public init(config: AiProviderConfig, session: URLSession = .shared) {
        self.config = config
        self.session = session
    }

    public func complete(system: String, prompt: String) async -> AiResult {
        guard config.isConfigured, let url = URL(string: config.baseUrl.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/chat/completions") else {
            return AiResult(ok: false, text: "", error: "AI 未配置或网络未启用。")
        }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if !config.apiKey.isEmpty { request.setValue("Bearer \(config.apiKey)", forHTTPHeaderField: "Authorization") }
        let payload: [String: Any] = [
            "model": config.model,
            "messages": [["role": "system", "content": system], ["role": "user", "content": prompt]],
            "temperature": 0.2,
            "stream": false
        ]
        request.httpBody = try? JSONSerialization.data(withJSONObject: payload)
        do {
            let (data, response) = try await session.data(for: request)
            guard let http = response as? HTTPURLResponse else { return AiResult(ok: false, text: "", error: "AI 无 HTTP 响应") }
            guard (200..<300).contains(http.statusCode) else {
                return AiResult(ok: false, text: "", error: "AI HTTP \(http.statusCode)")
            }
            guard let root = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let choices = root["choices"] as? [[String: Any]],
                  let message = choices.first?["message"] as? [String: Any],
                  let text = message["content"] as? String else {
                return AiResult(ok: false, text: "", error: "AI 响应解析失败")
            }
            return AiResult(ok: true, text: text, error: "")
        } catch {
            return AiResult(ok: false, text: "", error: "AI 请求失败：" + error.localizedDescription)
        }
    }
}
