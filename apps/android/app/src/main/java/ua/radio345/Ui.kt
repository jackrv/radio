@file:OptIn(ExperimentalMaterial3Api::class)

package ua.radio345

import androidx.compose.ui.graphics.Path
import kotlin.math.exp
import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.view.HapticFeedbackConstants
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.core.LinearEasing
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.requiredWidth
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.PlaylistAddCheck
import androidx.compose.material.icons.filled.Sensors
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Slider
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.scale
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInWindow
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin

object RadioColors {
    val bg = Color(0xFF0B111A)
    val surface = Color(0xFF121C29)
    val surface2 = Color(0xFF192737)
    val border = Color(0xFF273544)
    val lime = Color(0xFFB8EF86)
    val muted = Color(0xFF91A0B1)
    val ok = Color(0xFF7FD8A4)
    val warn = Color(0xFFF0C46C)
    val bad = Color(0xFFFF8F8F)
    /** Передача в ефір: теплий червоний у тон салатовому (bad — світлий, для помилок, виглядав рожевим). */
    val onAir = Color(0xFFFF6B57)
    val text = Color(0xFFF4F7FB)
}

private val scheme = darkColorScheme(
    primary = RadioColors.lime, onPrimary = Color.Black,
    background = RadioColors.bg, surface = RadioColors.surface, surfaceVariant = RadioColors.surface2,
    onBackground = RadioColors.text, onSurface = RadioColors.text, onSurfaceVariant = RadioColors.muted,
    outline = RadioColors.border, secondaryContainer = RadioColors.surface2, onSecondaryContainer = RadioColors.lime,
)

@Composable
fun RadioRoot(model: RadioModel) {
    MaterialTheme(colorScheme = scheme) {
        var showSettings by remember { mutableStateOf(false) }
        model.activationStatus?.let { message ->
            androidx.compose.material3.AlertDialog(
                onDismissRequest = model::dismissActivationStatus,
                title = { Text("Підключення Android") },
                text = { Text(message) },
                confirmButton = {
                    if (model.activatingAndroid) {
                        androidx.compose.material3.CircularProgressIndicator(Modifier.size(24.dp))
                    } else {
                        TextButton(onClick = model::dismissActivationStatus) { Text("Готово") }
                    }
                },
            )
        }
        val transmitting = model.transmitter.isTransmitting
        // Інтерфейс світиться, коли в ефірі реально звучить мовлення, і червоним — при передачі.
        // Окремі шари: після відпускання PTT червоне згасає саме, без спалаху зеленого.
        // Рівень мікрофона вже в децибелах і без тихого фону: світіння «дихає» з голосом.
        // Фон чекає, поки мікрофон піде в ефір; кнопка реагує одразу.
        val txGlow = smoothed(if (transmitting && model.transmitter.micOpen) (0.15 + 0.85 * model.transmitter.level).toFloat() else 0f,
            rise = 90, fall = 300)
        val rxGlow = smoothed(if (transmitting) 0f else model.glow.toFloat(), rise = 250, fall = 700)
        val glowBackground = remember { GlowBackground(RadioColors.bg, RadioColors.lime, RadioColors.onAir) }
        var rootOffset by remember { mutableStateOf(Offset.Zero) }
        Box(
            Modifier
                .fillMaxSize()
                .onGloballyPositioned { rootOffset = it.positionInWindow() }
                .drawBehind {
                    // Приймання світиться від плеєра, передача — від кнопки PTT; без них — від центру екрана.
                    glowBackground.draw(
                        this,
                        receiveCenter = playerCenter.value?.minus(rootOffset) ?: center,
                        receiveStrength = 0.24f * rxGlow,
                        transmitCenter = pttCenter.value?.minus(rootOffset) ?: center,
                        transmitStrength = 0.30f * txGlow,
                        radius = 600.dp.toPx(),
                    )
                }
        ) {
            if (model.settings.isGuest) {
                Box(Modifier.fillMaxSize().safeDrawingPadding()) { RadioPage(model) { showSettings = true } }
            } else if (model.settings.isConfigured) {
                RadioPager(model) { showSettings = true }
            } else {
                SettingsScreen(model, isSheet = false, onClose = {})
            }
            AnimatedVisibility(showSettings, enter = slideInVertically { it } + fadeIn(),
                exit = slideOutVertically { it } + fadeOut()) {
                BackHandler { showSettings = false }
                Box(Modifier.fillMaxSize().background(RadioColors.bg)) {
                    SettingsScreen(model, isSheet = true, onClose = { showSettings = false })
                }
            }
        }
    }
}

@Composable
private fun RadioPager(model: RadioModel, openSettings: () -> Unit) {
    val pager = rememberPagerState(initialPage = 1) { 3 }
    Box(Modifier.fillMaxSize().safeDrawingPadding()) {
        HorizontalPager(pager, Modifier.fillMaxSize(), beyondViewportPageCount = 2) { page ->
            when (page) {
                0 -> SelectionPage(model)
                1 -> RadioPage(model, openSettings)
                else -> HistoryPage(model)
            }
        }
        Row(Modifier.align(Alignment.BottomCenter).padding(bottom = 14.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            repeat(3) {
                Box(Modifier.size(7.dp).clip(CircleShape)
                    .background(if (pager.currentPage == it) RadioColors.text else RadioColors.muted.copy(alpha = 0.4f)))
            }
        }
    }
}

// Сторінка рації

@Composable
private fun RadioPage(model: RadioModel, openSettings: () -> Unit) {
    val uriHandler = LocalUriHandler.current
    Column(Modifier.fillMaxSize().padding(horizontal = 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        TopBar(model, openSettings)
        Spacer(Modifier.weight(1f))
        ListenVisualizer(model)
        model.tailnet.signInUrl?.let { url ->
            TextButton(onClick = { uriHandler.openUri(url) }) { Text("Увійти в Tailscale") }
        }
        Spacer(Modifier.weight(1f))
        if (!model.settings.isGuest || model.transmitter.serverEnabled) {
            PttButton(model)
            Spacer(Modifier.height(44.dp))  // над крапками сторінок
        }
    }
}

@Composable
private fun TopBar(model: RadioModel, openSettings: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        if (model.settings.isGuest) {
            Text("Наживо", color = RadioColors.lime, fontWeight = FontWeight.SemiBold)
        } else {
            ChannelMenu(model)
        }
        Spacer(Modifier.weight(1f))
        RoundIcon(if (model.atHome) Icons.Filled.Home else Icons.Outlined.Home, model.atHome,
            if (model.atHome) "Вдома, звук вимкнено" else "Вдома") { model.atHome = !model.atHome }
        Spacer(Modifier.width(10.dp))
        Box {
            RoundIcon(Icons.Outlined.Settings, false, "Налаштування", openSettings)
            // Крапка: на Pi новіша версія застосунку.
            if (model.update.available != null) Box(Modifier.align(Alignment.TopEnd).size(10.dp)
                .clip(CircleShape).background(RadioColors.lime))
        }
    }
}

@Composable
private fun ChannelMenu(model: RadioModel) {
    var menu by remember { mutableStateOf(false) }
    Box {
        Row(
            Modifier.height(40.dp).clip(CircleShape).background(RadioColors.surface)
                .clickable { menu = true }.padding(horizontal = 14.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Icon(channelIcon(model.settings.channel), null, tint = RadioColors.lime, modifier = Modifier.size(18.dp))
            Text(model.settings.channel.title, color = RadioColors.lime, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
            Icon(Icons.Filled.KeyboardArrowDown, null, tint = RadioColors.muted, modifier = Modifier.size(16.dp))
        }
        DropdownMenu(menu, { menu = false }, containerColor = RadioColors.surface2) {
            StreamChannel.entries.forEach { channel ->
                DropdownMenuItem(
                    text = {
                        Column {
                            Text(channel.title, fontWeight = FontWeight.SemiBold)
                            Text(channel.hint, fontSize = 12.sp, color = RadioColors.muted)
                        }
                    },
                    leadingIcon = { Icon(channelIcon(channel), null, tint = RadioColors.lime) },
                    onClick = { menu = false; model.switchChannel(channel) },
                )
            }
        }
    }
}

private fun channelIcon(channel: StreamChannel): ImageVector =
    if (channel == StreamChannel.LIVE) Icons.Filled.Sensors else Icons.Filled.PlaylistAddCheck

@Composable
private fun RoundIcon(icon: ImageVector, active: Boolean, label: String, onClick: () -> Unit) {
    Box(
        Modifier.size(40.dp).clip(CircleShape).background(if (active) RadioColors.warn else RadioColors.surface)
            .clickable(onClick = onClick).semantics { contentDescription = label },
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, null, tint = if (active) Color.Black else RadioColors.muted, modifier = Modifier.size(20.dp))
    }
}

/** Центр сторінки: смуги рівня того, що реально грає. Торкання — слухати / стоп. */
@Composable
private fun ListenVisualizer(model: RadioModel) {
    val context = LocalContext.current
    val askNotifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {}
    val progress by animateFloatAsState(
        if (model.isListening) 1f else 0f, tween(240, easing = FastOutSlowInEasing), label = "listen",
    )
    // Поки тримаєте PTT, замість приймання — ваша передача. Приймання лише ховається й тримає місце,
    // щоб кнопка PTT не стрибала.
    val tx = model.transmitter.isTransmitting
    // Після відпускання панель передачі лишається, поки хвилі втягуються (WAVE_RETRACT_MS), і лише тоді гасне.
    val txShown by animateFloatAsState(if (tx) 1f else 0f,
        if (tx) tween(180) else tween(250, delayMillis = WAVE_RETRACT_MS), label = "txPanel")
    // Хвиля плеєра спершу затихає до рівної лінії й розчиняється, поки ростуть хвилі від кнопки;
    // повертається, коли хвилі передачі вже втягнулись.
    val listenHidden by animateFloatAsState(if (tx) 1f else 0f,
        if (tx) tween(450) else tween(250, delayMillis = WAVE_RETRACT_MS), label = "listenFade")
    Box(contentAlignment = Alignment.TopCenter) {
        // ModulateAlpha: без окремого буфера напівпрозорий шар не обрізає смуги, що виходять за відступи сторінки.
        Box(Modifier.graphicsLayer { alpha = 1f - listenHidden; compositingStrategy = CompositingStrategy.ModulateAlpha }) {
            ListenPanel(model, progress, context, askNotifications)
        }
        if (txShown > 0f) Box(Modifier.graphicsLayer { alpha = txShown; compositingStrategy = CompositingStrategy.ModulateAlpha }) {
            TransmitPanel(model)
        }
    }
}

/** Під час передачі: червоні смуги голосу й час передачі. */
@Composable
private fun TransmitPanel(model: RadioModel) {
    val tx = model.transmitter
    var seconds by remember { mutableIntStateOf(0) }
    // «Вас чути» тримається ще трохи після голосу: паузи між словами не перемикають напис.
    var voiceAt by remember { mutableStateOf(0L) }
    var now by remember { mutableStateOf(System.currentTimeMillis()) }
    if (tx.level > 0.05) voiceAt = now
    val heard = now - voiceAt < 650
    // Після відпускання панель ще видно, поки хвилі втягуються: показуємо стан, яким він був у мить відпускання.
    val active = tx.isTransmitting
    var shownOpen by remember { mutableStateOf(false) }
    if (active && shownOpen != tx.micOpen) shownOpen = tx.micOpen
    val micOpen = shownOpen
    val color = if (micOpen) RadioColors.onAir else RadioColors.warn
    val started = remember { System.currentTimeMillis() }
    LaunchedEffect(Unit) {
        while (true) {
            now = System.currentTimeMillis()
            if (tx.isTransmitting) seconds = ((now - started) / 1000).toInt()
            delay(100)
        }
    }
    // Хід береться щокадру в стан Compose: значення з Transmitter не відстежується, і хвиля інакше не перемальовувалась.
    var topSpread by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) {
        var last = 0L
        while (true) withFrameNanos { frame ->
            val dt = if (last == 0L) 0f else (frame - last) / 1e9f
            last = frame
            // Після відпускання верхня хвиля відступає до країв екрана.
            topSpread = if (tx.isTransmitting) topWaveSpread(tx.waveProgress)
            else max(0f, topSpread - dt * 1000 / WAVE_RETRACT_MS)
        }
    }
    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(18.dp)) {
        Box(Modifier.fillMaxWidth().height(120.dp), contentAlignment = Alignment.Center) {
            VoiceWave(tx.levels.last(), color, incoming = { topSpread })
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Box(Modifier.size(8.dp).clip(CircleShape).background(color))
                Text(if (micOpen) "Передача · %d:%02d".format(seconds / 60, seconds % 60) else "Підготовка…", fontSize = 15.sp,
                    fontWeight = FontWeight.Medium, color = RadioColors.text, fontFamily = FontFamily.Monospace)
            }
            Text(when { !micOpen -> "Мікрофон ще закритий"; heard -> "Вас чути на рації"; else -> "Говоріть" },
                fontSize = 13.sp, color = RadioColors.muted)
        }
    }
}

@Composable
private fun ListenPanel(
    model: RadioModel,
    progress: Float,
    context: android.content.Context,
    askNotifications: androidx.activity.result.ActivityResultLauncher<String>,
) {
    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(18.dp)) {
        DisposableEffect(Unit) { onDispose { playerCenter.value = null } }
        Box(
            Modifier.fillMaxWidth().height(120.dp)
                .onGloballyPositioned { playerCenter.value = it.boundsInWindow().center }
                .clickable(remember { MutableInteractionSource() }, null) {
                    // Без дозволу медіасповіщення на Android 13+ не видно (служба однаково працює).
                    if (!model.isListening && Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(
                            context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                        askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                    }
                    model.toggle()
                }
                .semantics { contentDescription = if (model.isListening) "Зупинити прослуховування" else "Слухати ефір" },
            contentAlignment = Alignment.Center,
        ) {
            if (progress >= 0.5f) {
                VoiceWave(
                    if (model.transmitter.isTransmitting) 0.0 else model.levels.last(), if (model.atHome) RadioColors.warn else RadioColors.lime,
                    Modifier.graphicsLayer {
                        alpha = (progress - 0.5f) * 2f
                        scaleY = 0.7f + 0.3f * alpha
                        compositingStrategy = CompositingStrategy.ModulateAlpha
                    },
                )
            } else {
                Column(
                    Modifier.graphicsLayer {
                        alpha = 1f - progress * 2f
                        scaleX = 0.9f + 0.1f * alpha
                        scaleY = scaleX
                    },
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Icon(Icons.Filled.PlayArrow, null, tint = RadioColors.lime, modifier = Modifier.size(44.dp))
                    Text("Слухати", color = RadioColors.lime, fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
                }
            }
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Box(Modifier.size(8.dp).clip(CircleShape).background(statusColor(model)))
                Text(statusText(model), fontSize = 15.sp, fontWeight = FontWeight.Medium, textAlign = TextAlign.Center,
                    color = if (model.isSoundActive && model.isListening) RadioColors.text else RadioColors.muted)
            }
            model.clips.firstOrNull()?.let { clip ->
                Text(clip.text, fontSize = 13.sp, color = RadioColors.muted, maxLines = 2, overflow = TextOverflow.Ellipsis,
                    textAlign = TextAlign.Center)
                Text(timeFormat.format(Date(clip.atMillis)), fontSize = 11.sp, fontFamily = FontFamily.Monospace,
                    color = RadioColors.muted.copy(alpha = 0.7f))
            }
        }
    }
}

private val timeFormat = SimpleDateFormat("HH:mm", Locale.getDefault())
private val secondsFormat = SimpleDateFormat("ss", Locale.getDefault())

private fun statusText(model: RadioModel): String {
    if (!model.isListening) {
        return if (model.airState == SourceState.UNKNOWN) "Не слухаю" else model.airState.text(model.settings.receiver.title)
    }
    val state = model.state
    if (state is PlayerState.Retrying && model.lastError.isNotEmpty()) return "${state.text} · ${model.lastError}"
    if (state != PlayerState.Playing) return state.text
    if (model.atHome) return if (model.isSoundActive) "Передача · вдома без звуку" else "Вдома (${model.homeReason}) · звук вимкнено"
    return if (model.isSoundActive) "Передача" else "Тиша в ефірі"
}

private fun statusColor(model: RadioModel): Color = when (model.state) {
    PlayerState.Playing -> when {
        model.atHome -> RadioColors.warn
        model.isSoundActive -> RadioColors.lime
        else -> RadioColors.ok
    }
    PlayerState.Connecting -> RadioColors.warn
    PlayerState.Waiting -> RadioColors.ok
    is PlayerState.Retrying, is PlayerState.Failed -> RadioColors.bad
    PlayerState.Idle -> if (model.airState == SourceState.OFFLINE) RadioColors.bad else RadioColors.muted
}

/**
 * Голос як хвиля: три плавні синусоїди на всю ширину екрана (поверх бічних відступів сторінки),
 * розмах — гучність. Нічого не зсувається й не мерехтить; рівень плавно наздоганяється щокадру.
 * [incoming] — під час передачі: хвиля входить з обох країв екрана (продовження хвиль, що виходять
 * від кнопки PTT) і зливається в центрі; значення — наскільки вона вже зайшла (0…1).
 */
@Composable
private fun VoiceWave(level: Double, color: Color, modifier: Modifier = Modifier, incoming: (() -> Float)? = null) {
    val target by rememberUpdatedState(level.toFloat())
    var seconds by remember { mutableStateOf(0f) }
    var amplitude by remember { mutableStateOf(0f) }
    LaunchedEffect(Unit) {
        var start = 0L
        var last = 0L
        while (true) withFrameNanos { now ->
            if (start == 0L) { start = now; last = now }
            val dt = ((now - last) / 1e9f).coerceAtMost(0.1f)
            last = now
            val goal = target
            amplitude += (goal - amplitude) * (1 - exp(-dt / if (goal > amplitude) 0.06f else 0.18f))
            seconds = (now - start) / 1e9f
        }
    }
    val screen = androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp.dp
    Canvas(modifier.requiredWidth(screen).height(120.dp)) {
        val mid = size.height / 2
        val reach = 55.dp.toPx() * max(0.03f, amplitude)
        val step = 2.dp.toPx()
        val w = size.width
        val k = WAVE_NUMBER / w
        val spread = incoming?.invoke()
        val taper = w * 0.12f   // широкий м'який фронт
        for ((alpha, scale, phase) in WAVE_LINES) {
            val path = Path()
            var penDown = false
            var x = 0f
            while (x <= w) {
                val y = if (spread == null) {
                    val envelope = sin(x / w * PI.toFloat()).let { it * it }
                    mid + sin(x / w * 14f - seconds * WAVE_SPEED + phase) * reach * scale * envelope
                } else {
                    // Дві хвилі йдуть від країв до центру й плавно змішуються по всій ширині;
                    // фаза на краю та сама, що в хвилі під кнопкою. Фронт широкий і м'який.
                    val grow = smoothStep((spread * (w / 2 + taper) - min(x, w - x)) / taper)
                    if (grow <= 0f) { penDown = false; x += step; continue }
                    val left = (1 + cos(PI.toFloat() * x / w)) / 2
                    val fromLeft = sin(k * x + k * w / 2 - seconds * WAVE_SPEED + phase)
                    val fromRight = sin(k * (w - x) + k * w / 2 - seconds * WAVE_SPEED + phase)
                    mid + (left * fromLeft + (1 - left) * fromRight) * reach * scale * grow
                }
                if (penDown) path.lineTo(x, y) else path.moveTo(x, y)
                penDown = true
                x += step
            }
            drawPath(path, color.copy(alpha = alpha),
                style = Stroke(width = (if (alpha == 1f) 2.5f else 1.5f).dp.toPx(), cap = StrokeCap.Round))
        }
    }
}

private fun smoothStep(v: Float): Float = v.coerceIn(0f, 1f).let { it * it * (3 - 2 * it) }

/** Хвилі на ширину екрана й швидкість (рад/с): однакові для плеєра й хвиль довкола PTT. */
private const val WAVE_NUMBER = 22f
private const val WAVE_SPEED = 6f
/**
 * Хвилі виростають за паузу перед відкриттям мікрофона (рівно за нею, див. Transmitter.waveProgress):
 * спершу нижня від кнопки до країв (30 %), потім верхня з країв до центру (70 %).
 */
private const val BOTTOM_WAVE_SHARE = 0.3f

/** За скільки мс хвилі передачі втягуються після відпускання PTT. */
private const val WAVE_RETRACT_MS = 400

private fun bottomWaveSpread(warmup: Float): Float = 1 - (1 - (warmup / BOTTOM_WAVE_SHARE).coerceIn(0f, 1f)).let { it * it }

private fun topWaveSpread(warmup: Float): Float = smoothStep((warmup - BOTTOM_WAVE_SHARE) / (1 - BOTTOM_WAVE_SHARE))

/** Лінії хвилі: прозорість, частка розмаху, зсув фази. */
private val WAVE_LINES = listOf(Triple(1f, 1f, 0f), Triple(0.6f, 0.7f, 2.1f), Triple(0.35f, 0.5f, 4.2f))

// PTT

/**
 * Велика кругла кнопка передачі. У спокої «дихає»; під час передачі від неї розходяться хвилі,
 * а кругові смуги й ядро рухаються в такт голосу. Дотик забирає всі події — сторінки не гортаються,
 * поки кнопку тримають.
 */
/** Центр кнопки PTT у вікні: від нього світиться фон. null — кнопки на екрані немає. */
private val pttCenter = mutableStateOf<Offset?>(null)
/** Центр плеєра (смуг рівня) у вікні: від нього світиться приймання. */
private val playerCenter = mutableStateOf<Offset?>(null)

/** Плавне значення: швидше розгоряється (`rise` мс), повільніше згасає (`fall` мс). */
@Composable
private fun smoothed(target: Float, rise: Int, fall: Int): Float {
    val value = remember { androidx.compose.animation.core.Animatable(target) }
    LaunchedEffect(target) {
        value.animateTo(target, tween(if (target > value.value) rise else fall,
            easing = androidx.compose.animation.core.FastOutSlowInEasing))
    }
    return value.value
}

@Composable
private fun PttButton(model: RadioModel) {
    val context = LocalContext.current
    val view = LocalView.current
    val tx = model.transmitter
    val available = tx.isAvailable
    var pressed by remember { mutableStateOf(false) }
    var permissionNote by remember { mutableStateOf<String?>(null) }
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        // Перший раз: системний запит; передача почнеться з наступного натискання.
        permissionNote = if (granted) null else "Немає доступу до мікрофона: Налаштування → Застосунки → Рація 345"
    }
    val transmitting = pressed && tx.isTransmitting
    // Палець на кнопці нерухомий — система не бачить дотиків і гасить екран посеред передачі.
    DisposableEffect(transmitting) {
        view.keepScreenOn = transmitting
        onDispose { view.keepScreenOn = false }
    }
    val warming = transmitting && !tx.micOpen
    val live = transmitting && tx.micOpen
    var time by remember { mutableFloatStateOf(0f) }
    val voice = remember { PttVoiceMotion() }
    var frameWarmup by remember(tx) { mutableFloatStateOf(0f) }
    var bottomSpread by remember(tx) { mutableFloatStateOf(0f) }
    var wasLive by remember { mutableStateOf(false) }
    LaunchedEffect(available, tx) {
        if (!available) return@LaunchedEffect
        val firstFrame = withFrameNanos { it }
        var previous = firstFrame
        while (true) withFrameNanos {
            val dt = (it - previous) / 1e9f
            previous = it
            time = (it - firstFrame) / 1_000_000_000f
            voice.advance(time, if (tx.isTransmitting && tx.micOpen) tx.level.toFloat() else 0f)
            frameWarmup = if (tx.isTransmitting && !tx.micOpen) tx.micWarmupProgress else 0f
            // Після відпускання нижня хвиля втягується під кнопку.
            bottomSpread = if (tx.isTransmitting) bottomWaveSpread(tx.waveProgress)
            else max(0f, bottomSpread - dt * 1000 / WAVE_RETRACT_MS)
        }
    }
    val pressScale by animateFloatAsState(if (pressed && !live) 0.94f else 1f, tween(120), label = "press")
    val ringPress by animateFloatAsState(if (pressed) 1f else 0f,
        androidx.compose.animation.core.spring(dampingRatio = 0.55f, stiffness = 600f), label = "ringPress")
    val ringColor by androidx.compose.animation.animateColorAsState(
        when { live -> RadioColors.onAir; warming -> RadioColors.warn; else -> RadioColors.lime }, tween(220), label = "ringColor")
    // Кільця й кнопка йдуть за голосом без згладжування.
    val txLevel = if (live) tx.level.toFloat() else 0f
    // Вхідний звук підсвічує кнопку зеленим.
    val rx = smoothed(if (transmitting) 0f else model.glow.toFloat(), rise = 150, fall = 450)
    val warmup = if (warming) frameWarmup else 0f

    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Box(Modifier.size(290.dp), contentAlignment = Alignment.Center) {
            if (transmitting) wasLive = live
            if (transmitting || bottomSpread > 0f) {
                val screen = androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp.dp
                // За першу частину паузи хвиля виростає від кнопки до країв екрана (далі заходить верхня).
                val spread = bottomSpread
                val waveColor = if (live || (!transmitting && wasLive)) RadioColors.onAir else RadioColors.warn
                Canvas(Modifier.requiredWidth(screen).fillMaxHeight()) {
                    voiceAroundPtt(voice, time, waveColor, spread)
                }
            }
            Canvas(Modifier.fillMaxSize()) {
                val level = txLevel
                val core = 88.dp.toPx()
                // Дихаючі кільця лишаються в усіх станах і беруть колір стану (спокій → підготовка → ефір).
                // Натискання: кільця з пружиною стискаються до кнопки й яскравішають, після відпускання — назад.
                // Хвиля й круги від складів — у ширшому полотні позаду.
                if (available) {
                    val breath = (sin(time * 1.7f) + 1) / 2
                    drawCircle(ringColor.copy(alpha = (0.08f + 0.14f * breath + 0.35f * rx + 0.25f * ringPress).coerceIn(0f, 1f)),
                        radius = (100 + 5 * breath + 6 * rx - 7 * ringPress).dp.toPx(), style = Stroke(10.dp.toPx()))
                    drawCircle(ringColor.copy(alpha = (0.05f + 0.06f * (1 - breath) + 0.15f * ringPress).coerceIn(0f, 1f)),
                        radius = (116 + 7 * breath - 18 * ringPress).dp.toPx(), style = Stroke(1.dp.toPx()))
                }
            }
            val coreScale = if (live) 0.95f + 0.1f * txLevel else pressScale
            val accent = when { live -> RadioColors.onAir; warming -> RadioColors.warn; else -> RadioColors.lime }
            DisposableEffect(Unit) { onDispose { pttCenter.value = null } }
            Box(
                Modifier.size(176.dp)
                    .onGloballyPositioned { pttCenter.value = it.boundsInWindow().center }
                    .scale(coreScale)
                    .shadow(if (live) 38.dp else 20.dp, CircleShape,
                        ambientColor = accent, spotColor = accent)
                    .clip(CircleShape)
                    .background(Brush.radialGradient(
                        when {
                            // Під час передачі кнопка залита червоним ефіру, напис білий.
                            live -> listOf(RadioColors.onAir, Color(0xFFB8402F))
                            warming -> listOf(lerp(RadioColors.surface2, accent, 0.38f * warmup.coerceAtMost(1f)),
                                lerp(RadioColors.surface, accent, 0.2f * warmup.coerceAtMost(1f)))
                            else -> listOf(lerp(RadioColors.surface2, accent, 0.45f * rx),
                                lerp(RadioColors.surface, accent, 0.25f * rx))
                        },
                        center = Offset.Zero, radius = 600f))
                    .border(1.5.dp, if (live) Color.White.copy(alpha = 0.35f)
                        else if (available) accent.copy(alpha = 0.6f + 0.4f * rx) else RadioColors.border, CircleShape)
                    .pointerInput(available) {
                        awaitEachGesture {
                            val down = awaitFirstDown(requireUnconsumed = false)
                            val r = size.width / 2f
                            if (!available || hypot(down.position.x - r, down.position.y - r) > r) return@awaitEachGesture
                            down.consume()
                            val granted = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                                PackageManager.PERMISSION_GRANTED
                            if (!granted) {
                                askMic.launch(Manifest.permission.RECORD_AUDIO)
                                return@awaitEachGesture
                            }
                            permissionNote = null
                            pressed = true
                            // Один короткий імпульс: LONG_PRESS на частині телефонів подвійний і довше гасне.
                            model.beginTransmit { view.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY) }
                            try {
                                do {
                                    val event = awaitPointerEvent()
                                    event.changes.forEach { it.consume() }
                                } while (event.changes.any { it.pressed })
                            } finally {
                                pressed = false
                                // Спершу зупиняємо мікрофон: вібрація відпускання не має потрапити в ефір.
                                model.endTransmit()
                                view.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                            }
                        }
                    }
                    .semantics { contentDescription = if (warming) "Зачекайте, мікрофон ще закритий" else "Передача" },
                contentAlignment = Alignment.Center,
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    val tint = if (live) Color.White else if (available) accent else RadioColors.muted.copy(alpha = 0.5f)
                    Icon(if (live) Icons.Filled.GraphicEq else Icons.Filled.Mic, null, tint = tint, modifier = Modifier.size(44.dp))
                    Text(when { live -> "Передаю"; warming -> "Зачекайте"; else -> "PTT" },
                        color = tint, fontSize = 20.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
        Text(permissionNote ?: tx.lastError ?: if (available) "Утримуйте, щоб говорити" else tx.unavailableReason,
            fontSize = 12.sp, color = RadioColors.muted.copy(alpha = if (transmitting) 0f else 0.8f),
            textAlign = TextAlign.Center)
    }
}

/** Смуги по колу, довжина — рівень голосу; повільно обертаються. Дзеркально: найсвіжіші рівні — вгорі й унизу. */
private fun androidx.compose.ui.graphics.drawscope.DrawScope.voiceAroundPtt(voice: PttVoiceMotion, time: Float, color: Color, spread: Float) {
    // Кнопка 176 dp і під час передачі росте до ×1,05.
    val core = 92.dp.toPx()
    val cx = size.width / 2
    val cy = size.height / 2
    // Хвиля виходить з-під кнопки в обидва боки й іде за краї екрана (далі — у хвилю панелі передачі).
    // За паузу фронт доходить від кнопки до країв.
    val reach = 55.dp.toPx() * max(0.03f, voice.amplitude)
    val k = WAVE_NUMBER / size.width
    val taper = 24.dp.toPx()
    val front = core + spread * (cx - core + taper)
    val step = 2.dp.toPx()
    for ((alpha, scale, phase) in WAVE_LINES) {
        val path = Path()
        var penDown = false
        var x = 0f
        while (x <= size.width) {
            val fromCenter = abs(x - cx)
            val grow = smoothStep((front - fromCenter) / taper)
            if (grow <= 0f) {   // за фронтом нічого не малюємо
                penDown = false
                x += step
                continue
            }
            val y = cy + sin(k * fromCenter - time * WAVE_SPEED + phase) * reach * scale * grow
            if (penDown) path.lineTo(x, y) else path.moveTo(x, y)
            penDown = true
            x += step
        }
        drawPath(path, color.copy(alpha = alpha),
            style = Stroke(width = (if (alpha == 1f) 2.5f else 1.5f).dp.toPx(), cap = StrokeCap.Round))
    }
    // Круги на воді: швидкий старт, плавне гальмування.
    for (ripple in voice.ripples) {
        val age = ((time - ripple.born) / PttVoiceMotion.RIPPLE_LIFE_S).coerceIn(0f, 1f)
        val ease = 1 - (1 - age) * (1 - age)
        val alpha = (1 - age).toDouble().pow(1.4).toFloat() * (0.3f + 0.7f * ripple.strength)
        drawCircle(color.copy(alpha = alpha.coerceIn(0f, 1f)), radius = core + 4.dp.toPx() + ease * 78.dp.toPx(),
            center = Offset(cx, cy), style = Stroke((1 + 6 * ripple.strength * (1 - age)).dp.toPx()))
    }
}

// Сторінка історії

@Composable
private fun HistoryPage(model: RadioModel) {
    val scope = rememberCoroutineScope()
    var refreshing by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize()) {
        Text("Історія", fontSize = 28.sp, fontWeight = FontWeight.Bold, color = RadioColors.text,
            modifier = Modifier.padding(start = 20.dp, end = 20.dp, top = 14.dp, bottom = 10.dp))
        if (model.textState != SourceState.OK && model.textState != SourceState.UNKNOWN) {
            Text(model.textState.text("Тексти, ${model.settings.textReceiver.title}") +
                if (model.clips.isEmpty()) "" else " · показано збережене",
                fontSize = 13.sp, color = RadioColors.warn, modifier = Modifier.padding(start = 20.dp, end = 20.dp, bottom = 8.dp))
        }
        PullToRefreshBox(refreshing, onRefresh = {
            scope.launch { refreshing = true; model.refreshNow(); refreshing = false }
        }, modifier = Modifier.fillMaxSize()) {
            if (model.clips.isEmpty()) {
                Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), contentAlignment = Alignment.Center) {
                    Text("Фраз ще немає", color = RadioColors.muted, modifier = Modifier.padding(top = 200.dp))
                }
            } else {
                LazyColumn(Modifier.fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(bottom = 60.dp)) {
                    items(model.clips, key = { it.id }) { clip ->
                        HistoryRow(model, clip)
                        HorizontalDivider(Modifier.padding(start = 20.dp), color = RadioColors.border)
                    }
                }
            }
        }
    }
}

@Composable
private fun HistoryRow(model: RadioModel, clip: Clip) {
    val date = Date(clip.atMillis)
    Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 12.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        Column(Modifier.width(78.dp)) {
            Text(timeFormat.format(date), fontSize = 26.sp, fontWeight = FontWeight.Bold, color = RadioColors.lime,
                fontFamily = FontFamily.Monospace, letterSpacing = (-1).sp)
            Text("${secondsFormat.format(date)} с · ${String.format(Locale.US, "%.1f", clip.durationS)} с",
                fontSize = 11.sp, color = RadioColors.muted, fontFamily = FontFamily.Monospace)
        }
        Column(Modifier.weight(1f).padding(top = 4.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(clip.text, fontSize = 15.sp, color = RadioColors.text)
            if (clip.header.isNotEmpty() && clip.header != clip.text) {
                Text(clip.header.replace("\n", " · "), fontSize = 11.sp, color = RadioColors.muted, maxLines = 1,
                    overflow = TextOverflow.Ellipsis)
            }
        }
        val enabled = model.canReplay(clip)
        Box(
            Modifier.padding(top = 2.dp).size(30.dp).clip(CircleShape).background(RadioColors.surface2)
                .clickable(enabled = enabled) { model.replay(clip) }
                .semantics { contentDescription = "Повторити фразу" },
            contentAlignment = Alignment.Center,
        ) {
            Icon(if (model.replayingId == clip.id) Icons.Filled.VolumeUp else Icons.Filled.PlayArrow, null,
                tint = RadioColors.lime.copy(alpha = if (enabled) 1f else 0.35f), modifier = Modifier.size(16.dp))
        }
    }
}

// Налаштування

@Composable
private fun SettingsScreen(model: RadioModel, isSheet: Boolean, onClose: () -> Unit) {
    val settings = model.settings
    val focus = LocalFocusManager.current
    var page by remember { mutableStateOf<String?>(null) }
    val askNotifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        model.notifyInBackground = granted
    }
    val askRadioNotifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        model.setRadioMessageNotifications(granted)
    }

    // Перший запуск: лише підключення.
    if (!isSheet) {
        SubPage("Підключення", onClose = onClose, closeText = "Готово", back = false) { ConnectionContent(model) }
        return
    }
    when (page) {
        "home" -> return HomeSettingsScreen(model) { page = null }
        "phrases" -> return SubPage("Фрази для вибірки", onClose = { focus.clearFocus(); page = null }) {
            Section(footer = "Кожна фраза — з нового рядка або через кому. На сторінці вибірки (свайп праворуч від рації) видно лише фрази з ними.") {
                androidx.compose.material3.OutlinedTextField(value = settings.selectionTerms,
                    onValueChange = { settings.selectionTerms = it }, label = { Text("Фрази") },
                    minLines = 3, maxLines = 8, modifier = Modifier.fillMaxWidth())
            }
        }
        "connection" -> return SubPage("Підключення", onClose = { focus.clearFocus(); page = null }) { ConnectionContent(model) }
    }

    SubPage("Налаштування", onClose = { focus.clearFocus(); onClose() }, closeText = "Готово", back = false) {
        Section(header = "Звук") {
            if (!settings.isGuest) NavRow("Вдома", homeSummary(model)) { page = "home" }
            ToggleRow("Чекати ефір", settings.waitForAir, hint = "Звук вмикається, лише коли говорять",
                onChange = model::setWaitForAir)
        }
        Section(header = "Сповіщення") {
            if (!settings.isGuest) {
                ToggleRow("Текст фраз", model.notifyInBackground, hint = "Коли слухаєте у фоні") { on ->
                    if (on && !model.canNotify() && Build.VERSION.SDK_INT >= 33) {
                        askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                    } else model.notifyInBackground = on
                }
            }
            ToggleRow("Повідомлення на рації", model.notifyRadioMessages, hint = "Вдома — без звуку") { on ->
                if (on && !model.canNotify() && Build.VERSION.SDK_INT >= 33) {
                    askRadioNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                } else model.setRadioMessageNotifications(on)
            }
        }
        Section(header = "Інше") {
            if (!settings.isGuest) NavRow("Фрази для вибірки", phrasesSummary(settings.selectionTerms)) { page = "phrases" }
            NavRow("Підключення", connectionSummary(model)) { page = "connection" }
            UpdateRow(model)
        }
    }
}

/** Версія застосунку; коли на Pi новіший APK — рядок оновлення. */
@Composable
private fun UpdateRow(model: RadioModel) {
    val update = model.update
    LaunchedEffect(Unit) { model.checkUpdate(force = true) }
    val release = update.available
    Column(Modifier.fillMaxWidth().heightIn(min = 40.dp)
        .clickable(enabled = release != null && !update.busy) { model.installUpdate() },
        verticalArrangement = Arrangement.Center) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(if (release != null) "Є оновлення" else "Версія",
                color = if (release != null) RadioColors.lime else RadioColors.text, fontSize = 15.sp,
                modifier = Modifier.weight(1f))
            Text(if (release != null) "${BuildConfig.VERSION_NAME} → ${release.versionName}" else BuildConfig.VERSION_NAME,
                color = RadioColors.muted, fontSize = 14.sp)
            if (release != null) Text("  ›", color = RadioColors.muted, fontSize = 18.sp)
        }
        update.status?.let { Text(it, color = RadioColors.muted, fontSize = 12.sp) }
    }
}

/** Tailscale і підключення через Telegram. */
@Composable
private fun ConnectionContent(model: RadioModel) {
    val settings = model.settings
    val focus = LocalFocusManager.current
    val uriHandler = LocalUriHandler.current
    Section(footer = "Вимкніть, якщо на телефоні вже працює застосунок Tailscale.") {
        ToggleRow("Вбудований Tailscale", settings.useEmbeddedTailscale, onChange = model::setEmbeddedTailscale)
        if (settings.useEmbeddedTailscale) {
            Label(model.tailnet.status)
            model.tailnet.signInUrl?.let { url ->
                TextButton(onClick = { uriHandler.openUri(url) }) { Text("Увійти в Tailscale") }
            }
        }
    }
    if (BuildConfig.ANDROID_ENROLLMENT_HOST.isNotEmpty() && model.needsActivationCode) {
        var code by remember { mutableStateOf("") }
        Section(header = "Код із Telegram", footer = "Лише якщо посилання з Telegram не відкрило застосунок.") {
            androidx.compose.material3.OutlinedTextField(
                value = code,
                onValueChange = { code = it.take(65) },
                label = { Text("Код підключення") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            TextButton(enabled = enrollmentToken.matches(code.trim()) && !model.activatingAndroid,
                onClick = { model.activateAndroid(code.trim()); code = ""; focus.clearFocus() }) {
                Text("Підключити")
            }
        }
    }
}

/** Сторінка налаштувань: заголовок, кнопка повернення й прокрутка. */
@Composable
private fun SubPage(title: String, onClose: () -> Unit, closeText: String = "Назад", back: Boolean = true,
                    content: @Composable () -> Unit) {
    BackHandler(enabled = back, onBack = onClose)
    Column(Modifier.fillMaxSize().safeDrawingPadding()) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(title, fontSize = 20.sp, fontWeight = FontWeight.SemiBold, color = RadioColors.text,
                modifier = Modifier.padding(start = 12.dp).weight(1f))
            TextButton(onClick = onClose) { Text(closeText, fontWeight = FontWeight.SemiBold) }
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp)) { content() }
    }
}

private fun phrasesSummary(terms: String): String {
    val count = terms.split(',', '\n').count { it.isNotBlank() }
    return if (count == 0) "не задано" else "$count"
}

private fun connectionSummary(model: RadioModel): String = when {
    !model.settings.useEmbeddedTailscale -> "застосунок Tailscale"
    model.tailnet.signInUrl != null -> "потрібен вхід"
    else -> "вбудований Tailscale"
}

private fun homeSummary(model: RadioModel): String {
    val settings = model.settings
    val ways = listOfNotNull("маячок".takeIf { settings.homeByBeacon }, "мережа".takeIf { settings.homeByNetwork })
    if (ways.isEmpty()) return "вручну"
    val problem = if (settings.homeByBeacon) beaconProblem(model) else null
    return ways.joinToString(" + ") + (problem?.let { " · $it" } ?: "")
}

private fun beaconProblem(model: RadioModel): String? = when {
    model.settings.homeBeaconID.isEmpty() -> "чекаємо Pi"
    model.homeBeaconStatus == BeaconStatus.NO_PERMISSION -> "немає дозволу"
    model.homeBeaconStatus == BeaconStatus.BLUETOOTH_OFF -> "Bluetooth вимкнено"
    !model.homeBeaconBackgroundAllowed() -> "лише на екрані"
    else -> null
}

private fun beaconStatusText(model: RadioModel): String = when {
    model.settings.homeBeaconID.isEmpty() -> "Очікуємо налаштування маячка від Pi."
    model.homeBeaconStatus == BeaconStatus.NO_PERMISSION -> "Немає дозволу на пристрої поблизу й геопозицію."
    model.homeBeaconStatus == BeaconStatus.BLUETOOTH_OFF -> "Bluetooth вимкнено."
    model.homeBeaconStatus == BeaconStatus.VISIBLE -> "Маячок поруч."
    model.homeBeaconStatus == BeaconStatus.SEARCHING -> "Маячок не видно."
    else -> "Маячок вимкнено."
}

@Composable
private fun HomeSettingsScreen(model: RadioModel, onClose: () -> Unit) {
    val settings = model.settings
    val context = LocalContext.current
    var threshold by remember { mutableStateOf(settings.homeBeaconThreshold?.toFloat() ?: -75f) }
    val signal = model.homeBeaconRSSI
    val askBeacon = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        model.refreshHomeBeacon()
    }
    val beaconReady = settings.homeByBeacon && settings.homeBeaconID.isNotEmpty()

    DisposableEffect(model) {
        model.setHomeBeaconCalibration(true)
        onDispose { model.setHomeBeaconCalibration(false) }
    }
    LaunchedEffect(beaconReady) {
        if (beaconReady && model.homeBeaconStatus == BeaconStatus.NO_PERMISSION) askBeacon.launch(HomeBeacon.permissions())
    }
    SubPage("Вдома", onClose = onClose) {
            Section(header = "Вмикати самостійно", footer = "Вдома звук вимкнено, щоб рація не чула телефон. Кнопкою з будиночком можна перемкнути вручну.") {
                ToggleRow("Біля маячка Pi", settings.homeByBeacon, onChange = model::setHomeByBeacon)
                ToggleRow("У домашній мережі", settings.homeByNetwork, onChange = model::setHomeByNetwork)
            }
            if (settings.homeByBeacon) {
                Section(header = "Маячок", footer = "Щоб зменшити зону, станьте на її межі й натисніть «Узяти поточний».") {
                    Label(beaconStatusText(model))
                    if (beaconReady) {
                        if (signal != null) {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                Text("$signal дБм", color = RadioColors.text, fontSize = 17.sp)
                                LinearProgressIndicator(
                                    progress = { ((signal + 100) / 65f).coerceIn(0f, 1f) },
                                    modifier = Modifier.weight(1f),
                                    color = if (model.atHome) RadioColors.warn else RadioColors.lime,
                                )
                            }
                        }
                        ToggleRow("Лише ближче до маячка", settings.homeBeaconThreshold != null) { on ->
                            model.setHomeBeaconThreshold(if (on) threshold.toInt() else null)
                        }
                        if (settings.homeBeaconThreshold != null) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Label("Поріг ${threshold.toInt()} дБм")
                                Spacer(Modifier.weight(1f))
                                TextButton(enabled = signal != null, onClick = {
                                    signal?.let {
                                        threshold = it.coerceIn(-100, -35).toFloat()
                                        model.setHomeBeaconThreshold(threshold.toInt())
                                    }
                                }) { Text("Узяти поточний") }
                            }
                            Slider(value = threshold, onValueChange = { threshold = kotlin.math.round(it) },
                                onValueChangeFinished = { model.setHomeBeaconThreshold(threshold.toInt()) },
                                valueRange = -100f..-35f)
                        }
                        if (model.homeBeaconStatus == BeaconStatus.NO_PERMISSION || !model.homeBeaconBackgroundAllowed()) {
                            Label("Дозвольте геопозицію «Завжди», щоб це працювало у фоні.")
                            TextButton(onClick = {
                                context.startActivity(android.content.Intent(
                                    android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                                    android.net.Uri.fromParts("package", context.packageName, null),
                                ))
                            }) { Text("Дозволи застосунку") }
                        }
                    }
                }
            }
    }
}

@Composable
private fun NavRow(title: String, value: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 40.dp).clickable(onClick = onClick),
        verticalAlignment = Alignment.CenterVertically) {
        Text(title, color = RadioColors.text, fontSize = 15.sp, modifier = Modifier.weight(1f))
        Text(value, color = RadioColors.muted, fontSize = 14.sp)
        Text("  ›", color = RadioColors.muted, fontSize = 18.sp)
    }
}

@Composable
private fun Section(header: String? = null, footer: String? = null, content: @Composable () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        header?.let { Text(it.uppercase(), fontSize = 12.sp, color = RadioColors.muted, modifier = Modifier.padding(start = 4.dp)) }
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(RadioColors.surface).padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) { content() }
        footer?.let { Text(it, fontSize = 12.sp, color = RadioColors.muted, modifier = Modifier.padding(horizontal = 4.dp)) }
    }
}

@Composable
private fun Label(text: String) = Text(text, fontSize = 14.sp, color = RadioColors.muted)

@Composable
private fun ToggleRow(title: String, checked: Boolean, hint: String? = null, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 40.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, color = RadioColors.text, fontSize = 15.sp)
            hint?.let { Text(it, color = RadioColors.muted, fontSize = 12.sp) }
        }
        Switch(checked, onChange, colors = SwitchDefaults.colors(checkedTrackColor = RadioColors.lime,
            checkedThumbColor = Color.Black))
    }
}

@Composable
private fun <T> Segments(options: List<T>, selected: T, title: (T) -> String, onSelect: (T) -> Unit) {
    SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
        options.forEachIndexed { i, option ->
            SegmentedButton(selected = option == selected, onClick = { onSelect(option) },
                shape = SegmentedButtonDefaults.itemShape(i, options.size),
                colors = SegmentedButtonDefaults.colors(activeContainerColor = RadioColors.surface2,
                    activeContentColor = RadioColors.lime, inactiveContainerColor = RadioColors.surface,
                    inactiveContentColor = RadioColors.muted)) {
                Text(title(option))
            }
        }
    }
}

@Composable
private fun SelectionPage(model: RadioModel) {
    val scope = rememberCoroutineScope()
    var since by androidx.compose.runtime.saveable.rememberSaveable { mutableStateOf(java.util.Calendar.getInstance().apply {
        set(java.util.Calendar.HOUR_OF_DAY, 0); set(java.util.Calendar.MINUTE, 0); set(java.util.Calendar.SECOND, 0); set(java.util.Calendar.MILLISECOND, 0)
    }.timeInMillis) }
    var until by androidx.compose.runtime.saveable.rememberSaveable { mutableStateOf(System.currentTimeMillis()) }
    var rows by remember { mutableStateOf(emptyList<SelectionItem>()) }
    var total by remember { mutableStateOf(0) }
    var searched by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var applied by remember { mutableStateOf<Triple<String, Long, Long>?>(null) }
    var job by remember { mutableStateOf<kotlinx.coroutines.Job?>(null) }
    var generation by remember { mutableStateOf(0) }
    val terms = model.settings.selectionTerms
    val phrases = terms.split(',', ';', '\n').map { it.trim() }.filter { it.isNotEmpty() }.distinct()
    val changed = applied != null && applied != Triple(terms, since, until)

    fun search(more: Boolean = false) {
        job?.cancel(); generation += 1
        val token = generation
        val query = if (more) applied ?: return else Triple(terms, since, until)
        val offset = if (more) rows.size else 0
        if (!more) { rows = emptyList(); total = 0; searched = false }
        busy = true; error = null
        job = scope.launch {
            try {
                val result = model.fetchSelection(query.first, query.second, query.third, offset)
                if (token == generation) {
                    rows = (rows + result.items).distinctBy { it.id }
                    total = result.total; searched = true; applied = query
                }
            } catch (e: kotlinx.coroutines.CancellationException) { throw e }
            catch (e: Exception) { if (token == generation) error = if (e is java.io.IOException) "Pi недоступний. Перевірте Tailscale та спробуйте ще раз" else e.message ?: "Не вдалося прочитати відповідь Pi" }
            finally { if (token == generation) busy = false }
        }
    }
    Column(Modifier.fillMaxSize().padding(start = 20.dp, end = 20.dp, top = 14.dp, bottom = 40.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Вибірка", fontSize = 28.sp, fontWeight = FontWeight.Bold, color = RadioColors.text)
        androidx.compose.foundation.lazy.LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            items(phrases) { phrase ->
                Text(phrase, color = RadioColors.lime, fontSize = 12.sp,
                    modifier = Modifier.clip(RoundedCornerShape(20.dp)).background(RadioColors.surface2).padding(horizontal = 10.dp, vertical = 5.dp))
            }
        }
        if (phrases.isEmpty()) Text("Додайте фрази в налаштуваннях рації", color = RadioColors.muted, fontSize = 13.sp)
        SelectionDate("Від", since) { since = it }
        SelectionDate("До", until) { until = it }
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
            androidx.compose.material3.TextButton(onClick = {
                until = System.currentTimeMillis()
                since = java.util.Calendar.getInstance().apply { set(java.util.Calendar.HOUR_OF_DAY, 0); set(java.util.Calendar.MINUTE, 0); set(java.util.Calendar.SECOND, 0); set(java.util.Calendar.MILLISECOND, 0) }.timeInMillis
            }) { Text("Сьогодні", fontSize = 11.sp) }
            androidx.compose.material3.TextButton(onClick = { until = System.currentTimeMillis(); since = until - 86400000L }) { Text("24 год", fontSize = 11.sp) }
            androidx.compose.material3.TextButton(onClick = { until = System.currentTimeMillis(); since = until - 7 * 86400000L }) { Text("7 днів", fontSize = 11.sp) }
        }
        androidx.compose.material3.Button(onClick = { search() }, enabled = !busy && phrases.isNotEmpty() && since < until) {
            Text(if (busy) "Пошук…" else "Знайти")
        }
        if (since >= until) Text("Початок має бути раніше завершення", color = RadioColors.bad, fontSize = 12.sp)
        error?.let { Text(it, color = RadioColors.bad, fontSize = 12.sp) }
        if (changed) Text("Фільтри змінено — натисніть «Знайти»", color = RadioColors.muted, fontSize = 12.sp)
        if (searched) Text("Знайдено: $total", color = RadioColors.muted, fontSize = 12.sp)
        LazyColumn(Modifier.weight(1f), contentPadding = androidx.compose.foundation.layout.PaddingValues(bottom = 20.dp)) {
            if (searched && rows.isEmpty() && !busy && error == null) item { Text("За цей період збігів немає", color = RadioColors.muted) }
            items(rows, key = { it.id }) { row ->
                Column(Modifier.fillMaxWidth().padding(vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    val date = Date((row.created * 1000).toLong())
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(java.text.SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(date), color = RadioColors.lime,
                            fontSize = 23.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
                        Text(java.text.SimpleDateFormat("dd.MM.yyyy", Locale.getDefault()).format(date), color = RadioColors.muted, fontSize = 12.sp)
                    }
                    Text(row.text, color = RadioColors.text, fontSize = 15.sp)
                    Text((if (row.reviewed) "Розмічено · " else "Без розмітки · ") + row.mentions.joinToString(" · "), color = RadioColors.muted, fontSize = 11.sp)
                }
                HorizontalDivider(color = RadioColors.border)
            }
            if (rows.size < total) item {
                androidx.compose.material3.TextButton(onClick = { search(true) }, enabled = !busy && !changed) { Text("Ще записи (${rows.size}/$total)") }
            }
        }
    }
}

@Composable
private fun SelectionDate(label: String, value: Long, onChange: (Long) -> Unit) {
    val context = androidx.compose.ui.platform.LocalContext.current
    val formatted = java.text.SimpleDateFormat("dd.MM.yyyy HH:mm", Locale.getDefault()).format(Date(value))
    androidx.compose.material3.OutlinedButton(onClick = {
        val at = java.util.Calendar.getInstance().apply { timeInMillis = value }
        android.app.DatePickerDialog(context, { _, year, month, day ->
            at.set(year, month, day)
            android.app.TimePickerDialog(context, { _, hour, minute ->
                at.set(java.util.Calendar.HOUR_OF_DAY, hour); at.set(java.util.Calendar.MINUTE, minute)
                at.set(java.util.Calendar.SECOND, 0); at.set(java.util.Calendar.MILLISECOND, 0)
                onChange(at.timeInMillis)
            }, at.get(java.util.Calendar.HOUR_OF_DAY), at.get(java.util.Calendar.MINUTE), true).show()
        }, at.get(java.util.Calendar.YEAR), at.get(java.util.Calendar.MONTH), at.get(java.util.Calendar.DAY_OF_MONTH)).show()
    }, modifier = Modifier.fillMaxWidth()) { Text("$label: $formatted") }
}
