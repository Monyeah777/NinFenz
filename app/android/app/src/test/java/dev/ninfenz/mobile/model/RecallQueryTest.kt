package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.J
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 召回需求文本的拼法：带章节/槽位名、去重、硬截断。 */
class RecallQueryTest {

    private fun spec(): kotlinx.serialization.json.JsonObject = J.parseObject(
        """
        {
          "schema": "nf-md-spec/1",
          "id": "spec-longform", "title": "长文规范", "version": "1.0.0", "heading_level": 2,
          "sections": [
            {"id": "SEC-01", "title": "结论", "order": 1, "required": true, "slots": ["SLT-01"]},
            {"id": "SEC-02", "title": "论据分点", "order": 2, "required": true, "slots": ["SLT-02"]}
          ],
          "slots": [
            {"id": "SLT-01", "name": "一句话结论", "section": "SEC-01", "kind": "text", "required": true},
            {"id": "SLT-02", "name": "三条论据", "section": "SEC-02", "kind": "text", "required": true}
          ],
          "constraints": [], "acceptance": [], "references": [], "domain": "内容交付"
        }
        """.trimIndent(), "spec"
    )

    @Test
    fun includesTitleSectionsAndSlots() {
        val text = RecallQuery.needText("产品简报", spec())
        assertTrue(text.contains("产品简报"))
        assertTrue(text.contains("长文规范"))
        assertTrue(text.contains("结论"))
        assertTrue(text.contains("论据分点"))
        assertTrue(text.contains("三条论据"))
    }

    @Test
    fun doesNotRepeatProjectTitleWhenSpecTitleMatches() {
        val text = RecallQuery.needText("长文规范", spec())
        // 标题出现两次对召回没帮助，还会挤掉章节词
        assertEquals(1, Regex("长文规范").findAll(text).count())
    }

    @Test
    fun blanksAreSkipped() {
        val text = RecallQuery.needText("   ", spec())
        assertTrue(text.isNotBlank())
        assertTrue("不该以空格开头", !text.startsWith(" "))
    }

    @Test
    fun capsLengthSoRequestsStayReproducible() {
        val long = J.parseObject(
            """
            {"schema":"nf-md-spec/1","id":"s","title":"${"长".repeat(500)}","version":"1.0.0",
             "heading_level":2,"sections":[],"slots":[],"constraints":[],"acceptance":[],
             "references":[],"domain":"d"}
            """.trimIndent(), "spec"
        )
        val text = RecallQuery.needText("标题", long)
        assertTrue("必须硬截断：${text.length}", text.length <= RecallQuery.MAX_CHARS)
    }

    @Test
    fun nullSpecFallsBackToProjectTitle() {
        assertEquals("只有标题", RecallQuery.needText("只有标题", null))
    }
}
