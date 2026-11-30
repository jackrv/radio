package ua.radio345

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.ui.graphics.toArgb

class MainActivity : ComponentActivity() {
    private val model get() = (application as RadioApp).model

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(RadioColors.bg.toArgb()),
            navigationBarStyle = SystemBarStyle.dark(RadioColors.bg.toArgb()),
        )
        setContent { RadioRoot(model) }
        if (savedInstanceState == null) acceptLink(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        acceptLink(intent)
    }

    private fun acceptLink(intent: Intent) {
        val link = intent.data ?: return
        if (intent.action != Intent.ACTION_VIEW || link.scheme != "https" ||
            link.authority != BuildConfig.ANDROID_ENROLLMENT_HOST ||
            link.encodedPath != "/android/connect" || link.query != null) return
        setIntent(Intent(this, MainActivity::class.java))
        (link.encodedFragment ?: intent.getStringExtra("radio345_activation"))?.let(model::activateAndroid)
    }
}
