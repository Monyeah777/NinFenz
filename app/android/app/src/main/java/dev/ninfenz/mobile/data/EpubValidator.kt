package dev.ninfenz.mobile.data

import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import javax.xml.parsers.DocumentBuilderFactory
import org.w3c.dom.Element

/** EPUB 结构自检：mimetype/container/OPF/nav/章节引用与 XHTML 可解析性。 */
object EpubValidator {
    private const val MAX_XML_BYTES = 8 * 1024 * 1024

    data class Result(val ok: Boolean, val message: String, val issues: List<String>)

    fun inspect(file: File): Result {
        if (!file.isFile) return Result(false, "EPUB 不存在", listOf("missing file"))
        val issues = mutableListOf<String>()
        try {
            ZipFile(file).use { zip ->
                checkMimetype(zip, issues)
                checkContainer(zip, issues)
            }
        } catch (t: Throwable) {
            return Result(false, "EPUB 解析失败：" + (t.message ?: t.javaClass.simpleName), issues + t.javaClass.simpleName)
        }
        return Result(issues.isEmpty(), if (issues.isEmpty()) "EPUB 结构校验通过" else issues.first(), issues)
    }

    private fun checkMimetype(zip: ZipFile, issues: MutableList<String>) {
        val entries = zip.entries().toList()
        if (entries.isEmpty() || entries.first().name != "mimetype") issues.add("mimetype 不是第一个条目")
        val mime = zip.getEntry("mimetype")
        if (mime == null) issues.add("缺少 mimetype")
        else {
            if (mime.method != ZipEntry.STORED) issues.add("mimetype 未使用 STORED")
            val text = zip.getInputStream(mime).bufferedReader().readText()
            if (text != "application/epub+zip") issues.add("mimetype 内容错误")
        }
    }

    private fun checkContainer(zip: ZipFile, issues: MutableList<String>) {
        val container = zip.getEntry("META-INF/container.xml")
        if (container == null) issues.add("缺少 container.xml")
        else {
            val doc = parse(zip, container)
            if (doc == null) issues.add("container.xml 不是合法 XML")
            else checkRootfile(zip, doc, issues)
        }
    }

    private fun checkRootfile(zip: ZipFile, doc: org.w3c.dom.Document, issues: MutableList<String>) {
        val roots = doc.getElementsByTagName("rootfile")
        if (roots.length == 0) issues.add("container 无 rootfile")
        else {
            val path = (roots.item(0) as Element).getAttribute("full-path")
            val opf = zip.getEntry(path)
            if (opf == null) issues.add("OPF 不存在：" + path)
            else checkOpf(zip, opf, issues)
        }
    }

    private fun checkOpf(zip: ZipFile, opf: ZipEntry, issues: MutableList<String>) {
        val doc = parse(zip, opf)
        if (doc == null) { issues.add("OPF 不是合法 XML"); return }
        val items = doc.getElementsByTagName("item")
        val ids = mutableSetOf<String>()
        val hrefs = mutableSetOf<String>()
        var nav = false
        for (i in 0 until items.length) {
            val e = items.item(i) as Element
            if (checkOpfItem(zip, e, issues, ids, hrefs)) nav = true
        }
        if (!nav) issues.add("OPF 缺少 nav 项")
        checkSpine(doc, issues, ids)
        if (hrefs.isEmpty()) issues.add("manifest 为空")
    }

    private fun checkOpfItem(
        zip: ZipFile,
        e: Element,
        issues: MutableList<String>,
        ids: MutableSet<String>,
        hrefs: MutableSet<String>
    ): Boolean {
        val id = e.getAttribute("id")
        val href = e.getAttribute("href")
        ids.add(id)
        hrefs.add(href)
        val nav = e.getAttribute("properties").split(' ').contains("nav")
        if (href.isBlank() || href.contains("..") || href.startsWith("/")) {
            issues.add("OPF 非法 href：" + href)
        } else if (zip.getEntry("OEBPS/" + href) == null) {
            issues.add("OPF 引用不存在：" + href)
        } else {
            val entry = zip.getEntry("OEBPS/" + href)
            if (href.endsWith(".xhtml") && parse(zip, entry) == null) issues.add("XHTML 解析失败：" + href)
        }
        return nav
    }

    private fun checkSpine(doc: org.w3c.dom.Document, issues: MutableList<String>, ids: MutableSet<String>) {
        val refs = doc.getElementsByTagName("itemref")
        if (refs.length == 0) issues.add("spine 为空")
        for (i in 0 until refs.length) {
            val idref = (refs.item(i) as Element).getAttribute("idref")
            if (idref !in ids) issues.add("spine 引用不存在：" + idref)
        }
    }

    /** 单个 XML 条目上限：EPUB 的 opf/ncx 正常只有几十 KB，给到 8MB 已经极宽。 */
    private fun readLimited(input: java.io.InputStream, max: Int): ByteArray {
        val out = java.io.ByteArrayOutputStream()
        val buf = ByteArray(16 * 1024)
        var read = 0
        while (true) {
            val n = input.read(buf)
            if (n < 0) break
            read += n
            require(read <= max) { "EPUB 条目过大" }
            out.write(buf, 0, n)
        }
        return out.toByteArray()
    }

    private fun parse(zip: ZipFile, entry: ZipEntry) = try {
        val factory = DocumentBuilderFactory.newInstance().apply { isNamespaceAware = true }
        // EPUB 是不可信文件：禁外部实体、禁实体展开（挡十亿笑声那类膨胀）、限条目大小。
        // 注意不能禁 DOCTYPE：自家导出的 XHTML 带 `<!DOCTYPE html>`，禁了会把合法产物判死。
        runCatching { factory.setFeature("http://xml.org/sax/features/external-general-entities", false) }
        runCatching { factory.setFeature("http://xml.org/sax/features/external-parameter-entities", false) }
        runCatching { factory.setFeature("http://apache.org/xml/features/nonvalidating/load-external-dtd", false) }
        runCatching { factory.setFeature(javax.xml.XMLConstants.FEATURE_SECURE_PROCESSING, true) }
        runCatching { factory.isExpandEntityReferences = false }
        val bytes = zip.getInputStream(entry).use { readLimited(it, MAX_XML_BYTES) }
        factory.newDocumentBuilder().parse(java.io.ByteArrayInputStream(bytes))
    } catch (t: Throwable) {
        null
    }
}
