package ua.radio345

import android.graphics.Bitmap
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.unit.IntSize
import kotlin.math.roundToInt
import kotlin.math.sqrt
import kotlin.random.Random

/** Змішує кольори та додає шум до округлення в 8 біт. */
internal class GlowBackground(
    private val background: Color,
    private val receiveColor: Color,
    private val transmitColor: Color,
) {
    private data class Frame(
        val size: IntSize,
        val receiveCenter: Offset,
        val receiveStrength: Float,
        val transmitCenter: Offset,
        val transmitStrength: Float,
        val radius: Float,
    )

    private val falloff = FloatArray(1025) { index ->
        val distance = sqrt(index / 1024f)
        1f - distance * distance * (3f - 2f * distance)
    }
    private val noise = Random(345).let { random ->
        FloatArray(4096) { 0.5f + 2f * (random.nextFloat() - random.nextFloat()) }
    }
    private var pixels = IntArray(0)
    private var bitmap: Bitmap? = null
    private var lastFrame: Frame? = null

    fun draw(
        scope: DrawScope,
        receiveCenter: Offset,
        receiveStrength: Float,
        transmitCenter: Offset,
        transmitStrength: Float,
        radius: Float,
    ): Unit = with(scope) {
        // Менші зміни дають менше половини кроку кольору навіть у найяскравішій ділянці.
        val receive = (receiveStrength * 512).roundToInt() / 512f
        val transmit = (transmitStrength * 512).roundToInt() / 512f
        if (receive <= 0f && transmit <= 0f) {
            drawRect(background)
            return@with
        }
        val destination = IntSize(size.width.roundToInt(), size.height.roundToInt())
        if (destination.width <= 0 || destination.height <= 0) return@with
        val frame = Frame(destination, receiveCenter, receive, transmitCenter, transmit, radius)
        if (frame != lastFrame) {
            render(frame)
            lastFrame = frame
        }
        val image = bitmap?.asImageBitmap() ?: return@with
        drawImage(image, dstSize = destination, filterQuality = FilterQuality.Low)
    }

    private fun render(frame: Frame) {
        // Одна точка градієнта на кілька фізичних пікселів, щоб дрібний шум зберігався при масштабуванні.
        val width = (frame.size.width + 3) / 4
        val height = (frame.size.height + 3) / 4
        val target = bitmap?.takeIf { it.width == width && it.height == height }
            ?: Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888).also {
                bitmap = it
                pixels = IntArray(width * height)
            }
        val stepX = frame.size.width.toFloat() / width
        val stepY = frame.size.height.toFloat() / height
        val distanceScale = 1024f / (frame.radius * frame.radius)
        val backgroundR = background.red * 255f
        val backgroundG = background.green * 255f
        val backgroundB = background.blue * 255f
        val receiveR = (receiveColor.red - background.red) * 255f
        val receiveG = (receiveColor.green - background.green) * 255f
        val receiveB = (receiveColor.blue - background.blue) * 255f
        val transmitR = (transmitColor.red - background.red) * 255f
        val transmitG = (transmitColor.green - background.green) * 255f
        val transmitB = (transmitColor.blue - background.blue) * 255f
        var pixel = 0
        for (row in 0 until height) {
            val y = (row + 0.5f) * stepY
            val rxY = y - frame.receiveCenter.y
            val txY = y - frame.transmitCenter.y
            val noiseRow = (row and 63) * 64
            for (column in 0 until width) {
                val x = (column + 0.5f) * stepX
                val rxX = x - frame.receiveCenter.x
                val txX = x - frame.transmitCenter.x
                val tx = strength((txX * txX + txY * txY) * distanceScale, frame.transmitStrength)
                val rx = strength((rxX * rxX + rxY * rxY) * distanceScale, frame.receiveStrength) * (1f - tx)
                val dither = noise[noiseRow + (column and 63)]
                val red = channel(backgroundR + receiveR * rx + transmitR * tx + dither)
                val green = channel(backgroundG + receiveG * rx + transmitG * tx + dither)
                val blue = channel(backgroundB + receiveB * rx + transmitB * tx + dither)
                pixels[pixel++] = (0xff shl 24) or (red shl 16) or (green shl 8) or blue
            }
        }
        target.setPixels(pixels, 0, width, 0, 0, width, height)
    }

    private fun strength(distance: Float, opacity: Float): Float =
        if (distance < 1024f) falloff[distance.toInt()] * opacity else 0f

    private fun channel(value: Float): Int = value.toInt().coerceIn(0, 255)
}
