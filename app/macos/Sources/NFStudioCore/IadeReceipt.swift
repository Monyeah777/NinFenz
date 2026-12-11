import Foundation
import CryptoKit

public struct IadeReceipt {
    public let object: [String: Any]
    public let path: String
}

/// 本机 Ed25519 签名；只证明字节由本机钥匙签过，不是第三方身份。
public final class IadeSigningService {
    private let keyDir: URL
    private let privateFile: URL
    private let publicFile: URL
    private var privateKey: Curve25519.Signing.PrivateKey?

    public init(home: URL) {
        keyDir = home.appendingPathComponent("iade/keys")
        privateFile = keyDir.appendingPathComponent("ed25519-private.pk8")
        publicFile = keyDir.appendingPathComponent("ed25519-public.x509")
    }

    private func loadOrCreate() throws -> Curve25519.Signing.PrivateKey {
        if let privateKey { return privateKey }
        try FileManager.default.createDirectory(at: keyDir, withIntermediateDirectories: true)
        if let data = FileManager.default.contents(atPath: privateFile.path),
           let seed = Self.rawKey(data),
           let key = try? Curve25519.Signing.PrivateKey(rawRepresentation: seed) {
            privateKey = key
            return key
        }
        let key = Curve25519.Signing.PrivateKey()
        try Self.privateDer(key.rawRepresentation).write(to: privateFile, options: .atomic)
        try Self.publicDer(key.publicKey.rawRepresentation).write(to: publicFile, options: .atomic)
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: privateFile.path)
        try? FileManager.default.setAttributes([.posixPermissions: 0o644], ofItemAtPath: publicFile.path)
        privateKey = key
        return key
    }

    public func publicKeyBase64() throws -> String {
        if let data = FileManager.default.contents(atPath: publicFile.path), Self.rawKey(data) != nil {
            return data.base64EncodedString()
        }
        return try Self.publicDer(loadOrCreate().publicKey.rawRepresentation).base64EncodedString()
    }

    private static func rawKey(_ data: Data) -> Data? {
        let bytes = [UInt8](data)
        if bytes.count == 32 { return data }
        if bytes.count == 48 { return Data(bytes.suffix(32)) }
        if bytes.count == 44 { return Data(bytes.suffix(32)) }
        return nil
    }

    private static func privateDer(_ raw: Data) -> Data {
        Data([0x30, 0x2e, 0x02, 0x01, 0x00, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x04, 0x22, 0x04, 0x20]) + raw
    }

    private static func publicDer(_ raw: Data) -> Data {
        Data([0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x03, 0x21, 0x00]) + raw
    }

    public func sign(_ payload: Data) throws -> String {
        try loadOrCreate().signature(for: payload).base64EncodedString()
    }

    public func verify(payload: Data, signatureBase64: String, publicKeyBase64: String) -> Bool {
        guard let signature = Data(base64Encoded: signatureBase64),
              let publicData = Data(base64Encoded: publicKeyBase64),
              let raw = Self.rawKey(publicData),
              let publicKey = try? Curve25519.Signing.PublicKey(rawRepresentation: raw) else { return false }
        return publicKey.isValidSignature(signature, for: payload)
    }
}

/// nf-iade-receipt/1：操作/资产回执。
public final class IadeReceiptService {
    private let home: URL
    private let signing: IadeSigningService
    private let dir: URL

    public init(home: URL, signing: IadeSigningService? = nil) {
        self.home = home
        self.signing = signing ?? IadeSigningService(home: home)
        self.dir = home.appendingPathComponent("iade/receipts")
    }

    public func create(subjectDigest: String, operation: String, actor: String) throws -> IadeReceipt {
        guard subjectDigest.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil else {
            throw NSError(domain: "NFStudioCore", code: 1, userInfo: [NSLocalizedDescriptionKey: "subject_digest 非法"])
        }
        guard !operation.isEmpty, !actor.isEmpty else {
            throw NSError(domain: "NFStudioCore", code: 1, userInfo: [NSLocalizedDescriptionKey: "operation/actor 不能为空"])
        }
        let payload: [String: Any] = [
            "schema": "nf-iade-receipt/1",
            "id": "r_" + UUID().uuidString,
            "subject_digest": subjectDigest,
            "operation": operation,
            "actor": actor,
            "created_at": ISO8601DateFormatter().string(from: Date()),
            "payload_digest": sha256Hex((subjectDigest + "\n" + operation + "\n" + actor).data(using: .utf8)!)
        ]
        let signature = try signing.sign(Data(signingText(payload).utf8))
        var receipt = payload
        receipt["signature"] = signature
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let id = payload["id"] as! String
        let path = dir.appendingPathComponent("\(id).json")
        let data = try JSONSerialization.data(withJSONObject: receipt, options: [.prettyPrinted, .sortedKeys])
        try data.write(to: path, options: .atomic)
        return IadeReceipt(object: receipt, path: path.path)
    }

    public func verify(_ receipt: [String: Any]) throws -> Bool {
        guard let signature = receipt["signature"] as? String,
              let subject = receipt["subject_digest"] as? String,
              let operation = receipt["operation"] as? String,
              let actor = receipt["actor"] as? String,
              let expected = receipt["payload_digest"] as? String else { return false }
        let actual = sha256Hex((subject + "\n" + operation + "\n" + actor).data(using: .utf8)!)
        guard expected == actual else { return false }
        var payload = receipt
        payload.removeValue(forKey: "signature")
        return signing.verify(payload: Data(signingText(payload).utf8), signatureBase64: signature, publicKeyBase64: try signing.publicKeyBase64())
    }

    private func signingText(_ receipt: [String: Any]) -> String {
        ["schema", "id", "subject_digest", "operation", "actor", "created_at", "payload_digest"]
            .map { receipt[$0] as? String ?? "" }
            .joined(separator: "\n")
    }

    private func sha256Hex(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
}
