package dev.ninfenz.studio.live

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class JavaRunnerTest {
    @Test
    fun runsSourceFile() {
        val out = JavaRunner().run("public class Revenue { public static void main(String[] a) { System.out.println(\"ok\"); } }")
        assertEquals(0, out.exit)
        assertTrue(out.stdout.contains("ok"))
    }

    @Test
    fun timeoutIsReported() {
        val out = JavaRunner(timeoutSeconds = 1).run(
            "public class Revenue { public static void main(String[] a) throws Exception { Thread.sleep(5000); } }"
        )
        assertTrue(out.timedOut)
    }

    @Test
    fun nonZeroExitIsReported() {
        val out = JavaRunner().run("public class Revenue { public static void main(String[] a) { throw new RuntimeException(\"bad\"); } }")
        assertTrue(out.exit != 0)
    }
}
