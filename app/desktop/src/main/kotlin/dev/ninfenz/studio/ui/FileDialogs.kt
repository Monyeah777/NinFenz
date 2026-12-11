package dev.ninfenz.studio.ui

import java.io.File
import javax.swing.JFileChooser
import javax.swing.filechooser.FileNameExtensionFilter

/** 极简 Swing 文件对话框（桌面读文件/选目录）。 */
object FileDialogs {

    fun openFile(title: String, vararg extensions: String): File? {
        val chooser = JFileChooser()
        chooser.dialogTitle = title
        chooser.fileSelectionMode = JFileChooser.FILES_ONLY
        if (extensions.isNotEmpty()) {
            chooser.fileFilter = FileNameExtensionFilter(extensions.joinToString(", "), *extensions)
        }
        return if (chooser.showOpenDialog(null) == JFileChooser.APPROVE_OPTION) chooser.selectedFile else null
    }

    fun openFiles(title: String, vararg extensions: String): List<File> {
        val chooser = JFileChooser()
        chooser.dialogTitle = title
        chooser.fileSelectionMode = JFileChooser.FILES_ONLY
        chooser.isMultiSelectionEnabled = true
        if (extensions.isNotEmpty()) {
            chooser.fileFilter = FileNameExtensionFilter(extensions.joinToString(", "), *extensions)
        }
        return if (chooser.showOpenDialog(null) == JFileChooser.APPROVE_OPTION) {
            chooser.selectedFiles?.toList() ?: emptyList()
        } else {
            emptyList()
        }
    }

    fun saveFile(title: String, defaultName: String, vararg extensions: String): File? {
        val chooser = JFileChooser()
        chooser.dialogTitle = title
        chooser.selectedFile = File(defaultName)
        if (extensions.isNotEmpty()) {
            chooser.fileFilter = FileNameExtensionFilter(extensions.joinToString(", "), *extensions)
        }
        return if (chooser.showSaveDialog(null) == JFileChooser.APPROVE_OPTION) chooser.selectedFile else null
    }

    fun openDirectory(title: String): File? {
        val chooser = JFileChooser()
        chooser.dialogTitle = title
        chooser.fileSelectionMode = JFileChooser.DIRECTORIES_ONLY
        return if (chooser.showOpenDialog(null) == JFileChooser.APPROVE_OPTION) chooser.selectedFile else null
    }
}
