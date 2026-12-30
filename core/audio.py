"""
オーディオレコーダー

マイクからの音声録音を管理し、リアルタイムで音声データを収集する。
VAD（音声活動検出）と無音タイムアウトによる自動停止にも対応する。
"""
import logging
import sounddevice as sd
import numpy as np
import threading
import time as _time
import math
from typing import Callable

from scipy import signal as scipy_signal

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# レベルメーター用の定数
# ---------------------------------------------------------------------------
# RMS → dB → 0..1 に写像するレンジ (dB)
_LEVEL_DB_FLOOR = -58.0
_LEVEL_DB_CEIL = -20.0
_LEVEL_DB_RANGE = _LEVEL_DB_CEIL - _LEVEL_DB_FLOOR

# VAD 未満帯の抑え（大きいほど弱音でもゲージが伸びる）
_LEVEL_METER_SUB_CAP = 0.22
# 低レベルを抑える指数（1 に近いほど線形に近い）
_LEVEL_METER_EXPONENT = 1.28

# 追従 (up) / 減衰 (down) のスムージング係数
_SMOOTH_UP = 0.34
_SMOOTH_DOWN = 0.22

class AudioRecorder:
    """マイク録音とリアルタイム音声レベル監視を行う。"""

    # VAD / 無音タイムアウト共通のしきい値
    VOICE_THRESHOLD_DB = -40.0
    VOICE_THRESHOLD_LINEAR = 10.0 ** (VOICE_THRESHOLD_DB / 20.0)

    # ストリームの blocksize 倍率 (sample_rate × _BLOCK_SEC)
    _BLOCK_SEC = 0.1

    # ---------------------------------------------------------------------------
    # ライフサイクル
    # ---------------------------------------------------------------------------

    def __init__(
        self,
        sample_rate: int = 16000,
        channels: int = 1,
    ):
        self.sample_rate = sample_rate
        self.channels = channels
        self.buffer: list[np.ndarray] = []
        self.stream: sd.InputStream | None = None
        self.is_recording = False
        self.lock = threading.Lock()

        # UI レベルメーター
        self.level_callback: Callable[[float], None] | None = None
        self._smoothed_level = 0.0
        # 実ストリームのサンプルレート（多くのデバイスは 44.1k/48k のみ）。バッファは常に sample_rate にリサンプル後で蓄積。
        self._stream_sample_rate: int = int(sample_rate)
        self._stream_input_channels: int = int(channels)

        # 無音タイムアウト
        self._silence_timeout: float = 0.0
        self._silence_timeout_callback: Callable[[], None] | None = None
        self._last_voice_time: float = 0.0
        self._timeout_fired = False

    # ---------------------------------------------------------------------------
    # オーディオストリームコールバック (PortAudio リアルタイムスレッドから呼ばれる)
    # ---------------------------------------------------------------------------

    def callback(self, indata, frames, time, status):
        # Bluetooth 切断やオーバーフローは status に出る。コールバック例外でストリームを落とさない。
        if status:
            logger.debug("audio callback status: %s", status)
        try:
            chunk = self._resample_block_to_target(self._to_mono_float(indata))
        except Exception:
            return
        should_update = False
        with self.lock:
            if self.is_recording:
                self.buffer.append(chunk.copy())
                should_update = True

        if not should_update:
            return

        try:
            if chunk.size == 0:
                return
            rms = float(np.sqrt(np.mean(np.square(chunk))))

            # --- レベルメーター更新（VAD 未満はほぼ 0 に近づける）---
            db = 20.0 * math.log10(max(rms, 1e-7))
            linear = (db - _LEVEL_DB_FLOOR) / _LEVEL_DB_RANGE
            linear = max(0.0, min(1.0, linear))
            voice_ref = (AudioRecorder.VOICE_THRESHOLD_DB - _LEVEL_DB_FLOOR) / _LEVEL_DB_RANGE
            voice_ref = max(0.05, min(0.95, voice_ref))
            if linear <= voice_ref:
                t = linear / voice_ref
                normalized = math.pow(t, _LEVEL_METER_EXPONENT) * _LEVEL_METER_SUB_CAP
            else:
                t = (linear - voice_ref) / (1.0 - voice_ref)
                rest = 1.0 - _LEVEL_METER_SUB_CAP
                normalized = _LEVEL_METER_SUB_CAP + math.pow(t, 0.88) * rest
            normalized = max(0.0, min(1.0, normalized))

            alpha = _SMOOTH_UP if normalized > self._smoothed_level else _SMOOTH_DOWN
            self._smoothed_level += alpha * (normalized - self._smoothed_level)

            if self.level_callback:
                self.level_callback(self._smoothed_level)

            # --- 無音タイムアウト監視 ---
            now = _time.monotonic()
            if rms >= self.VOICE_THRESHOLD_LINEAR:
                self._last_voice_time = now

            timeout = self._silence_timeout
            if (timeout > 0
                    and not self._timeout_fired
                    and now - self._last_voice_time >= timeout):
                self._timeout_fired = True
                cb = self._silence_timeout_callback
                if cb:
                    threading.Thread(target=cb, daemon=True).start()

        except Exception:
            pass

    # ---------------------------------------------------------------------------
    # 録音操作
    # ---------------------------------------------------------------------------

    def _close_stream_safely(self) -> None:
        """ストリームを停止して破棄する（失敗しても参照は切る）。"""
        s = self.stream
        self.stream = None
        if s is None:
            return
        try:
            s.stop()
        except Exception:
            pass
        try:
            s.close()
        except Exception:
            pass

    def _input_device_info(self, device: int | None) -> dict:
        if device is None:
            return dict(sd.query_devices(kind='input'))
        return dict(sd.query_devices(device, 'input'))

    def _sample_rates_to_try(self, device: int | None) -> list[int]:
        """16k → 44.1k / 48k → デバイス既定 → 8k の順で試す（WASAPI / Bluetooth HFP）。"""
        try:
            info = self._input_device_info(device)
            dsr = int(round(float(info.get('default_samplerate') or 48000)))
        except Exception:
            dsr = 48000
        out: list[int] = []
        # 16k → 44.1/48k → デバイス既定 → Bluetooth HFP で多い 8k
        for r in (self.sample_rate, 44100, 48000, dsr, 8000):
            if r > 0 and r not in out:
                out.append(r)
        return out or [self.sample_rate]

    @staticmethod
    def _stream_channels_to_try(device: int | None) -> list[int]:
        """WASAPI はステレオのみのマイクがあるため 1ch のあと 2ch を試す。"""
        try:
            if device is None:
                info = sd.query_devices(kind='input')
            else:
                info = sd.query_devices(device, 'input')
            mx = int(info.get('max_input_channels') or 1)
        except Exception:
            mx = 1
        if mx >= 2:
            return [1, 2]
        return [1]

    @staticmethod
    def _to_mono_float(indata: np.ndarray) -> np.ndarray:
        """インターリーブ / (frames, ch) をモノラル float32 1 次元に。"""
        x = np.asarray(indata, dtype=np.float32, copy=False)
        if x.ndim == 1:
            return x
        if x.ndim == 2:
            if x.shape[1] >= 2:
                return np.mean(x, axis=1).astype(np.float32, copy=False)
            return x[:, 0].astype(np.float32, copy=False)
        return x.reshape(-1).astype(np.float32, copy=False)

    def _resample_block_to_target(self, indata: np.ndarray) -> np.ndarray:
        """ストリームレート → self.sample_rate（モノラル float32 1 次元）。"""
        if self._stream_sample_rate == self.sample_rate:
            return np.asarray(indata, dtype=np.float32, copy=True)
        flat = np.asarray(indata, dtype=np.float32).reshape(-1)
        if flat.size == 0:
            return flat
        num_out = max(
            1,
            int(round(flat.size * self.sample_rate / self._stream_sample_rate)),
        )
        out = scipy_signal.resample(flat, num_out)
        return out.astype(np.float32, copy=False)

    def _input_stream_kwargs(self, stream_sr: int, stream_channels: int) -> dict:
        return dict(
            samplerate=int(stream_sr),
            channels=int(stream_channels),
            callback=self.callback,
            dtype='float32',
            blocksize=max(16, int(stream_sr * self._BLOCK_SEC)),
        )

    def start_recording(self) -> None:
        """録音を開始する。バッファをクリアし、毎回ストリームを開き直す（デバイス切替後の KS エラー対策）。"""
        with self.lock:
            self.buffer = []
            self.is_recording = True
            self._smoothed_level = 0.0
            self._last_voice_time = _time.monotonic()
            self._timeout_fired = False

        self._close_stream_safely()
        self._stream_sample_rate = self.sample_rate
        self._stream_input_channels = self.channels

        last_err: Exception | None = None
        for retry in (0, 1):
            if retry:
                _time.sleep(0.12)
            for stream_ch in self._stream_channels_to_try(None):
                for stream_sr in self._sample_rates_to_try(None):
                    try:
                        self.stream = sd.InputStream(
                            **self._input_stream_kwargs(stream_sr, stream_ch),
                        )
                        self.stream.start()
                        self._stream_sample_rate = int(stream_sr)
                        self._stream_input_channels = int(stream_ch)
                        return
                    except Exception as e:
                        last_err = e
                        self._close_stream_safely()

        with self.lock:
            self.is_recording = False
        if last_err is not None:
            raise last_err
        raise RuntimeError("Could not open microphone stream")

    def end_recording_input(self) -> None:
        """コールバックによるバッファ追記のみ停止する（バッファは保持）。"""
        with self.lock:
            self.is_recording = False
            self._smoothed_level = 0.0
            if self.level_callback:
                try:
                    self.level_callback(0.0)
                except Exception:
                    pass

    def drain_remaining_audio(self) -> np.ndarray:
        """録音入力が止まったあと、バッファ残りを取り出して空にする。"""
        with self.lock:
            if not self.buffer:
                return np.array([], dtype=np.float32)

            audio_data = np.concatenate(self.buffer, axis=0)
            self.buffer = []
            if audio_data.ndim > 1:
                audio_data = audio_data.flatten()
            return audio_data.astype(np.float32, copy=False)

    def total_buffer_samples(self) -> int:
        """現在バッファ内のモノラル換算サンプル数。"""
        with self.lock:
            return sum(int(b.reshape(-1).size) for b in self.buffer)

    def copy_prefix_samples(self, n: int) -> np.ndarray:
        """先頭から最大 n サンプルをコピーして返す（バッファは変更しない）。"""
        if n <= 0:
            return np.array([], dtype=np.float32)
        with self.lock:
            total = sum(int(b.reshape(-1).size) for b in self.buffer)
            if total == 0:
                return np.array([], dtype=np.float32)
            take = min(n, total)
            parts: list[np.ndarray] = []
            remaining = take
            for block in self.buffer:
                flat = block.reshape(-1)
                blen = int(flat.size)
                if remaining == 0:
                    break
                if blen <= remaining:
                    parts.append(np.asarray(flat, dtype=np.float32, copy=True))
                    remaining -= blen
                else:
                    parts.append(np.asarray(flat[:remaining], dtype=np.float32, copy=True))
                    break
            if not parts:
                return np.array([], dtype=np.float32)
            return np.concatenate(parts).astype(np.float32, copy=False)

    def pop_prefix_samples(self, n: int) -> np.ndarray | None:
        """バッファ先頭から n サンプルを切り出す。不足時は None。

        呼び出し側は self.lock を保持したまま呼ばないこと。
        """
        if n <= 0:
            return np.array([], dtype=np.float32)

        with self.lock:
            total = sum(int(b.reshape(-1).size) for b in self.buffer)
            if total < n:
                return None

            parts: list[np.ndarray] = []
            remaining = n
            kept: list[np.ndarray] = []

            for block in self.buffer:
                flat = block.reshape(-1)
                blen = int(flat.size)
                if remaining == 0:
                    kept.append(block)
                    continue
                if blen <= remaining:
                    parts.append(np.asarray(flat, dtype=np.float32))
                    remaining -= blen
                else:
                    parts.append(np.asarray(flat[:remaining], dtype=np.float32))
                    rest_flat = flat[remaining:]
                    remaining = 0
                    if block.ndim > 1:
                        ch = int(block.shape[1])
                        rest = rest_flat.reshape(-1, ch).astype(np.float32, copy=False)
                    else:
                        rest = rest_flat.astype(np.float32, copy=False)
                    kept.append(rest)

            self.buffer = kept
            if not parts:
                return None
            return np.concatenate(parts).astype(np.float32, copy=False)

    def stop_recording(self) -> np.ndarray:
        """録音を停止し、バッファに蓄積された音声データを返す。"""
        self.end_recording_input()
        audio_data = self.drain_remaining_audio()
        return audio_data

    # ---------------------------------------------------------------------------
    # 簡易 VAD (Voice Activity Detection)
    # ---------------------------------------------------------------------------

    @staticmethod
    def has_voice_activity(
        audio_data: np.ndarray,
        sample_rate: int = 16000,
        *,
        frame_ms: int = 30,
        energy_threshold_db: float = VOICE_THRESHOLD_DB,
        min_voiced_ms: int = 150,
    ) -> bool:
        """短フレームごとに RMS を計測し、音声活動があるか判定する。

        閾値を超えるフレームが min_voiced_ms 以上続けば音声ありとみなす。
        API 呼び出し前にクライアント側で判定することでトークン消費を防ぐ。
        """
        if len(audio_data) == 0:
            return False

        frame_len = int(sample_rate * frame_ms / 1000)
        if frame_len == 0:
            return False

        threshold_linear = 10.0 ** (energy_threshold_db / 20.0)
        min_voiced_frames = max(1, int(min_voiced_ms / frame_ms))

        voiced = 0
        for start in range(0, len(audio_data) - frame_len + 1, frame_len):
            frame = audio_data[start : start + frame_len]
            rms = float(np.sqrt(np.mean(np.square(frame))))
            if rms >= threshold_linear:
                voiced += 1
                if voiced >= min_voiced_frames:
                    return True
        return False

    # ---------------------------------------------------------------------------
    # 設定
    # ---------------------------------------------------------------------------

    def set_silence_timeout(
        self,
        timeout_seconds: float,
        callback: Callable[[], None] | None,
    ) -> None:
        """無音タイムアウトを設定する。timeout_seconds <= 0 で無効化。"""
        self._silence_timeout = timeout_seconds
        self._silence_timeout_callback = callback

    def set_level_callback(self, callback: Callable[[float], None] | None) -> None:
        """録音レベル更新コールバックを設定する。"""
        self.level_callback = callback

    def cleanup(self) -> None:
        """オーディオストリームを閉じてリソースを解放する。"""
        self._close_stream_safely()
