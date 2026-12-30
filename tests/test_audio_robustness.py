import threading

import numpy as np

from core.audio import AudioRecorder


def _bare_recorder() -> AudioRecorder:
    r = AudioRecorder.__new__(AudioRecorder)
    r.sample_rate = 16000
    r.channels = 1
    r.buffer = []
    r.stream = None
    r.is_recording = True
    r.lock = threading.Lock()
    r.level_callback = None
    r._smoothed_level = 0.0
    r._stream_sample_rate = 16000
    r._stream_input_channels = 1
    r._silence_timeout = 0.0
    r._silence_timeout_callback = None
    r._last_voice_time = 0.0
    r._timeout_fired = False
    return r


def test_sample_rates_include_hfp_8k(monkeypatch):
    r = _bare_recorder()

    def fake_info(device):
        return {"default_samplerate": 16000}

    monkeypatch.setattr(r, "_input_device_info", fake_info)
    rates = r._sample_rates_to_try(None)
    assert rates[0] == 16000
    assert 8000 in rates
    assert 44100 in rates


def test_to_mono_float_averages_stereo():
    stereo = np.array([[0.2, 0.4], [0.0, 1.0]], dtype=np.float32)
    mono = AudioRecorder._to_mono_float(stereo)
    assert mono.shape == (2,)
    assert abs(float(mono[0]) - 0.3) < 1e-6


def test_resample_8k_to_16k_length():
    r = _bare_recorder()
    r._stream_sample_rate = 8000
    src = np.ones(800, dtype=np.float32) * 0.1
    out = r._resample_block_to_target(src)
    assert out.dtype == np.float32
    assert abs(len(out) - 1600) <= 2


def test_callback_survives_bad_input_and_keeps_prior_audio():
    r = _bare_recorder()
    good = np.ones((160, 1), dtype=np.float32) * 0.2
    r.callback(good, 160, None, None)
    assert r.total_buffer_samples() == 160
    r.callback(None, 0, None, "input overflow")
    assert r.total_buffer_samples() == 160


def test_low_volume_still_counts_as_voice_after_threshold():
    # VOICE_THRESHOLD_DB = -40 → linear ≈ 0.01。それより十分大きい低めの音。
    audio = np.ones(16000, dtype=np.float32) * 0.03
    assert AudioRecorder.has_voice_activity(audio, 16000) is True


def test_very_quiet_audio_is_not_voice():
    audio = np.ones(16000, dtype=np.float32) * 0.0005
    assert AudioRecorder.has_voice_activity(audio, 16000) is False
