import Foundation
import Darwin

public struct CoreError: Codable, Sendable {
    public let code: String
    public let message: String
    public let fix: String
    public let exit: Int

    public init(code: String, message: String, fix: String, exit: Int) {
        self.code = code
        self.message = message
        self.fix = fix
        self.exit = exit
    }
}

public struct CoreResponse {
    public let ok: Bool
    public let exit: Int
    public let result: Any?
    public let error: CoreError?

    public init(ok: Bool, exit: Int, result: Any?, error: CoreError?) {
        self.ok = ok
        self.exit = exit
        self.result = result
        self.error = error
    }

    public static func parse(_ data: Data) throws -> CoreResponse {
        guard let root = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw NSError(
                domain: "NFStudioCore",
                code: 1,
                userInfo: [NSLocalizedDescriptionKey: "核心返回不是 JSON object"]
            )
        }
        let ok = root["ok"] as? Bool ?? false
        let exit = root["exit"] as? Int ?? 1
        let error: CoreError? = (root["error"] as? [String: Any]).flatMap { e in
            CoreError(
                code: e["code"] as? String ?? "NF-E-005",
                message: e["message"] as? String ?? "unknown",
                fix: e["fix"] as? String ?? "",
                exit: e["exit"] as? Int ?? exit
            )
        }
        return CoreResponse(ok: ok, exit: exit, result: root["result"], error: error)
    }
}

/// Rust nf-app-core 的 C ABI 客户端；不复制业务语义。
public final class CoreClient {
    private typealias CallFn = @convention(c) (UnsafePointer<CChar>?) -> UnsafeMutablePointer<CChar>?
    private typealias FreeFn = @convention(c) (UnsafeMutablePointer<CChar>?) -> Void
    private typealias AbiFn = @convention(c) () -> UnsafePointer<CChar>?

    private let handle: UnsafeMutableRawPointer
    private let callFn: CallFn
    private let freeFn: FreeFn
    private let abiFn: AbiFn

    public init(libraryPath: String) throws {
        guard let handle = dlopen(libraryPath, RTLD_NOW) else {
            throw NSError(
                domain: "NFStudioCore",
                code: 2,
                userInfo: [NSLocalizedDescriptionKey: "无法加载 \(libraryPath)"]
            )
        }
        self.handle = handle
        guard let call = dlsym(handle, "nf_app_core_call"),
              let free = dlsym(handle, "nf_app_core_free"),
              let abi = dlsym(handle, "nf_app_core_abi_version") else {
            throw NSError(
                domain: "NFStudioCore",
                code: 3,
                userInfo: [NSLocalizedDescriptionKey: "缺少 core 导出符号"]
            )
        }
        self.callFn = unsafeBitCast(call, to: CallFn.self)
        self.freeFn = unsafeBitCast(free, to: FreeFn.self)
        self.abiFn = unsafeBitCast(abi, to: AbiFn.self)
    }

    public func abiVersion() -> String {
        guard let ptr = abiFn() else { return "" }
        return String(cString: ptr)
    }

    public func call(op: String, payload: [String: Any]) throws -> CoreResponse {
        let request: [String: Any] = ["op": op, "in": payload]
        let data = try JSONSerialization.data(withJSONObject: request)
        guard let json = String(data: data, encoding: .utf8) else {
            throw NSError(
                domain: "NFStudioCore",
                code: 4,
                userInfo: [NSLocalizedDescriptionKey: "请求不是 UTF-8"]
            )
        }
        let responsePtr = json.withCString { callFn($0) }
        guard let responsePtr else {
            return CoreResponse(
                ok: false,
                exit: 4,
                result: nil,
                error: CoreError(code: "NF-E-005", message: "核心返回 NULL", fix: "查看 core stderr", exit: 4)
            )
        }
        defer { freeFn(responsePtr) }
        return try CoreResponse.parse(Data(String(cString: responsePtr).utf8))
    }

    deinit {
        dlclose(handle)
    }
}
