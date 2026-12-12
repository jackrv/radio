import numpy as np

from shared.audio import prepare_audio


def test_prepare_audio_calculates_rms():
    samples = np.array([16384, -16384], dtype=np.int16)
    audio, rms = prepare_audio(samples.tobytes(), 0.0, False)

    assert np.allclose(audio, [0.5, -0.5])
    assert abs(rms - 0.5) < 1e-6


def test_prepare_audio_normalizes_peak():
    samples = np.array([8192, -16384], dtype=np.int16)
    audio, rms = prepare_audio(samples.tobytes(), 0.0, True)

    assert abs(rms - np.sqrt(0.15625)) < 1e-6
    assert np.isclose(np.max(np.abs(audio)), 0.9)


def test_prepare_audio_handles_empty_pcm():
    audio, rms = prepare_audio(b"", 0.02, True)

    assert audio.size == 0
    assert rms == 0.0


def test_prepare_audio_handles_silence():
    pcm = np.zeros(1600, dtype=np.int16).tobytes()

    audio, rms = prepare_audio(pcm, 0.02, True)

    assert np.all(audio == 0)
    assert rms == 0.0
