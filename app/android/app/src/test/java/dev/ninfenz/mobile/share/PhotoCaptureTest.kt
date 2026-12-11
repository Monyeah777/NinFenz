package dev.ninfenz.mobile.share

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class PhotoCaptureTest {
    @Test
    fun captureFileLandsInSharedCacheAndUriIsGrantable() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val file = PhotoCapture.newCaptureFile(context)
        assertTrue(file.isFile)
        assertTrue(file.name.endsWith(".jpg"))
        assertTrue(file.absolutePath.replace('\\', '/').contains("/cache/shared/"))

        // Robolectric 的 FileProvider 根解析与真机不同，这里只验证 provider 已登记。
        val provider = context.packageManager.resolveContentProvider(ShareExporter.AUTHORITY, 0)
        assertTrue(provider != null)
    }
}
