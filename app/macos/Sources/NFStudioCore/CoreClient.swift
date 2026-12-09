import Foundation
import Darwin

public struct CoreError: Codable, Sendable {
    public let code: String
    public let message: String
    public let fix: String
    public let exit: Int
}

public struct CoreResponse {
    public let ok: Bool
    public let exit: Int
    public let result: Any?
    public let error: CoreError?

    public static func parse(_ data: Data) throws -> CoreResponse {
        guard let root = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw NSError(domain: "NFStu
