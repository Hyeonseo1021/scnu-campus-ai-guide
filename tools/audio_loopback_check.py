"""스피커 재생이 마이크의 끼어들기 감지에 미치는 영향을 측정한다.

녹음은 메모리에서만 처리하며 파일이나 음성 원문을 저장하지 않는다.
"""

import argparse
import io
import threading
import wave

import numpy as np
import sounddevice as sd

from app import VadRecorder, synthesize


def rms(samples):
    return round(float(np.sqrt(np.mean(samples * samples))), 5)


def vad_events(samples, guarded):
    recorder = VadRecorder()
    recorder.set_interruption_mode(True)
    events = []
    for offset in range(0, len(samples) - 511, 512):
        frame = (np.clip(samples[offset:offset + 512], -1, 1) * 32767).astype("<i2")
        event, _ = (
            recorder.feed_interruption(frame.tobytes())
            if guarded else recorder.feed(frame.tobytes())
        )
        if event:
            events.append(event)
    return events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--devices", action="store_true", help="오디오 장치 목록만 출력")
    parser.add_argument("--input", type=int, help="마이크 장치 번호")
    parser.add_argument("--output", type=int, help="스피커 장치 번호")
    parser.add_argument("--level", type=float, default=0.15, help="재생 진폭, 기본값 0.15")
    args = parser.parse_args()
    if args.devices:
        print(sd.query_devices())
        return
    if not 0 < args.level <= 0.3:
        parser.error("--level은 0보다 크고 0.3 이하여야 합니다.")

    input_device = args.input if args.input is not None else sd.default.device[0]
    output_device = args.output if args.output is not None else sd.default.device[1]
    rate = int(sd.query_devices(output_device)["default_samplerate"])
    sd.check_input_settings(device=input_device, channels=1, samplerate=rate)
    sd.check_output_settings(device=output_device, channels=2, samplerate=rate)

    wav = wave.open(io.BytesIO(synthesize("안녕하세요. 무엇을 도와드릴까요?")), "rb")
    source = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768
    voice = np.interp(
        np.arange(int(len(source) * rate / wav.getframerate())) * wav.getframerate() / rate,
        np.arange(len(source)),
        source,
    )
    signal = np.concatenate([np.zeros(rate // 2), voice * args.level, np.zeros(rate)])
    recorded = []
    position = 0
    finished = threading.Event()

    def callback(indata, outdata, frames, time_info, status):
        nonlocal position
        recorded.append(indata[:, 0].copy())
        segment = signal[position:position + frames]
        outdata[:] = 0
        if len(segment):
            outdata[:len(segment), 0] = segment
            outdata[:len(segment), 1] = segment
        position += frames
        if position >= len(signal):
            raise sd.CallbackStop

    with sd.Stream(
        device=(input_device, output_device),
        samplerate=rate,
        channels=(1, 2),
        dtype="float32",
        callback=callback,
        finished_callback=finished.set,
    ):
        if not finished.wait(len(signal) / rate + 5):
            raise RuntimeError("오디오 시험이 제한 시간 안에 끝나지 않았습니다.")

    microphone = np.concatenate(recorded)
    baseline = microphone[:rate // 2]
    during = microphone[rate // 2:rate // 2 + len(voice)]
    microphone_16k = np.interp(
        np.arange(int(len(microphone) * 16_000 / rate)) * rate / 16_000,
        np.arange(len(microphone)),
        microphone,
    )
    print({
        "input_device": input_device,
        "output_device": output_device,
        "baseline_rms": rms(baseline),
        "playback_rms": rms(during),
        "raw_vad_events": vad_events(microphone_16k, guarded=False),
        "guarded_interrupt_events": vad_events(microphone_16k, guarded=True),
    })


if __name__ == "__main__":
    main()
