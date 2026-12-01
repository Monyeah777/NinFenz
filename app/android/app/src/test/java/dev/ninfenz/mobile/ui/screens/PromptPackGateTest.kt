package dev.ninfenz.mobile.ui.screens

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 提示词包试用闸门：Pro 不限，Free 前 3 次（与 FeaturePolicy 的 prompt.compile 配套）。 */
class PromptPackGateTest {

    @Test
    fun proIgnoresUsage() {
        assertTrue(promptTrialAllows(pro = true, used = 0))
        assertTrue(promptTrialAllows(pro = true, used = 999))
    }

    @Test
    fun freeAllowsFirstThreeUses() {
        assertTrue(promptTrialAllows(pro = false, used = 0))
        assertTrue(promptTrialAllows(pro = false, used = 1))
        assertTrue(promptTrialAllows(pro = false, used = 2))
    }

    @Test
    fun freeBlocksAfterThreeUses() {
        assertFalse(promptTrialAllows(pro = false, used = PROMPT_PACK_FREE_TRIES))
        assertFalse(promptTrialAllows(pro = false, used = PROMPT_PACK_FREE_TRIES + 5))
    }
}
