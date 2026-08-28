"""
Single source of truth for all intents.

Every intent has:
  - examples       : natural-language phrasings for fuzzy + semantic matching
  - risk           : "low" | "medium" | "high"
  - fuzzy_threshold: min RapidFuzz score to auto-execute (high-risk: never)
  - sem_threshold  : min cosine similarity to auto-execute
  - executor_fn    : method name on Executor class
"""

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class IntentDef:
    name: str
    examples: list[str]
    risk: Literal["low", "medium", "high"] = "medium"
    fuzzy_threshold: float = 88.0
    sem_threshold: float = 0.75
    executor_fn: str = ""


REGISTRY: dict[str, IntentDef] = {

    # ── File / folder operations ──────────────────────────────────────────────

    "LIST_FILES": IntentDef(
        name="LIST_FILES",
        examples=[
            "list files in my project",
            "list all files in this folder",
            "show me files in my documents",
            "show files in desktop",
            "tell me all the files present in my folder",
            "tell me what files are here",
            "what files are in the downloads folder",
            "what's inside my project directory",
            "display the contents of my folder",
            "show everything in this directory",
            "what's in my folder",
            "files in my project",
        ],
        risk="low",
        fuzzy_threshold=80.0,
        sem_threshold=0.68,
        executor_fn="exec_list_files",
    ),

    "FIND_PYTHON_FILES": IntentDef(
        name="FIND_PYTHON_FILES",
        examples=[
            "find python files in my project",
            "find all python files",
            "list python files",
            "show python files in this folder",
            "find python files and list import errors",
            "find python files and show errors",
            "check python files for syntax errors",
            "list all .py files",
        ],
        risk="low",
        fuzzy_threshold=80.0,
        sem_threshold=0.70,
        executor_fn="exec_find_python_files",
    ),

    "READ_FILE": IntentDef(
        name="READ_FILE",
        examples=[
            "read the file",
            "open and read this file",
            "show me the contents of the file",
            "print the file contents",
            "display file contents",
        ],
        risk="low",
        fuzzy_threshold=82.0,
        sem_threshold=0.72,
        executor_fn="exec_read_file",
    ),

    # ── App control ───────────────────────────────────────────────────────────

    "OPEN_APP": IntentDef(
        name="OPEN_APP",
        examples=[
            "open chrome",
            "open notepad",
            "open vscode",
            "open file explorer",
            "launch firefox",
            "launch calculator",
            "start notepad",
            "start the browser",
            "run vscode",
            "open the task manager",
        ],
        risk="medium",
        fuzzy_threshold=88.0,
        sem_threshold=0.76,
        executor_fn="exec_open_app",
    ),

    "CLOSE_APP": IntentDef(
        name="CLOSE_APP",
        examples=[
            "close chrome",
            "close notepad",
            "close this window",
            "quit the application",
            "exit vscode",
            "kill chrome",
            "shut down notepad",
        ],
        risk="medium",
        fuzzy_threshold=88.0,
        sem_threshold=0.76,
        executor_fn="exec_close_app",
    ),

    # ── Input actions ─────────────────────────────────────────────────────────

    "TYPE_TEXT": IntentDef(
        name="TYPE_TEXT",
        examples=[
            "type hello world",
            "write some text",
            "enter my name",
            "type this message",
            "input the text",
        ],
        risk="medium",
        fuzzy_threshold=88.0,
        sem_threshold=0.76,
        executor_fn="exec_type_text",
    ),

    "PRESS_KEY": IntentDef(
        name="PRESS_KEY",
        examples=[
            "press ctrl s",
            "press enter",
            "press escape",
            "hit ctrl c",
            "press ctrl shift p",
            "press alt f4",
            "send ctrl v",
            "press the delete key",
        ],
        risk="medium",
        fuzzy_threshold=85.0,
        sem_threshold=0.74,
        executor_fn="exec_press_key",
    ),

    "CLICK": IntentDef(
        name="CLICK",
        examples=[
            "click submit",
            "click the ok button",
            "click cancel",
            "click on next",
            "click the close button",
            "click on the save option",
        ],
        risk="medium",
        fuzzy_threshold=85.0,
        sem_threshold=0.74,
        executor_fn="exec_click",
    ),

    "SCROLL": IntentDef(
        name="SCROLL",
        examples=[
            "scroll down",
            "scroll up",
            "scroll down 3 times",
            "scroll to the bottom",
            "scroll up slowly",
            "page down",
            "page up",
        ],
        risk="low",
        fuzzy_threshold=82.0,
        sem_threshold=0.70,
        executor_fn="exec_scroll",
    ),

    # ── Screen observation ────────────────────────────────────────────────────

    "SCREENSHOT": IntentDef(
        name="SCREENSHOT",
        examples=[
            "take a screenshot",
            "screenshot",
            "what's on the screen",
            "what do you see",
            "what is currently open",
            "show me what's on screen",
            "read the screen",
            "what's showing",
        ],
        risk="low",
        fuzzy_threshold=80.0,
        sem_threshold=0.68,
        executor_fn="exec_screenshot",
    ),

    "LIST_WINDOWS": IntentDef(
        name="LIST_WINDOWS",
        examples=[
            "list open windows",
            "what windows are open",
            "show all open apps",
            "what applications are running",
            "list running programs",
            "what is open right now",
        ],
        risk="low",
        fuzzy_threshold=82.0,
        sem_threshold=0.70,
        executor_fn="exec_list_windows",
    ),

    # ── Clipboard / region ────────────────────────────────────────────────────

    "COPY_REGION": IntentDef(
        name="COPY_REGION",
        examples=[
            "copy the text from this area",
            "copy text from this region",
            "select and copy from screen",
            "grab text from this part",
            "copy from this area",
            "ocr this region",
        ],
        risk="low",
        fuzzy_threshold=82.0,
        sem_threshold=0.70,
        executor_fn="exec_copy_region",
    ),

    "COPY_PASTE_REGION": IntentDef(
        name="COPY_PASTE_REGION",
        examples=[
            "copy from this region and paste into notepad",
            "copy text from area and paste into chrome",
            "select region and paste into word",
            "copy from screen and paste it in notepad",
            "grab text from region and paste in notepad",
        ],
        risk="medium",
        fuzzy_threshold=85.0,
        sem_threshold=0.72,
        executor_fn="exec_copy_paste_region",
    ),

    "PASTE_INTO_APP": IntentDef(
        name="PASTE_INTO_APP",
        examples=[
            "paste into notepad",
            "paste it into chrome",
            "paste the text in word",
            "paste clipboard into notepad",
            "paste here in vscode",
        ],
        risk="medium",
        fuzzy_threshold=85.0,
        sem_threshold=0.72,
        executor_fn="exec_paste_into_app",
    ),

    # ── Complex (planner) ─────────────────────────────────────────────────────

    "COMPLEX": IntentDef(
        name="COMPLEX",
        examples=[
            # desktop multi-step
            "open vscode go to recent files and open the last project",
            "find the error in terminal and fix it in the editor",
            "fill in this form and click submit",
            "take screenshot explain what is wrong and suggest a fix",
            # "open X and do Y" — the most commonly misclassified pattern
            "open brave and search for something",
            "open chrome and go to youtube",
            "open firefox and look up nvidia stock price",
            "open edge and search for weather today",
            "open brave and search for nvidia price and paste into notepad",
            "open browser and find the latest news",
            "open notepad and type hello world",
            # browser tasks
            "open chrome navigate to github and clone this repo",
            "go to spotify and play the last played song",
            "open youtube and search for lo-fi music",
            "navigate to google and search for the weather in delhi",
            "go to gmail and check if I have any new emails",
            "open reddit and show me the top posts",
            "search for nvidia stock price on google",
            # cross-app chaining
            "copy the price from amazon and paste it into my spreadsheet",
            "get the meeting link from my email and open it in the browser",
            "search for something on google and type the result in notepad",
            "go to github pull requests and summarize what is open",
            "find the nvidia price online and paste it into notepad",
            # ambiguous targets resolved to browser by default
            "open spotify website",
            "go to the netflix website and play something",
        ],
        risk="medium",
        fuzzy_threshold=999.0,   # never auto-execute via fuzzy — must go through planner
        sem_threshold=999.0,
        executor_fn="",          # handled by Planner, not Executor
    ),
}
