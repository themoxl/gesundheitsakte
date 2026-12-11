package org.gesundheitsakte.mobile

import android.Manifest
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.MediaStore
import android.webkit.ValueCallback
import android.webkit.WebChromeClient.FileChooserParams
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import java.io.File

/**
 * Answers `<input type="file">` of the web app: files and gallery via the system picker, plus the
 * camera when images are accepted. Must be created in onCreate (registers activity results).
 */
class FileChooser(
    private val activity: AppCompatActivity,
    private val beforeLaunch: () -> Unit,
) {
    private var callback: ValueCallback<Array<Uri>>? = null
    private var pending: FileChooserParams? = null
    private var cameraFile: File? = null
    private var cameraUri: Uri? = null

    private val picker = activity.registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        deliver(it.resultCode, it.data)
    }

    private val cameraPermission = activity.registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val params = pending
        pending = null
        if (params != null) launch(params, withCamera = granted)
    }

    fun show(callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
        this.callback?.onReceiveValue(null) // a picker that never answered must not block the page
        this.callback = callback
        val wantsCamera = acceptsImages(params.acceptTypes)
        if (wantsCamera && !hasCameraPermission()) {
            pending = params
            cameraPermission.launch(Manifest.permission.CAMERA)
        } else {
            launch(params, withCamera = wantsCamera)
        }
        return true
    }

    private fun hasCameraPermission() =
        ContextCompat.checkSelfPermission(activity, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED

    private fun launch(params: FileChooserParams, withCamera: Boolean) {
        val camera = if (withCamera) cameraIntent() else null
        val intent = if (camera != null && params.isCaptureEnabled) {
            camera
        } else {
            val content = Intent(Intent.ACTION_GET_CONTENT).apply {
                addCategory(Intent.CATEGORY_OPENABLE)
                val mimes = mimeTypes(params.acceptTypes)
                type = mimes.singleOrNull() ?: "*/*"
                if (mimes.size > 1) putExtra(Intent.EXTRA_MIME_TYPES, mimes.toTypedArray())
                putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.mode == FileChooserParams.MODE_OPEN_MULTIPLE)
            }
            Intent.createChooser(content, activity.getString(R.string.choose_file)).apply {
                if (camera != null) putExtra(Intent.EXTRA_INITIAL_INTENTS, arrayOf(camera))
            }
        }
        try {
            beforeLaunch()
            picker.launch(intent)
        } catch (e: ActivityNotFoundException) {
            deliver(Activity.RESULT_CANCELED, null)
        }
    }

    private fun cameraIntent(): Intent? {
        val intent = Intent(MediaStore.ACTION_IMAGE_CAPTURE)
        if (intent.resolveActivity(activity.packageManager) == null) return null
        val dir = File(activity.cacheDir, "camera").apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() } // earlier photos were uploaded long ago
        val file = File(dir, "foto-${System.currentTimeMillis()}.jpg")
        val uri = FileProvider.getUriForFile(activity, "${activity.packageName}.files", file)
        cameraFile = file
        cameraUri = uri
        return intent.apply {
            putExtra(MediaStore.EXTRA_OUTPUT, uri)
            clipData = ClipData.newRawUri("", uri)
            addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
    }

    private fun deliver(resultCode: Int, data: Intent?) {
        val answer = callback ?: return
        callback = null
        val uris = mutableListOf<Uri>()
        if (resultCode == Activity.RESULT_OK) {
            data?.clipData?.let { clip -> for (i in 0 until clip.itemCount) clip.getItemAt(i).uri?.let(uris::add) }
            if (uris.isEmpty()) data?.data?.let(uris::add)
            if (uris.isEmpty()) {
                val file = cameraFile
                val uri = cameraUri
                if (file != null && uri != null && file.length() > 0) uris.add(uri)
            }
        }
        answer.onReceiveValue(uris.takeIf { it.isNotEmpty() }?.toTypedArray())
    }

    private companion object {
        /** Extensions the picker may filter by safely; anything else (csv, xml, zip …) shows all files. */
        val SAFE_EXTENSIONS = mapOf(
            "pdf" to "application/pdf",
            "jpg" to "image/jpeg",
            "jpeg" to "image/jpeg",
            "png" to "image/png",
            "webp" to "image/webp",
            "heic" to "image/heic",
        )

        fun entries(acceptTypes: Array<String>?): List<String> =
            acceptTypes.orEmpty().flatMap { it.split(',') }.map { it.trim().lowercase() }.filter { it.isNotEmpty() }

        fun acceptsImages(acceptTypes: Array<String>?): Boolean {
            val list = entries(acceptTypes)
            return list.isEmpty() || list.any { it == "*/*" || it.startsWith("image/") || SAFE_EXTENSIONS[it.removePrefix(".")]?.startsWith("image/") == true }
        }

        /** MIME types for the picker, or empty for "all files". */
        fun mimeTypes(acceptTypes: Array<String>?): List<String> {
            val result = mutableListOf<String>()
            for (entry in entries(acceptTypes)) {
                when {
                    entry == "*/*" -> return emptyList()
                    entry.contains('/') -> result.add(entry)
                    else -> result.add(SAFE_EXTENSIONS[entry.removePrefix(".")] ?: return emptyList())
                }
            }
            return result.distinct()
        }
    }
}
