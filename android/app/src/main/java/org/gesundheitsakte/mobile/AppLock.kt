package org.gesundheitsakte.mobile

import android.content.Context
import android.os.Build
import android.os.SystemClock
import android.view.View
import androidx.appcompat.app.AppCompatActivity
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_WEAK
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.core.view.isVisible

/**
 * Optional app lock with fingerprint/face or the device's screen lock. Locks on start and after
 * [TIMEOUT_MS] in the background. Leaving for the file picker or the camera does not count.
 */
class AppLock(private val activity: AppCompatActivity, private val cover: View) {
    private var locked = true
    private var leftAt = 0L
    private var prompting = false

    /** Set right before the app itself opens the file picker or camera. */
    var openingPicker = false

    private val enabled: Boolean
        get() = Prefs(activity).lockEnabled && available(activity)

    fun onCreate() {
        cover.isVisible = enabled // covered from the first frame, not only after onStart
        if (enabled && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            activity.setRecentsScreenshotEnabled(false) // no health data in the recent-apps preview
        }
    }

    fun onStart() {
        if (!enabled) {
            locked = false
            cover.isVisible = false
            return
        }
        if (openingPicker) {
            openingPicker = false
        } else if (leftAt != 0L && SystemClock.elapsedRealtime() - leftAt > TIMEOUT_MS) {
            locked = true
        }
        cover.isVisible = locked
        if (locked) prompt()
    }

    fun onStop() {
        if (!openingPicker) leftAt = SystemClock.elapsedRealtime()
    }

    fun prompt() {
        if (prompting || !locked) return
        prompting = true
        val info = BiometricPrompt.PromptInfo.Builder()
            .setTitle(activity.getString(R.string.lock_title))
            .setSubtitle(activity.getString(R.string.lock_subtitle))
            .setAllowedAuthenticators(AUTHENTICATORS)
            .build()
        val callback = object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                prompting = false
                locked = false
                cover.isVisible = false
            }

            override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                prompting = false // the cover stays; its button starts a new attempt
            }
        }
        BiometricPrompt(activity, ContextCompat.getMainExecutor(activity), callback).authenticate(info)
    }

    companion object {
        private const val TIMEOUT_MS = 2 * 60 * 1000L
        private const val AUTHENTICATORS = BIOMETRIC_WEAK or DEVICE_CREDENTIAL

        fun available(context: Context): Boolean =
            BiometricManager.from(context).canAuthenticate(AUTHENTICATORS) == BiometricManager.BIOMETRIC_SUCCESS
    }
}
