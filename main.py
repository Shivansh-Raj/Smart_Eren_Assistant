"""
Entry point. Run: python main.py

Type commands like:
  copy the text from this area and paste it into notepad
  open chrome
  click next and copy the text into notepad

Voice input is optional and fully offline (Vosk) — disabled by default.
Enable it in config.py once you've downloaded a Vosk model (see README.md).
"""

import config
from core.orchestrator import Agent


def listen_voice() -> str:
    """
    Offline speech-to-text using Vosk. Only imported if VOICE_ENABLED,
    so the rest of the app has zero dependency on audio libs by default.
    """
    import json
    import queue
    import sounddevice as sd
    from vosk import Model, KaldiRecognizer

    model = Model(config.VOSK_MODEL_PATH)
    q: "queue.Queue" = queue.Queue()

    def callback(indata, frames, time_, status):
        q.put(bytes(indata))

    rec = KaldiRecognizer(model, 16000)
    print("Listening... (speak your command)")
    with sd.RawInputStream(samplerate=16000, blocksize=8000, dtype="int16",
                            channels=1, callback=callback):
        while True:
            data = q.get()
            if rec.AcceptWaveform(data):
                result = json.loads(rec.Result())
                text = result.get("text", "").strip()
                if text:
                    return text


def main():
    agent = Agent()
    print("Local Desktop Agent (v1) — type 'exit' to quit.")
    print("Example: copy the text from this area and paste it into notepad\n")

    while True:
        try:
            if config.VOICE_ENABLED:
                command = listen_voice()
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