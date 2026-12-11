package dev.ninfenz.mobile.share

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.MediaStore
import androidx.core.content.FileProvider
import java.io.File

/**
 * A1 拍照捕获：把相机输出写到 cache/shared（FileProvider 授权范围），
 * 得到只读 URI 给拍照 App。不请求存储权限，不写外部存储。
 */
object PhotoCapture {
    fun newCaptureFile(context: Context): File {
        val dir = ShareExporter.sharedDir(context)
        val file = File(dir, "capture-" + System.currentTimeMillis() + ".jpg")
        file.createNewFile()
        return file
    }

    fun uriFor(context: Context, file: File): Uri =
        FileProvider.getUriForFile(context, ShareExporter.AUTHORITY, file)

    fun intent(context: Context, uri: Uri): Intent =
        Intent(MediaStore.ACTION_IMAGE_CAPTURE).apply {
            putExtra(MediaStore.EXTRA_OUTPUT, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        }

    fun isAvailable(context: Context): Boolean =
        intent(context, Uri.EMPTY).resolveActivity(context.packageManager) != null
}
