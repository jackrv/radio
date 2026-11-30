package ua.radio345

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.Uri
import androidx.annotation.Keep
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

@Keep // JNI export names match this class and its native methods.
internal class EmbeddedTailscale(context: Context, private val scope: CoroutineScope) {
    private val baseDirectory = context.noBackupFilesDir
    private val connectivity = context.getSystemService(ConnectivityManager::class.java)
    private val worker = Dispatchers.IO.limitedParallelism(1)
    private val library by lazy { System.loadLibrary("radio345_tailnet") }
    private var monitor: Job? = null
    private var enabled = false
    private var observingNetwork = false

    var gateway by mutableStateOf<String?>(null)
        private set
    var signInUrl by mutableStateOf<String?>(null)
        private set
    var status by mutableStateOf("Вимкнено")
        private set

    private val callback = object : ConnectivityManager.NetworkCallback() {
        override fun onLost(network: Network) = networkChanged()
        override fun onLinkPropertiesChanged(network: Network, linkProperties: LinkProperties) = networkChanged()
    }

    fun configure(receiver: String?, slot: Int, activation: AndroidActivation? = null,
                  activated: (Boolean) -> Unit = {}, changed: () -> Unit) {
        enabled = receiver != null
        if (!enabled && observingNetwork) {
            connectivity.unregisterNetworkCallback(callback)
            observingNetwork = false
        }
        gateway = null
        signInUrl = null
        status = if (enabled) "Підключення…" else "Вимкнено"
        val previous = monitor
        previous?.cancel()
        monitor = scope.launch {
            previous?.join()
            if (previous != null) {
                withContext(NonCancellable + worker) {
                    try { library; nativeStop() } catch (_: LinkageError) { }
                }
            }
            if (!isActive || receiver == null) return@launch
            val directory = File(baseDirectory, if (slot == 0) "tailscale" else "tailscale-listener-$slot")
            val endpoint = try {
                withContext(worker) {
                    library
                    nativeNetwork(networkSnapshot())
                    if (activation != null) check(directory.deleteRecursively())
                    check(directory.isDirectory || directory.mkdirs())
                    nativeStart(directory.absolutePath, receiver, activation?.authKey)
                }
            } catch (_: LinkageError) {
                null
            } catch (error: kotlinx.coroutines.CancellationException) {
                throw error
            } catch (_: Exception) {
                null
            }
            if (endpoint == null) {
                status = "Не вдалося запустити Tailscale"
                if (activation != null) activated(false)
                return@launch
            }
            if (!observingNetwork) {
                connectivity.registerDefaultNetworkCallback(callback)
                observingNetwork = true
            }
            if (activation != null) {
                val bound = try {
                    withContext(worker) {
                        activation.bindWhenReady(endpoint) {
                            nativeStatus()?.let { JSONObject(it).optString("state") } == "Running"
                        }
                    }
                } catch (cancelled: kotlinx.coroutines.CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    false
                }
                activated(bound)
                return@launch
            }
            while (isActive) {
                val raw = withContext(worker) { nativeStatus() }
                if (raw != null) applyStatus(JSONObject(raw), endpoint, changed)
                delay(2000)
            }
        }
    }

    private fun applyStatus(current: JSONObject, endpoint: String, changed: () -> Unit) {
        val state = current.optString("state")
        status = when (state) {
            "Running" -> "Підключено"
            "NeedsMachineAuth" -> "Пристрій очікує підтвердження в Tailscale"
            "NeedsLogin" -> "Потрібен вхід у Tailscale"
            else -> "Підключення…"
        }
        val auth = current.optString("authURL").takeIf { it.isNotEmpty() && state == "NeedsLogin" }
        signInUrl = auth?.takeIf {
            val uri = Uri.parse(it)
            uri.scheme == "https" && (uri.host == "tailscale.com" || uri.host?.endsWith(".tailscale.com") == true)
        }
        val ready = endpoint.takeIf { state == "Running" }
        if (gateway != ready) {
            gateway = ready
            changed()
        }
    }

    private fun networkChanged() {
        scope.launch {
            if (enabled && observingNetwork) {
                withContext(worker) { nativeNetwork(networkSnapshot()) }
            }
        }
    }

    private fun networkSnapshot(): String {
        val link = connectivity.activeNetwork?.let(connectivity::getLinkProperties)
        return JSONObject()
            .put("name", link?.interfaceName.orEmpty())
            .put("mtu", link?.mtu?.takeIf { it > 0 } ?: 1500)
            .put("addresses", JSONArray(link?.linkAddresses.orEmpty().map {
                "${it.address.hostAddress?.substringBefore('%')}/${it.prefixLength}"
            })).toString()
    }

    private external fun nativeStart(directory: String, receiver: String, authKey: String?): String?
    private external fun nativeStatus(): String?
    private external fun nativeStop()
    private external fun nativeNetwork(snapshot: String)
}
