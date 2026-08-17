"""
Entry point. Run: python main.py

Type commands like:
  copy the text from this area and paste it into notepad
  open chrome
  click next and copy the text into notepad

Voice input uses faster-whisper (offline, high accuracy).
Model is downloaded automatically on first run (~74 MB for base.en).
"""

import config
from core.orchestrator import Agent

_VIRTUAL_DEVICE_KEYWORDS = ["steam", "sound mapper", "primary sound capture",
                             "virtual", "wave out mix", "stereo mix", "what u hear"]


def _detect_input_device() -> int | None:
    """
    Prompt the user to speak, then scan MME input devices and return the index
    with the strongest live signal. Running the scan while the user speaks means
    the active mic wins over always-on ambient microphones (e.g. laptop arrays).
    """
    import struct, math, time, pyaudio

    p = pyaudio.PyAudio()
    mme_api = next(
        (i for i in range(p.get_host_api_count())
         if p.get_host_api_info_by_index(i)["name"] == "MME"),
        0,
    )
    candidates = [
        i for i in range(p.get_device_count())
        if p.get_device_info_by_index(i)["hostApi"] == mme_api
        and p.get_device_info_by_index(i)["maxInputChannels"] >= 1
        and not any(kw in p.get_device_info_by_index(i)["name"].lower()
                    for kw in _VIRTUAL_DEVICE_KEYWORDS)
    ]

    if not candidates:
        p.terminate()
        print("No suitable microphone found — using OS default.")
        return None

    print(f"Speak now to identify your microphone ({len(candidates)} devices)...", flush=True)
    time.sleep(0.5)

    best_idx, best_rms, best_name = None, 0.0, ""
    for i in candidates:
        d = p.get_device_info_by_index(i)
        try:
            ch = min(int(d["maxInputChannels"]), 2)
            rate = int(d["defaultSampleRate"])
            frames = rate // 2
            s = p.open(format=pyaudio.paInt16, channels=ch, rate=rate,
                       input=True, frames_per_buffer=frames, input_device_index=i)
            data = s.read(frames, exception_on_overflow=False)
            s.stop_stream(); s.close()
            samples = struct.unpack(str(len(data) // 2) + "h", data)
            rms = math.sqrt(sum(x * x for x in samples) / len(samples)) if samples else 0.0
            if rms > best_rms:
                best_rms, best_idx, best_name = rms, i, d["name"]
        except Exception:
            continue

    p.terminate()
    if best_idx is not None:
        print(f"Using microphone: [{best_idx}] {best_name}  (RMS={best_rms:.0f})")
    else:
        print("No active microphone found — using OS default.")
    return best_idx


def _load_whisper_model():
    """Load faster-whisper once at startup. Model is auto-downloaded on first run."""
    from faster_whisper import WhisperModel
    print(f"Loading voice model ({config.WHISPER_MODEL_SIZE})...", flush=True)
    model = WhisperModel(config.WHISPER_MODEL_SIZE, device="cpu", compute_type="int8")
    print("Voice model ready.\n")
    return model


def listen_voice(model, device_index: int | None) -> str:
    """
    Record until the user pauses, then transcribe with faster-whisper.

    Flow:
      1. Measure noise floor for 0.4 s → set silence threshold adaptively.
      2. Record in 1024-sample chunks; start buffering once speech detected.
      3. Stop after 1.5 s of silence following speech, or 15 s total.
      4. Feed recorded audio to Whisper for transcription.
    """
    import numpy as np
    import pyaudio

    RATE = 16000
    CHUNK = 1024
    SILENCE_SECS = 1.5
    MAX_SECS = 15

    p = pyaudio.PyAudio()
    stream = p.open(format=pyaudio.paInt16, channels=1, rate=RATE,
                    input=True, frames_per_buffer=CHUNK,
                    input_device_index=device_index)

    try:
        # --- calibrate noise floor ---
        noise_samples = []
        for _ in range(int(0.4 * RATE / CHUNK)):
            data = stream.read(CHUNK, exception_on_overflow=False)
            noise_samples.append(np.frombuffer(data, dtype=np.int16).astype(np.float32))
        noise_rms = float(np.sqrt(np.mean(np.concatenate(noise_samples) ** 2)))
        threshold = max(noise_rms * 4, 300)

        print("Listening... (speak your command, then pause)")

        frames = []
        silent_chunks = 0
        speech_started = False
        silence_limit = int(SILENCE_SECS * RATE / CHUNK)
        max_chunks = int(MAX_SECS * RATE / CHUNK)

        for _ in range(max_chunks):
            data = stream.read(CHUNK, exception_on_overflow=False)
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
            rms = float(np.sqrt(np.mean(samples ** 2)))

            if rms > threshold:
                speech_started = True
                silent_chunks = 0
                frames.append(data)
                bar = min(int(rms / threshold * 10), 20)
                print(f"\r[{'#' * bar:<20}] {rms:.0f}  ", end="", flush=True)
            elif speech_started:
                frames.append(data)
                silent_chunks += 1
                if silent_chunks >= silence_limit:
                    break

        print("\rProcessing...                              ", flush=True)

        if not frames:
            return ""

        audio_np = (np.frombuffer(b"".join(frames), dtype=np.int16)
                    .astype(np.float32) / 32768.0)

        segments, _ = model.transcribe(
            audio_np,
            language="en",
            beam_size=5,
            condition_on_previous_text=False,
            vad_filter=True,          # skip silent segments
        )
        text = " ".join(seg.text.strip() for seg in segments).strip().strip(".")
        return text

    finally:
        stream.stop_stream()
        stream.close()
        p.terminate()


def main():
    agent = Agent()
    print("Local Desktop Agent (v1) — type 'exit' to quit.")
    print("Example: copy the text from this area and paste it into notepad\n")

    voice_device = config.VOICE_DEVICE
    whisper_model = None
    if config.VOICE_ENABLED:
        if voice_device is None:
            voice_device = _detect_input_device()
        whisper_model = _load_whisper_model()

    while True:
        try:
            if config.VOICE_ENABLED:
                command = listen_voice(whisper_model, voice_device)
                if command:
                    print(f"Heard: {command}")
            else:
                command = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break

        if not command:
            continue
        if command.lower() in ("exit", "quit"):
            break

        agent.run(command)

    print("Goodbye.")


if __name__ == "__main__":
    main()
