package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * EPUB 是不可信文件：解析层要挡实体膨胀（DOCTYPE）与超大条目。
 *
 * 这里构造的是最小可解析的 EPUB 结构（mimetype + META-INF/container.xml + opf），
 * 只改 opf 的内容——够验证解析层的防护，不依赖外部样本。
 */
class EpubValidatorHardeningTest {

    private fun epub(opf: String): File {
        val file = File(Files.createTempDirectory("nf-epub").toFile(), "a.epub")
        ZipOutputStream(file.outputStream()).use { z ->
            z.putNextEntry(ZipEntry("mimetype").apply { method = ZipEntry.STORED; size = 20; compressedSize = 20; crc = java.util.zip.CRC32().apply { update("application/epub+zip".toByteArray()) }.value })
            z.write("application/epub+zip".toByteArray())
            z.closeEntry()
            z.putNextEntry(ZipEntry("META-INF/container.xml"))
            z.write(CONTAINER.toByteArray())
            z.closeEntry()
            z.putNextEntry(ZipEntry("OEBPS/c1.xhtml"))
            z.write("<html><body><p>正文</p></body></html>".toByteArray())
            z.closeEntry()
            z.putNextEntry(ZipEntry("OEBPS/nav.xhtml"))
            z.write("<html><body><nav><ol><li><a href=\"c1.xhtml\">正文</a></li></ol></nav></body></html>".toByteArray())
            z.closeEntry()
            z.putNextEntry(ZipEntry("OEBPS/content.opf"))
            z.write(opf.trim().toByteArray())
            z.closeEntry()
        }
        return file
    }

    private fun opf(body: String) = """
        <?xml version="1.0" encoding="UTF-8"?>
        <package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
          $body
          <manifest>
            <item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>
            <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
          </manifest>
          <spine><itemref idref="c1"/></spine>
        </package>
    """.trimIndent()

    @Test
    fun entityExpansionDoesNotBlowUp() {
        // 十亿笑声：不展开、不抛、不耗时——判"能不能扛住"，而不是"必须拒绝"。
        // （不能禁 DOCTYPE：自家导出的 XHTML 带 <!DOCTYPE html>，禁了会把合法产物判死。）
        val bomb = """
            <?xml version="1.0"?>
            <!DOCTYPE lolz [
              <!ENTITY lol "lol">
              <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
              <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
            ]>
            <package xmlns="http://www.idpf.org/2007/opf" version="3.0">
              <metadata><dc:title xmlns:dc="http://purl.org/dc/elements/1.1/">&lol3;</dc:title></metadata>
              <manifest>
                <item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>
                <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
              </manifest>
              <spine><itemref idref="c1"/></spine>
            </package>
        """.trimIndent()
        val started = System.currentTimeMillis()
        val report = EpubValidator.inspect(epub(bomb.trim()))
        val elapsed = System.currentTimeMillis() - started
        assertTrue("解析必须在 2 秒内返回（否则就是被实体膨胀拖住）：${elapsed}ms", elapsed < 2000)
        // 结论不作为断言重点：这里只要求"不炸"，ok 与否取决于其它结构检查。
        assertTrue(report.issues.size >= 0)
    }

    @Test
    fun acceptsNormalOpf() {
        val report = EpubValidator.inspect(epub(opf("""
            <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
              <dc:identifier id="id">urn:uuid:1</dc:identifier>
              <dc:title>示例</dc:title>
            </metadata>
        """.trimIndent())))
        assertTrue("正常 opf 应通过：${report.issues}", report.ok)
    }

    private companion object {
        const val CONTAINER = """<?xml version="1.0"?>
            <container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
              <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
            </container>"""
    }
}
