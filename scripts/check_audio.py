"""開発用: 既定マイクの RMS を表示（Voxera 本体とは独立）。"""
import sounddevice as sd
import numpy as np
import time

def list_devices():
    print("Available Audio Devices:")
    devices = sd.query_devices()
    print(devices)
    print("-" * 30)
    print(f"Default Input Device: {sd.default.device[0]}")
    return sd.default.device[0]

def monitor_audio(device_id):
    print(f"\nMonitoring Device ID: {device_id}")
    print("Please speak into your microphone... (Press Ctrl+C to stop)")
    
    def callback(indata, frames, time, status):
        if status:
            print(status)
        rms = np.sqrt(np.mean(indata**2))
        vol_bar = "#" * int(rms * 100)
        print(f"\rRMS: {rms:.4f} |{vol_bar.ljust(50)}|", end="")

    try:
        with sd.InputStream(device=device_id, channels=1, callback=callback):
            while True:
                time.sleep(0.1)
    except KeyboardInterrupt:
        print("\nstopped.")
    except Exception as e:
        print(f"\nError: {e}")

if __name__ == "__main__":
    default_in = list_devices()
    # You can change this index to test other devices if needed
    monitor_audio(default_in)
