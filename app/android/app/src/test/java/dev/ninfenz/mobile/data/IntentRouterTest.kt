package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** C1 V2：本地意图路由（一句话 → 动作），离线规则、可解释。 */
class IntentRouterTest {

    @Test
    fun routesEachActionByKeyword() {
        assertEquals(IntentRouter.Kind.WRITE, IntentRouter.route("开始写一篇短文").kind)
        assertEquals(IntentRouter.Kind.CONTINUE, IntentRouter.route("继续上次那篇").kind)
        assertEquals(IntentRouter.Kind.IMPORT, IntentRouter.route("从素材开始").kind)
        assertEquals(IntentRouter.Kind.SEARCH, IntentRouter.route("搜索一下灯").kind)
        assertEquals(IntentRouter.Kind.TEMPLATES, IntentRouter.route("用模板建稿").kind)
        assertEquals(IntentRouter.Kind.EXPORT, IntentRouter.route("导出成 docx").kind)
        assertEquals(IntentRouter.Kind.READ, IntentRouter.route("读一下这篇").kind)
    }

    @Test
    fun moreSpecificActionWinsOverGenericWrite() {
        // 「继续写」里也有「写」，但 CONTINUE 规则在前。
        assertEquals(IntentRouter.Kind.CONTINUE, IntentRouter.route("继续写刚才那章").kind)
        assertEquals(IntentRouter.Kind.EXPORT, IntentRouter.route("写完了，导出吧").kind)
    }

    @Test
    fun unknownFallsBackToWriteWithoutGuessing() {
        val r = IntentRouter.route("夜里的灯灭了，她回头。")
        assertEquals(IntentRouter.Kind.WRITE, r.kind)
        assertTrue(r.fallback)
        assertEquals("", r.signal)
    }

    @Test
    fun emptyIsUnknownAndDeterministic() {
        assertEquals(IntentRouter.Kind.UNKNOWN, IntentRouter.route("   ").kind)
        val a = IntentRouter.route("搜索灯")
        val b = IntentRouter.route("搜索灯")
        assertEquals(a, b)
        assertFalse(a.fallback)
        assertTrue(a.confidence >= IntentRouter.STRONG)
    }
}
