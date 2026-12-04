package dev.ninfenz.mobile.data

import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction
import java.nio.charset.StandardCharsets

/**
 * D1：把用户从 SAF 选中的文件字节安全地读成文本。
 *
 * 规则（宁可拒绝，不猜）：
 * - 空文件 / 超过 512KB → null；
 * - 去掉 UTF-8 BOM（Windows 编辑器常见）；
 * - **严格** UTF-8 解码，遇到非法字节序列 → null（不做替换字符降级）；
 * - 解码后全空白 → null；
 * - 控制字符占比 >5% 视为误选的二进制文件 → null。
 *
 * 只做字节→文本；JSON 解析由调用方负责，这样「读不出」和「不是合法 JSON」能分开报错。
 */
object TraceFileLoader {
    const val MAX_BYTES: Int = 512 * 1024
    private val BOM = byteArrayOf(0xEF.toByte(), 0xBB.toByte(), 0xBF.toByte())

    fun decode(bytes: ByteArray): String? {
        if (bytes.isEmpty() || bytes.size > MAX_BYTES) return null
        val body = if (hasBom(bytes)) bytes.copyOfRange(BOM.size, bytes.size) else bytes
        if (body.isEmpty()) return null
        val text = try {
            StandardCharsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(body))
                .toString()
        } catch (e: CharacterCodingException) {
            return null
        }
        if (text.isBlank()) return null
        if (looksBinary(text)) return null
        return text
    }

    private fun hasBom(bytes: ByteArray): Boolean =
        bytes.size >= BOM.size &&
            bytes[0] == BOM[0] && bytes[1] == BOM[1] && bytes[2] == BOM[2]

    private fun looksBinary(text: String): Boolean {
        var control = 0
        var total = 0
        for (ch in text) {
            total++
            if (ch.code < 0x20 && ch != '\n' && ch != '\r' && ch != '\t') control++
        }
        return total > 0 && control * 20 > total
    }
}
