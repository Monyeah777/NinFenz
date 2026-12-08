package dev.ninfenz.studio.production

import java.io.File
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

/**
 * 本地 Ed25519 资产签名。
 *
 * 私钥只在本机 ~/NFStudio/iade/keys/；签名只证明"这些字节由本机这把钥匙签过"，
 * 不等于第三方身份背书，也不等于内容为真。
 */
class IadeSigningService(private val home: File) {
    private val keyDir = File(File(home, "iade"), "keys")
    private val privateFile = File(keyDir, "ed25519-private.pk8")
    private val publicFile = File(keyDir, "ed25519-public.x509")

    fun publicKeyBase64(): String = Base64.getEncoder().encodeToString(loadOrCreate().public.encoded)

    fun fingerprint(): String =
        MessageDigest.getInstance("SHA-256").digest(loadOrCreate().public.encoded)
            .joinToString("") { "%02x".format(it.toInt() and 0xff) }

    fun sign(payload: ByteArray): String {
        val key = loadOrCreate()
        val sig = Signature.getInstance("Ed25519")
        sig.initSign(key.private)
        sig.update(payload)
        return Base64.getEncoder().encodeToString(sig.sign())
    }

    fun verify(payload: ByteArray, signatureB64: String, publicKeyB64: String): Boolean {
        return runCatching {
            val pub = KeyFactory.getInstance("Ed25519").generatePublic(
                X509EncodedKeySpec(Base64.getDecoder().decode(publicKeyB64))
            )
            val sig = Signature.getInstance("Ed25519")
            sig.initVerify(pub)
            sig.update(payload)
            sig.verify(Base64.getDecoder().decode(signatureB64))
        }.getOrDefault(false)
    }

    private fun loadOrCreate(): KeyPair {
        keyDir.mkdirs()
        if (privateFile.isFile && publicFile.isFile) {
            runCatching {
                val kf = KeyFactory.getInstance("Ed25519")
                val priv = kf.generatePrivate(PKCS8EncodedKeySpec(privateFile.readBytes()))
                val pub = kf.generatePublic(X509EncodedKeySpec(publicFile.readBytes()))
                return KeyPair(pub, priv)
            }
        }
        val generated = KeyPairGenerator.getInstance("Ed25519").generateKeyPair()
        privateFile.writeBytes(generated.private.encoded)
        publicFile.writeBytes(generated.public.encoded)
        runCatching {
            privateFile.setReadable(false, false)
            privateFile.setReadable(true, true)
        }
        return generated
    }
}
