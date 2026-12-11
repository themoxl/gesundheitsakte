package org.gesundheitsakte.mobile

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.widget.SwitchCompat
import androidx.core.content.ContextCompat
import androidx.core.view.isVisible
import androidx.core.widget.doAfterTextChanged
import java.util.concurrent.Executors

/** Server address and app lock. Shown on first start and from "Serveradresse ändern". */
class SetupActivity : AppCompatActivity() {
    private lateinit var address: EditText
    private lateinit var lock: SwitchCompat
    private lateinit var connect: Button
    private lateinit var status: TextView
    private lateinit var busy: ProgressBar
    private var confirmedHttp: String? = null
    private val executor = Executors.newSingleThreadExecutor()

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_setup)
        Insets.apply(findViewById(R.id.setup_root))

        val prefs = Prefs(this)
        address = findViewById(R.id.address)
        lock = findViewById(R.id.lock)
        connect = findViewById(R.id.connect)
        status = findViewById(R.id.status)
        busy = findViewById(R.id.busy)
        findViewById<TextView>(R.id.version).text = getString(R.string.setup_version, BuildConfig.VERSION_NAME)

        address.setText(prefs.server.orEmpty())
        val lockAvailable = AppLock.available(this)
        lock.isEnabled = lockAvailable
        lock.isChecked = lockAvailable && (prefs.server == null || prefs.lockEnabled) // on by default
        findViewById<TextView>(R.id.lock_unavailable).isVisible = !lockAvailable

        connect.setOnClickListener { submit() }
        address.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_GO) {
                submit()
                true
            } else {
                false
            }
        }
        address.doAfterTextChanged {
            if (confirmedHttp != null) {
                confirmedHttp = null
                connect.setText(R.string.setup_connect)
                status.isVisible = false
            }
        }
    }

    override fun onDestroy() {
        executor.shutdownNow()
        super.onDestroy()
    }

    private fun submit() {
        val base = ServerAddress.normalize(address.text.toString())
        if (base == null) {
            showStatus(getString(R.string.setup_invalid), error = true)
            return
        }
        if (base.startsWith("http://") && confirmedHttp != base) {
            confirmedHttp = base
            showStatus(getString(R.string.setup_http_warning), error = false)
            connect.setText(R.string.setup_connect_anyway)
            return
        }
        setBusy(true)
        executor.execute {
            val result = ServerCheck.check(this, base)
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                setBusy(false)
                when (result) {
                    is CheckResult.Ok -> open(base)
                    is CheckResult.Failed -> showStatus(result.message, error = true)
                }
            }
        }
    }

    private fun open(base: String) {
        val prefs = Prefs(this)
        prefs.server = base
        prefs.lockEnabled = lock.isEnabled && lock.isChecked
        startActivity(
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK),
        )
        finish()
    }

    private fun setBusy(on: Boolean) {
        busy.isVisible = on
        connect.isEnabled = !on
        address.isEnabled = !on
        if (on) showStatus(getString(R.string.setup_checking), error = false)
    }

    private fun showStatus(text: String, error: Boolean) {
        status.text = text
        status.setTextColor(ContextCompat.getColor(this, if (error) R.color.error else R.color.warn))
        status.isVisible = true
    }
}
