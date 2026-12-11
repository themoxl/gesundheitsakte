package org.gesundheitsakte.mobile

import android.app.Activity
import android.app.DownloadManager
import android.content.ContentValues
import android.content.Context
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import android.webkit.CookieManager
import android.webkit.URLUtil
import android.webkit.WebView
import android.widget.Toast
import androidx.core.net.toUri
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject
import java.io.IOException
import java.net.URLDecoder

/**
 * Downloads from the web app into the phone's Downloads folder:
 * - regular links (e.g. "Original herunterladen") through the system download manager, with the session cookie;
 * - files the page builds itself (blob: links, e.g. JSON exports) through a small bridge that is only
 *   available to pages of the configured server.
 */
object Downloads {
    private const val BRIDGE = "GesundheitsakteApp"

    fun start(activity: Activity, url: String, userAgent: String?, contentDisposition: String?, mimeType: String?) {
        if (!url.startsWith("https://") && !url.startsWith("http://")) return // blob:/data: go through the bridge
        val name = fileName(url, contentDisposition, mimeType)
        try {
            val request = DownloadManager.Request(url.toUri()).apply {
                if (!mimeType.isNullOrEmpty()) setMimeType(mimeType)
                CookieManager.getInstance().getCookie(url)?.let { addRequestHeader("Cookie", it) }
                if (!userAgent.isNullOrEmpty()) addRequestHeader("User-Agent", userAgent)
                setTitle(name)
                setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name)
            }
            (activity.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(request)
            Toast.makeText(activity, activity.getString(R.string.download_started, name), Toast.LENGTH_SHORT).show()
        } catch (e: Exception) {
            Toast.makeText(activity, R.string.download_failed, Toast.LENGTH_LONG).show()
        }
    }

    fun installBlobBridge(activity: Activity, web: WebView, origin: String) {
        val rules = setOf(origin)
        try {
            if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER) &&
                WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)
            ) {
                WebViewCompat.addWebMessageListener(web, BRIDGE, rules) { _, message, _, isMainFrame, _ ->
                    val text = message.data
                    if (isMainFrame && text != null) save(activity, text)
                }
                WebViewCompat.addDocumentStartJavaScript(web, SCRIPT, rules)
            }
        } catch (e: IllegalArgumentException) {
            // Origin rule not accepted by this WebView: page-built downloads stay unavailable.
        }
    }

    private fun save(activity: Activity, json: String) {
        Thread {
            val saved = try {
                val obj = JSONObject(json)
                val name = safeName(obj.optString("name"))
                val type = obj.optString("type").ifEmpty { "application/octet-stream" }
                val bytes = Base64.decode(obj.getString("data"), Base64.DEFAULT)
                val resolver = activity.contentResolver
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, name)
                    put(MediaStore.Downloads.MIME_TYPE, type)
                    put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
                    put(MediaStore.Downloads.IS_PENDING, 1)
                }
                val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: throw IOException("insert")
                (resolver.openOutputStream(uri) ?: throw IOException("open")).use { it.write(bytes) }
                values.clear()
                values.put(MediaStore.Downloads.IS_PENDING, 0)
                resolver.update(uri, values, null, null)
                name
            } catch (e: Exception) {
                null
            }
            activity.runOnUiThread {
                if (saved != null) {
                    Toast.makeText(activity, activity.getString(R.string.download_saved, saved), Toast.LENGTH_LONG).show()
                } else {
                    Toast.makeText(activity, R.string.download_failed, Toast.LENGTH_LONG).show()
                }
            }
        }.start()
    }

    /**
     * The server sends `attachment; filename="ascii"; filename*=UTF-8''Befund%20M%C3%A4rz.pdf` (RFC 6266).
     * URLUtil only understands a lone `filename=` at the end, so read `filename*` first.
     */
    private fun fileName(url: String, contentDisposition: String?, mimeType: String?): String {
        val header = contentDisposition.orEmpty()
        val extended = Regex("filename\\*\\s*=\\s*([^']*)'[^']*'([^;]+)", RegexOption.IGNORE_CASE).find(header)
        if (extended != null) {
            val charset = extended.groupValues[1].ifBlank { "UTF-8" }
            val decoded = runCatching { URLDecoder.decode(extended.groupValues[2].trim().replace("+", "%2B"), charset) }.getOrNull()
            if (!decoded.isNullOrBlank()) return safeName(decoded)
        }
        val quoted = Regex("filename\\s*=\\s*\"([^\"]+)\"", RegexOption.IGNORE_CASE).find(header)
        if (quoted != null) return safeName(quoted.groupValues[1])
        return safeName(URLUtil.guessFileName(url, contentDisposition, mimeType))
    }

    private fun safeName(name: String?): String =
        name.orEmpty().replace(Regex("[\\\\/:*?\"<>|\\p{Cntrl}]"), "_").trim().trimStart('.').ifEmpty { "download" }

    /** Runs at document start on pages of the server only (see the origin rule above). */
    private val SCRIPT = """
        (function () {
          if (window.__gesundheitsakteDownloads) return;
          window.__gesundheitsakteDownloads = true;
          var bridge = window.GesundheitsakteApp;
          if (!bridge) return;
          // Remember the Blob behind each blob: URL. Reading it back with fetch() is blocked by the
          // page's CSP (connect-src 'self'), so the blob is read directly instead.
          var blobs = new Map();
          var create = URL.createObjectURL.bind(URL);
          URL.createObjectURL = function (object) {
            var url = create(object);
            if (object instanceof Blob) blobs.set(url, object);
            return url;
          };
          // Pages revoke the URL right after click(); keep it alive until the app has read it.
          var revoke = URL.revokeObjectURL.bind(URL);
          URL.revokeObjectURL = function (url) {
            setTimeout(function () { blobs.delete(url); revoke(url); }, 60000);
          };
          function save(link) {
            var blob = blobs.get(link.href || '');
            if (!blob) return false;
            var name = link.getAttribute('download') || 'download';
            var reader = new FileReader();
            reader.onload = function () {
              var data = String(reader.result);
              bridge.postMessage(JSON.stringify({ name: name, type: blob.type, data: data.slice(data.indexOf(',') + 1) }));
            };
            reader.readAsDataURL(blob);
            return true;
          }
          var click = HTMLAnchorElement.prototype.click;
          HTMLAnchorElement.prototype.click = function () {
            if (this.hasAttribute('download') && save(this)) return;
            return click.apply(this, arguments);
          };
          document.addEventListener('click', function (event) {
            var link = event.target && event.target.closest ? event.target.closest('a[download]') : null;
            if (link && save(link)) event.preventDefault();
          }, true);
        })();
    """.trimIndent()
}
