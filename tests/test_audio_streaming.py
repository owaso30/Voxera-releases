import threading

import numpy as np

from core.audio import AudioRecorder


def test_stop_recording_uses_end_and_drain():
    r = AudioRecorder.__new__(AudioRecorder)
    r.sample_rate = 16000
    r._stream_sample_rate = 16000
    r._stream_input_channels = 1
    r.channels = 1
    r.buffer = [np.ones((5, 1), dtype=np.float32)]
    r.lock = threading.Lock()
    r.is_recording = True
    r._smoothed_level = 0.5
    r.level_callback = None

    audio = r.stop_recording()
    assert audio.shape == (5,)
    assert not r.is_recording
    assert r.buffer == []
