import numpy as np


def prepare_audio(pcm, min_rms: float, normalize: bool):
    """Преобразует PCM int16 в float32 и подготавливает звук для Whisper."""

    audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0

    if audio.size == 0:
        return audio, 0.0

    rms = float(np.sqrt(np.mean(audio ** 2)))

    if rms < min_rms:
        return audio, rms

    if normalize:
        peak = float(np.max(np.abs(audio)))
        if peak > 0:
            audio = audio / peak * 0.9

    return audio, rms
