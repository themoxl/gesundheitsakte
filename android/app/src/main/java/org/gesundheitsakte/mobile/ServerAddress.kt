package org.gesundheitsakte.mobile

import android.net.Uri
import androidx.core.net.toUri

object ServerAddress {
    /**
     * "akte.example.org" -> "https://akte.example.org". Keeps an optional path prefix, drops a
     * trailing slash, query and fragment as well as default ports. Null if it is not a usable
     * http(s) address.
     */
    fun normalize(input: String): String? {
        var text = input.trim()
        if (text.isEmpty()) return null
        if (!text.contains("://")) text = "https://$text"
        val uri = text.toUri()
        val origin = origin(uri) ?: return null
        val path = (uri.path ?: "").trimEnd('/')
        return origin + path
    }

    /** "scheme://host[:port]" in lower case without default port, or null. */
    fun origin(url: String): String? = origin(url.toUri())

    private fun origin(uri: Uri): String? {
        val scheme = uri.scheme?.lowercase() ?: return null
        if (scheme != "https" && scheme != "http") return null
        val host = uri.host?.lowercase()?.takeIf { it.isNotEmpty() } ?: return null
        val defaultPort = if (scheme == "https") 443 else 80
        val port = if (uri.port == -1 || uri.port == defaultPort) "" else ":${uri.port}"
        val shownHost = if (host.contains(':') && !host.startsWith('[')) "[$host]" else host
        return "$scheme://$shownHost$port"
    }
}
