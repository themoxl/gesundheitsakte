package org.gesundheitsakte.mobile

import android.content.Context
import androidx.core.content.edit

/** The app's only settings: server address and app lock. */
class Prefs(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("einstellungen", Context.MODE_PRIVATE)

    var server: String?
        get() = prefs.getString(KEY_SERVER, null)
        set(value) = prefs.edit { putString(KEY_SERVER, value) }

    var lockEnabled: Boolean
        get() = prefs.getBoolean(KEY_LOCK, false)
        set(value) = prefs.edit { putBoolean(KEY_LOCK, value) }

    private companion object {
        const val KEY_SERVER = "server"
        const val KEY_LOCK = "app_lock"
    }
}
