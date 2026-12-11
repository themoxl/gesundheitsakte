package org.gesundheitsakte.mobile

import android.content.Context
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import javax.net.ssl.SSLException

sealed interface CheckResult {
    data class Ok(val version: String) : CheckResult
    data class Failed(val message: String) : CheckResult
}

/** Asks the server's open health endpoint whether a Gesundheitsakte answers there. Blocking. */
object ServerCheck {
    private const val TIMEOUT_MS = 8000

    fun check(context: Context, base: String): CheckResult {
        val res = context.applicationContext
        val connection = try {
            URL("$base/api/v1/health").openConnection() as HttpURLConnection
        } catch (e: IOException) {
            return CheckResult.Failed(res.getString(R.string.check_failed, e.message ?: e.javaClass.simpleName))
        }
        return try {
            connection.connectTimeout = TIMEOUT_MS
            connection.readTimeout = TIMEOUT_MS
            connection.instanceFollowRedirects = false
            connection.setRequestProperty("Accept", "application/json")
            val code = connection.responseCode
            if (code != HttpURLConnection.HTTP_OK) {
                CheckResult.Failed(res.getString(R.string.check_http_status, code))
            } else {
                val body = connection.inputStream.bufferedReader().use { it.readText() }
                val json = JSONObject(body)
                if (json.optString("status") == "ok" && json.has("version")) {
                    CheckResult.Ok(json.getString("version"))
                } else {
                    CheckResult.Failed(res.getString(R.string.check_not_akte))
                }
            }
        } catch (e: JSONException) {
            CheckResult.Failed(res.getString(R.string.check_not_akte))
        } catch (e: SSLException) {
            CheckResult.Failed(res.getString(R.string.check_certificate))
        } catch (e: UnknownHostException) {
            CheckResult.Failed(res.getString(R.string.check_unknown_host))
        } catch (e: SocketTimeoutException) {
            CheckResult.Failed(res.getString(R.string.check_timeout))
        } catch (e: ConnectException) {
            CheckResult.Failed(res.getString(R.string.check_timeout))
        } catch (e: IOException) {
            CheckResult.Failed(res.getString(R.string.check_failed, e.message ?: e.javaClass.simpleName))
        } finally {
            connection.disconnect()
        }
    }
}
