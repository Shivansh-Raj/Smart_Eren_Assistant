"""
V3 Local Desktop Agent — entry point (GUI).

Run:  python v3/main.py
"""

import queue
import sys
import threading
import tkinter as tk
from tkinter import scrolledtext
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import v3.config as config
from v3.agent import run_task

_VIRTUAL_KEYWORDS = [
    "steam", "sound mapper", "primary sound capture",
    "virtual", "wave out mix", "stereo mix", "what u hear",
]


# ── Mic auto-detection ────────────────────────────────────────────────────────

def _detect_mic() -> int | None:
    import struct, math, time, pyaudio

    p   = pyaudio.PyAudio()
    mme = next(
        (i for i in range(p.get_host_api_count())
         if p.get_host_api_info_by_index(i)["name"] == "MME"), 0,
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

    print(f"Speak briefly to identify your microphone ({len(candidates)} candidates)…", flush=True)
    time.sleep(0.5)

    best_idx, best_rms, best_name = None, 0.0, ""
    for i in candidates:
        d = p.get_device_info_by_index(i)
        try:
            ch   = min(int(d["maxInputChannels"]), 2)
            rate = int(d["defaultSampleRate"])
            n    = rate // 2
            s    = p.open(format=pyaudio.paInt16, channels=ch, rate=rate,
                          input=True, frames_per_buffer=n, input_device_index=i)
            data = s.read(n, exception_on_overflow=False)
            s.stop_stream(); s.close()
            import struct as _s, math as _m
            vals = _s.unpack(str(len(data) // 2) + "h", data)
            rms  = _m.sqrt(sum(x * x for x in vals) / len(vals)) if vals else 0.0
            if rms > best_rms:
                best_rms, best_idx, best_name = rms, i, d["name"]
        except Exception:
            continue

    p.terminate()
    if best_idx is not None:
        print(f"Microphone: [{best_idx}] {best_name}")
    return best_idx


# ── Voice transcription ───────────────────────────────────────────────────────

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
        noise = [
            np.frombuffer(stream.read(CHUNK, exception_on_overflow=False), dtype=np.int16).astype(np.float32)
            for _ in range(int(0.4 * RATE / CHUNK))
        ]
        threshold = max(float(np.sqrt(np.mean(np.concatenate(noise) ** 2))) * 4, 300)

        frames, silent, started = [], 0, False
        silence_limit = int(1.5 * RATE / CHUNK)

        for _ in range(int(15 * RATE / CHUNK)):
            data    = stream.read(CHUNK, exception_on_overflow=False)
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
            rms     = float(np.sqrt(np.mean(samples ** 2)))
            if rms > threshold:
                started = True; silent = 0; frames.append(data)
            elif started:
                frames.append(data); silent += 1
                if silent >= silence_limit:
                    break

        if not frames:
            return ""
        audio = np.frombuffer(b"".join(frames), dtype=np.int16).astype(np.float32) / 32768.0
        segs, _ = model.transcribe(audio, language="en", beam_size=5,
                                   condition_on_previous_text=False, vad_filter=True)
        return " ".join(s.text.strip() for s in segs).strip().strip(".")
    finally:
        stream.stop_stream(); stream.close(); p.terminate()


# ── GUI ───────────────────────────────────────────────────────────────────────

class AgentGUI:
    def __init__(self, root: tk.Tk, whisper_model, voice_device):
        self.root         = root
        self.whisper      = whisper_model
        self.voice_device = voice_device
        self._busy        = False

        # Single persistent worker thread for all agent tasks.
        # Playwright's sync API binds objects to their creating thread —
        # reusing one thread avoids "cannot switch to a different thread" errors.
        self._task_queue: queue.Queue = queue.Queue()
        threading.Thread(target=self._agent_loop, daemon=True, name="agent-worker").start()

        root.title("Desktop Agent V3")
        root.geometry("720x560")
        root.minsize(500, 400)
        root.configure(bg="#1e1e1e")

        self.chat = scrolledtext.ScrolledText(
            root, state="disabled", wrap=tk.WORD,
            bg="#1e1e1e", fg="#d4d4d4", insertbackground="white",
            font=("Consolas", 10), relief=tk.FLAT, bd=0, padx=10, pady=10,
        )
        self.chat.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 0))

        self.chat.tag_config("you",    foreground="#4fc1ff", font=("Consolas", 10, "bold"))
        self.chat.tag_config("agent",  foreground="#89d185")
        self.chat.tag_config("step",   foreground="#888888")
        self.chat.tag_config("error",  foreground="#f48771")
        self.chat.tag_config("system", foreground="#c586c0")
        self.chat.tag_config("layer",  foreground="#dcdcaa")

        bar = tk.Frame(root, bg="#252526")
        bar.pack(fill=tk.X, padx=10, pady=10)

        self.entry = tk.Entry(
            bar, font=("Segoe UI", 11),
            bg="#3c3c3c", fg="#d4d4d4", insertbackground="white",
            relief=tk.FLAT, bd=6,
        )
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4)
        self.entry.bind("<Return>", self._on_send)
        self.entry.focus()

        self.send_btn = tk.Button(
            bar, text="Send", command=self._on_send,
            bg="#0e639c", fg="white", relief=tk.FLAT,
            font=("Segoe UI", 10), padx=12, pady=4, cursor="hand2",
        )
        self.send_btn.pack(side=tk.LEFT, padx=(6, 0))

        if whisper_model:
            self.voice_btn = tk.Button(
                bar, text="Voice", command=self._on_voice,
                bg="#3c3c3c", fg="#d4d4d4", relief=tk.FLAT,
                font=("Segoe UI", 10), padx=12, pady=4, cursor="hand2",
            )
            self.voice_btn.pack(side=tk.LEFT, padx=(6, 0))
        else:
            self.voice_btn = None

        self.status_var = tk.StringVar(value="Ready")
        tk.Label(
            root, textvariable=self.status_var,
            bg="#007acc", fg="white", font=("Segoe UI", 9), anchor="w", padx=10,
        ).pack(fill=tk.X, side=tk.BOTTOM)

        self._log("Desktop Agent V3 ready.\n", "system")
        self._log("L1 regex + L2 fuzzy + L3 semantic + L4 LLM classifier + Planner\n", "layer")
        if whisper_model:
            self._log("Click Voice to speak.\n", "system")
        self._log("─" * 60 + "\n", "step")

    # ── helpers ───────────────────────────────────────────────────────────────

    def _log(self, text: str, tag: str = ""):
        self.chat.config(state="normal")
        if tag:
            self.chat.insert(tk.END, text, tag)
        else:
            self.chat.insert(tk.END, text)
        self.chat.config(state="disabled")
        self.chat.see(tk.END)

    def _set_busy(self, busy: bool, status: str = ""):
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.send_btn.config(state=state)
        self.entry.config(state=state)
        if self.voice_btn:
            self.voice_btn.config(state=state)
        self.status_var.set(status if busy else "Ready")

    # ── send ──────────────────────────────────────────────────────────────────

    def _on_send(self, _event=None):
        if self._busy:
            return
        task = self.entry.get().strip()
        if not task:
            return
        self.entry.delete(0, tk.END)
        self._submit(task)

    # ── voice ─────────────────────────────────────────────────────────────────

    def _on_voice(self):
        if self._busy:
            return
        self._set_busy(True, "Listening…")
        if self.voice_btn:
            self.voice_btn.config(text="Listening…")
        threading.Thread(target=self._voice_thread, daemon=True).start()

    def _voice_thread(self):
        try:
            task = _listen(self.whisper, self.voice_device)
        except Exception as e:
            self.root.after(0, lambda: self._log(f"Voice error: {e}\n", "error"))
            self.root.after(0, lambda: self._finish_voice(""))
            return
        self.root.after(0, lambda: self._finish_voice(task))

    def _finish_voice(self, task: str):
        if self.voice_btn:
            self.voice_btn.config(text="Voice")
        if task:
            self._log(f"You (voice): {task}\n", "you")
            self._submit(task, from_voice=True)
        else:
            self._set_busy(False)
            self._log("(no speech detected)\n", "step")

    # ── callbacks (must run on main thread) ───────────────────────────────────

    def _gui_confirm(self, question: str) -> str:
        import tkinter.messagebox as mb
        result = ["no"]
        done   = threading.Event()
        def ask():
            result[0] = "yes" if mb.askyesno("Agent confirmation", question, parent=self.root) else "no"
            done.set()
        self.root.after(0, ask)
        done.wait()
        return result[0]

    def _gui_ask(self, question: str) -> str:
        import tkinter.simpledialog as sd
        result = [""]
        done   = threading.Event()
        def ask():
            result[0] = sd.askstring("Agent question", question, parent=self.root) or ""
            done.set()
        self.root.after(0, ask)
        done.wait()
        return result[0]

    def _gui_select_region(self) -> dict:
        result = [None]
        done   = threading.Event()

        def do_select():
            overlay = tk.Toplevel(self.root)
            overlay.attributes("-fullscreen", True)
            overlay.attributes("-alpha", 0.25)
            overlay.attributes("-topmost", True)
            overlay.configure(bg="gray")
            overlay.config(cursor="crosshair")

            canvas = tk.Canvas(overlay, bg="gray", highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            start = {}
            rect  = [None]

            def on_press(e):
                start["x"], start["y"] = e.x, e.y
                rect[0] = canvas.create_rectangle(e.x, e.y, e.x, e.y, outline="red", width=2)

            def on_drag(e):
                if rect[0]:
                    canvas.coords(rect[0], start["x"], start["y"], e.x, e.y)

            def on_release(e):
                x1, y1 = start.get("x", 0), start.get("y", 0)
                x2, y2 = e.x, e.y
                overlay.destroy()
                bbox = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
                if bbox[2] - bbox[0] < 3 or bbox[3] - bbox[1] < 3:
                    result[0] = {"success": False, "error": "Region too small"}
                    done.set()
                    return
                try:
                    from actions.screen_capture import capture_region
                    from actions import ocr_engine, clipboard_utils
                    img  = capture_region(bbox)
                    text = ocr_engine.extract_text(img).strip()
                    if text:
                        clipboard_utils.copy_to_clipboard(text)
                        result[0] = {"success": True, "text": text, "chars": len(text)}
                    else:
                        result[0] = {"success": False, "error": "No text found"}
                except Exception as ex:
                    result[0] = {"success": False, "error": str(ex)}
                done.set()

            def on_escape(e):
                overlay.destroy()
                result[0] = {"success": False, "error": "Cancelled"}
                done.set()

            canvas.bind("<ButtonPress-1>",   on_press)
            canvas.bind("<B1-Motion>",       on_drag)
            canvas.bind("<ButtonRelease-1>", on_release)
            overlay.bind("<Escape>",         on_escape)

        self.root.after(0, do_select)
        done.wait()
        return result[0] or {"success": False, "error": "Unknown error"}

    # ── run task ──────────────────────────────────────────────────────────────

    def _agent_loop(self):
        """Persistent worker — all tasks (and Playwright) run in this one thread."""
        while True:
            task = self._task_queue.get()
            self._agent_thread(task)

    def _submit(self, task: str, from_voice: bool = False):
        if not from_voice:
            self._log(f"\nYou: {task}\n", "you")
        self._set_busy(True, "Routing…")
        self._task_queue.put(task)

    @staticmethod
    def _fmt_args(args: dict) -> str:
        """One-liner summary of step args for display."""
        if not args:
            return ""
        parts = []
        for k, v in args.items():
            if isinstance(v, str) and len(v) > 40:
                v = v[:37] + "…"
            parts.append(f"{k}={v!r}")
        return "  " + ",  ".join(parts)

    def _agent_thread(self, task: str):
        total_steps = [0]

        def on_layer(layer: str, intent: str):
            msg = f"  Routed → {layer}  [{intent}]\n"
            self.root.after(0, lambda m=msg: self._log(m, "layer"))
            status = f"{layer}: {intent}"
            if "Planner" in layer:
                status = "Planning…"
            self.root.after(0, lambda s=status: self._set_busy(True, s))

        def on_plan(steps: list):
            total_steps[0] = len(steps)
            lines = ["  ─── Plan ────────────────────────────────\n"]
            for i, s in enumerate(steps, 1):
                arg_str = self._fmt_args(s.get("args", {}))
                lines.append(f"  {i:>2}. {s['tool']}{arg_str}\n")
            lines.append("  ─── Executing ───────────────────────────\n")
            text = "".join(lines)
            self.root.after(0, lambda t=text: self._log(t, "layer"))
            self.root.after(0, lambda: self._set_busy(True, f"Executing plan ({len(steps)} steps)…"))

        def on_step(step_num, tool, args, result):
            n = total_steps[0]
            ok = result.get("success", "error" not in result)
            icon = "✓" if ok else "✗"
            label = f"{step_num}/{n}" if n else str(step_num)
            arg_str = self._fmt_args(args)
            line = f"  {icon} [{label}] {tool}{arg_str}\n"
            if not ok:
                err = result.get("error", "")
                if err:
                    # Truncate long errors to keep the log readable
                    short = err[:120].replace("\n", " ")
                    line += f"       ↳ {short}\n"
            tag = "step" if ok else "error"
            self.root.after(0, lambda l=line, t=tag: self._log(l, t))
            self.root.after(0, lambda: self._set_busy(
                True, f"Step {label}: {tool}…"
            ))

        def on_validate(achieved: bool):
            if achieved:
                line = "  ✓ [verified] Goal confirmed on screen\n"
                tag = "step"
            else:
                line = "  ✗ [verified] Goal NOT confirmed — replanning\n"
                tag = "error"
            self.root.after(0, lambda l=line, t=tag: self._log(l, t))
            self.root.after(0, lambda: self._set_busy(True, "Verifying…"))

        try:
            result = run_task(
                task,
                on_step=on_step,
                on_plan=on_plan,
                on_layer=on_layer,
                on_validate=on_validate,
                confirm_fn=self._gui_confirm,
                ask_fn=self._gui_ask,
                region_fn=self._gui_select_region,
            )
        except Exception as e:
            result = f"FAILED: {e}"

        self.root.after(0, lambda: self._show_result(result))

    def _show_result(self, result: str):
        tag = "error" if result.startswith("FAILED") else "agent"
        self._log(f"\nAgent: {result}\n", tag)
        self._log("─" * 60 + "\n", "step")
        self._set_busy(False)
        self.entry.focus()


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    print("=" * 62)
    print("  Local Desktop Agent V3")
    print("=" * 62)
    print(f"  L4 classifier : {config.LLM_ROUTER_MODEL}")
    print(f"  Planner model : {config.OLLAMA_MODEL}")
    print(f"  Fuzzy  (L2)   : {'enabled' if config.FUZZY_ENABLED else 'disabled'}")
    print(f"  Semantic (L3) : {'enabled' if config.SEMANTIC_ENABLED else 'disabled'}")
    print()

    voice_device  = config.VOICE_DEVICE
    whisper_model = None
    if config.VOICE_ENABLED:
        if voice_device is None:
            voice_device = _detect_mic()
        whisper_model = _load_whisper()

    root = tk.Tk()
    AgentGUI(root, whisper_model, voice_device)
    root.mainloop()


if __name__ == "__main__":
    main()
