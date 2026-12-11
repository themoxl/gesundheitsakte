package org.gesundheitsakte.mobile

import android.Manifest
import android.annotation.SuppressLint
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Color
import android.net.Uri
import android.net.http.SslError
import android.os.Bundle
import android.view.View
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.SslErrorHandler
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.isVisible

/** The web app of the configured server, full screen. */
class MainActivity : AppCompatActivity() {
    private lateinit var base: String
    private lateinit var origin: String
    private lateinit var web: WebView
    private lateinit var progress: ProgressBar
    private lateinit var errorPanel: View
    private lateinit var errorDetail: TextView
    private lateinit var files: FileChooser
    private lateinit var lock: AppLock
    private var pendingPermission: PermissionRequest? = null

    private val cameraForPage = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val request = pendingPermission ?: return@registerForActivityResult
        pendingPermission = null
        if (granted) request.grant(arrayOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE)) else request.deny()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
        super.onCreate(savedInstanceState)
        val server = Prefs(this).server
        val serverOrigin = server?.let(ServerAddress::origin)
        if (server == null || serverOrigin == null) {
            startActivity(Intent(this, SetupActivity::class.java))
            finish()
            return
        }
        base = server
        origin = serverOrigin

        setContentView(R.layout.activity_main)
        Insets.apply(findViewById(R.id.main_root))
        web = findViewById(R.id.web)
        progress = findViewById(R.id.progress)
        errorPanel = findViewById(R.id.error_panel)
        errorDetail = findViewById(R.id.error_detail)
        files = FileChooser(this) { lock.openingPicker = true }
        lock = AppLock(this, findViewById(R.id.lock_panel))
        lock.onCreate()

        findViewById<Button>(R.id.error_retry).setOnClickListener { retry() }
        findViewById<Button>(R.id.error_settings).setOnClickListener { openSettings() }
        findViewById<Button>(R.id.lock_unlock).setOnClickListener { lock.prompt() }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (!errorPanel.isVisible && web.canGoBack()) {
                    web.goBack()
                } else {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                    isEnabled = true
                }
            }
        })

        setUpWebView()
        web.loadUrl(base)
    }

    override fun onStart() {
        super.onStart()
        if (::lock.isInitialized) lock.onStart()
    }

    override fun onResume() {
        super.onResume()
        if (::web.isInitialized) web.onResume()
    }

    override fun onPause() {
        if (::web.isInitialized) web.onPause()
        CookieManager.getInstance().flush()
        super.onPause()
    }

    override fun onStop() {
        if (::lock.isInitialized) lock.onStop()
        super.onStop()
    }

    override fun onDestroy() {
        if (::web.isInitialized) {
            web.stopLoading()
            web.destroy()
        }
        super.onDestroy()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setUpWebView() {
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        CookieManager.getInstance().setAcceptCookie(true)
        with(web.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mediaPlaybackRequiresUserGesture = true
            javaScriptCanOpenWindowsAutomatically = false
            setSupportMultipleWindows(false)
            userAgentString = "$userAgentString GesundheitsakteApp/${BuildConfig.VERSION_NAME}"
        }
        web.webViewClient = Client()
        web.webChromeClient = Chrome()
        web.setDownloadListener { url, userAgent, contentDisposition, mimeType, _ ->
            Downloads.start(this, url, userAgent, contentDisposition, mimeType)
        }
        Downloads.installBlobBridge(this, web, origin)
    }

    private fun isOwn(url: String) = ServerAddress.origin(url) == origin

    private fun retry() {
        errorPanel.isVisible = false
        web.visibility = View.VISIBLE
        val current = web.url
        if (current == null || !isOwn(current)) web.loadUrl(base) else web.reload()
    }

    private fun showError(detail: String?) {
        errorDetail.text = detail.orEmpty()
        errorDetail.isVisible = !detail.isNullOrBlank()
        errorPanel.isVisible = true
        web.visibility = View.INVISIBLE
        progress.isVisible = false
    }

    private fun openSettings() {
        startActivity(Intent(this, SetupActivity::class.java))
    }

    private fun openExternally(uri: Uri) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, uri))
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(this, R.string.no_app_for_link, Toast.LENGTH_SHORT).show()
        }
    }

    private inner class Client : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val url = request.url
            if (isOwn(url.toString())) return false
            openExternally(url) // other sites, mail and phone links leave the app
            return true
        }

        override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
            progress.isVisible = true
        }

        override fun onPageFinished(view: WebView, url: String) {
            progress.isVisible = false
            CookieManager.getInstance().flush()
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) showError(error.description?.toString())
        }

        @SuppressLint("WebViewClientOnReceivedSslError")
        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
            handler.cancel() // never accept an invalid certificate
            if (isOwn(error.url)) showError(getString(R.string.error_certificate))
        }
    }

    private inner class Chrome : WebChromeClient() {
        override fun onShowFileChooser(
            view: WebView,
            callback: ValueCallback<Array<Uri>>,
            params: FileChooserParams,
        ): Boolean = files.show(callback, params)

        override fun onPermissionRequest(request: PermissionRequest) {
            val camera = PermissionRequest.RESOURCE_VIDEO_CAPTURE
            if (!isOwn(request.origin.toString()) || camera !in request.resources) {
                request.deny()
                return
            }
            if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                request.grant(arrayOf(camera))
            } else {
                pendingPermission?.deny()
                pendingPermission = request
                cameraForPage.launch(Manifest.permission.CAMERA)
            }
        }

        override fun onProgressChanged(view: WebView, newProgress: Int) {
            progress.progress = newProgress
        }
    }
}
