"""
V2 Local Desktop Agent — entry point.

Run:  python v2/main.py

Describe multi-step tasks in plain language (text or voice).
The agent will observe the screen, plan, act, verify, and report back.

Requires Ollama running locally with a vision model pulled:
  ollama pull llama3.2-vision   # recommended (~7 GB)
  ollama serve
"""

import sys
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import v2.config as config
from v2.agent import run_task

_VIRTUAL_KEYWORDS = [
    "steam", "sound mapper", "primary sound capture",
    "virtual", "wave out mix", "stereo mix", "what u hear",
]


# ─── Mic auto-detection (same logic as V1) ───────────────────────────────────

def _detect_mic() -> int | None:
    import struct, math, time, pyaudio

    p = pyaudio.PyAudio()
    mme = next(
        (i for i in range(p.get_host_api_count())
         if p.get_host_api_info_by_index(i)["name"] == "MME"),
        0,
    )
    candidates = [
        i for i in range(p.get_device_count())
        if p.get_device_info_by_index(i)["hostApi"] == mme
        and p.get_device_info_by_index(i)["maxInputChannels"] >= 1
        and not any(kw in p.get_device_info_by_index(i)["name"].lower() for kw in _VIRTUAL_KEYWORDS)
    ]
    if not candidates:
        p.terminate()
        return None

    print(f"Speak to identify your microphone ({len(candidates)} devices)…", flush=True)
    time.sleep(0.5)

    best_idx, best_rms, best_name = None, 0.0, ""
    for i in candidates:
        d = p.get_device_info_by_index(i)
        try:
            ch    = min(int(d["maxInputChannels"]), 2)
            rate  = int(d["defaultSampleRate"])
            n     = rate // 2
            s     = p.open(format=pyaudio.paInt16, channels=ch, rate=rate,
                           input=True, frames_per_buffer=n, input_device_index=i)
            data  = s.read(n, exception_on_overflow=False)
            s.stop_stream(); s.close()
            vals  = struct.unpack(str(len(data) // 2) + "h", data)
            rms   = math.sqrt(sum(x * x for x in vals) / len(vals)) if vals else 0.0
            if rms > best_rms:
                best_rms, best_idx, best_name = rms, i, d["name"]
        except Exception:
            continue

    p.terminate()
    if best_idx is not None:
        print(f"Microphone: [{best_idx}] {best_name}")
    return best_idx


# ─── Voice transcription (faster-whisper, same as V1) ────────────────────────

def _load_whisper():
    from faster_whisper import WhisperModel
    print(f"Loading voice model ({config.WHISPER_MODEL_SIZE})…", flush=True)
    m = WhisperModel(config.WHISPER_MODEL_SIZE, device="cpu", compute_type="int8")
    print("Voice model ready.")
    return m


def _listen(model, device_index: int | None) -> str:
    import numpy as np, pyaudio

    RATE, CHUNK = 16000, 1024
    p      = pyaudio.PyAudio()
    stream = p.open(format=pyaudio.paInt16, channels=1, rate=RATE,
                    input=True, frames_per_buffer=CHUNK, input_device_index=device_index)
    try:
        # calibrate noise floor
        noise = [np.frombuffer(stream.read(CHUNK, exception_on_overflow=False),
                               dtype=np.int16).astype(np.float32)
                 for _ in range(int(0.4 * RATE / CHUNK))]
        threshold = max(float(np.sqrt(np.mean(np.concatenate(noise) ** 2))) * 4, 300)

        print("Listening… (describe your task, then pause)")
        frames, silent, started = [], 0, False
        silence_limit = int(1.5 * RATE / CHUNK)

        for _ in range(int(15 * RATE / CHUNK)):
            data    = stream.read(CHUNK, exception_on_overflow=False)
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
            rms     = float(np.sqrt(np.mean(samples ** 2)))

            if rms > threshold:
                started = True; silent = 0; frames.append(data)
                print(f"\r[{'#' * min(int(rms/threshold*10), 20):<20}] {rms:.0f}  ",
                      end="", flush=True)
            elif started:
                frames.append(data); silent += 1
                if silent >= silence_limit:
                    break

        if not frames:
            return ""
        print("\rProcessing…                              ", flush=True)
        audio = np.frombuffer(b"".join(frames), dtype=np.int16).astype(np.float32) / 32768.0
        segs, _ = model.transcribe(audio, language="en", beam_size=5,
                                   condition_on_previous_text=False, vad_filter=True)
        return " ".join(s.text.strip() for s in segs).strip().strip(".")
    finally:
        stream.stop_stream(); stream.close(); p.terminate()


# ─── Main loop ───────────────────────────────────────────────────────────────

def main():
    print("=" * 62)
    print("  Local Desktop Agent V2 — Visual AI Computer Operator")
    print("=" * 62)
    print(f"  Model : {config.OLLAMA_MODEL}  (via Ollama)")
    print(f"  Steps : up to {config.MAX_STEPS} per task")
    print()
    print("  If Ollama is not running:")
    print("    1. Install from https://ollama.com")
    print(f"    2. ollama pull {config.OLLAMA_MODEL}")
    print("    3. ollama serve")
    print()

    # Set up voice if enabled
    voice_device  = config.VOICE_DEVICE
    whisper_model = None
    if config.VOICE_ENABLED:
        if voice_device is None:
            voice_device = _detect_mic()
        whisper_model = _load_whisper()

    print("\nReady. Describe a task (or type 'exit').")
    print("Example: Open VS Code, find my latest Python project, run it,")
    print("         and tell me if there are any errors.\n")

    while True:
        try:
            if config.VOICE_ENABLED and whisper_model:
                task = _listen(whisper_model, voice_device)
                if task:
                    print(f"Task: {task}")
            else:
                task = input("Task> ").strip()
        except (EOFError, KeyboardInterrupt):
            break

        if not task:
            continue
        if task.lower() in ("exit", "quit"):
            break

        print()
        result = run_task(task)
        print(f"\n{result}\n")
        print("─" * 62)

    print("Goodbye.")


if __name__ == "__main__":
    main()
