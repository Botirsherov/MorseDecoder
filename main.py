"""
BUILDCORED ORCAS — Day 28: MorseDecoder
=======================================
Tap the spacebar in Morse code.
Python measures inter-tap timing to distinguish dots/dashes and letter/word gaps.
Decoded text is sent to an LLM (Ollama), response encoded back as Morse.

Hardware concept: Serial bit encoding, pulse-width timing, framing.
Morse = manual UART. Dot = short pulse, Dash = long pulse. Gaps = framing.

Run:
  python morse_decoder.py

Requirements:
  pip install pynput rich requests
  ollama pull llama3  (or any model — see OLLAMA_MODEL below)

Controls:
  SPACE down/up  → tap Morse (dot or dash based on hold duration)
  ENTER          → flush current letter + send to LLM
  ESC            → quit
"""

import time
import threading
import sys
from collections import deque
from pynput import keyboard
from rich.console import Console
from rich.panel import Panel
from rich.layout import Layout
from rich.live import Live
from rich.table import Table
from rich.text import Text
from rich.columns import Columns
from rich import box
import requests
import json
import winsound  

DOT_DASH_THRESHOLD_MS  = 200   
LETTER_GAP_MS          = 600   
WORD_GAP_MS            = 1400  
OLLAMA_MODEL           = "qwen2.5:3b"
OLLAMA_URL             = "http://localhost:11434/api/generate"

MORSE_TO_CHAR = {
    ".-": "A",   "-...": "B", "-.-.": "C", "-..": "D",   ".": "E",
    "..-.": "F", "--.": "G",  "....": "H", "..": "I",    ".---": "J",
    "-.-": "K",  ".-..": "L", "--": "M",   "-.": "N",    "---": "O",
    ".--.": "P", "--.-": "Q", ".-.": "R",  "...": "S",   "-": "T",
    "..-": "U",  "...-": "V", ".--": "W",  "-..-": "X",  "-.--": "Y",
    "--..": "Z",
    "-----": "0", ".----": "1", "..---": "2", "...--": "3", "....-": "4",
    ".....": "5", "-....": "6", "--...": "7", "---..": "8", "----.": "9",
    ".-.-.-": ".", "--..--": ",", "..--..": "?", "-..-.": "/",
}

CHAR_TO_MORSE = {v: k for k, v in MORSE_TO_CHAR.items()}

def beep_dot():
    try:    winsound.Beep(1200, 80)
    except: pass

def beep_dash():
    try:    winsound.Beep(900, 220)
    except: pass

def beep_letter():
    try:    winsound.Beep(600, 60)
    except: pass

def beep_llm():
    try:
        for f in [800, 1000, 1200]:
            winsound.Beep(f, 80)
    except: pass

class MorseState:
    def __init__(self):
        self.current_symbol   = ""    # "." or "-" building up
        self.current_letter   = []    # list of "." / "-" for current letter
        self.decoded_word     = []    # letters in current word
        self.history          = []    # (word, morse_repr) pairs — display history
        self.message          = ""    # full decoded message
        self.llm_response     = ""
        self.llm_morse        = ""
        self.status           = "waiting"   # waiting / tapping / gap / sending
        self.press_time       = None
        self.last_release_time = None
        self.lock             = threading.Lock()
        self.flush_timer      = None
        self.log              = deque(maxlen=8)   # recent event log

    def add_log(self, msg: str):
        self.log.append(msg)

state = MorseState()
console = Console()

# ─────────────────────────────────────────────
# Gap flush logic (runs in background thread)
# ─────────────────────────────────────────────
def schedule_flush():
    """Cancel any existing timer and schedule a new letter-gap check."""
    with state.lock:
        if state.flush_timer:
            state.flush_timer.cancel()
        state.flush_timer = threading.Timer(LETTER_GAP_MS / 1000, on_letter_gap)
        state.flush_timer.daemon = True
        state.flush_timer.start()

def on_letter_gap():
    """Called after LETTER_GAP_MS silence — flush current letter."""
    with state.lock:
        if state.current_letter:
            flush_letter()
        # Schedule word gap check
        state.flush_timer = threading.Timer(
            (WORD_GAP_MS - LETTER_GAP_MS) / 1000, on_word_gap
        )
        state.flush_timer.daemon = True
        state.flush_timer.start()

def on_word_gap():
    """Called after WORD_GAP_MS total silence — flush current word."""
    with state.lock:
        if state.decoded_word:
            flush_word()

def flush_letter():
    """Convert current_letter list to a char and append to decoded_word."""
    code = "".join(state.current_letter)
    char = MORSE_TO_CHAR.get(code, "?")
    state.decoded_word.append(char)
    state.add_log(f"  letter: [{code}] → {char}")
    state.current_letter = []
    beep_letter()

def flush_word():
    """Append decoded_word to message, reset."""
    word = "".join(state.decoded_word)
    morse_repr = " ".join(CHAR_TO_MORSE.get(c, "?") for c in word)
    state.history.append((word, morse_repr))
    state.message += word + " "
    state.add_log(f"  word: {word}")
    state.decoded_word = []

# ─────────────────────────────────────────────
# Keyboard handlers
# ─────────────────────────────────────────────
def on_press(key):
    if key == keyboard.Key.space:
        with state.lock:
            if state.press_time is None:   # avoid repeat-key fire
                state.press_time = time.time()
                state.status = "tapping"
                # Cancel pending flush while user is typing
                if state.flush_timer:
                    state.flush_timer.cancel()
                    state.flush_timer = None

    elif key == keyboard.Key.enter:
        with state.lock:
            if state.current_letter:
                flush_letter()
            if state.decoded_word:
                flush_word()
            msg = state.message.strip()
            state.message = ""
        if msg:
            threading.Thread(target=ask_llm, args=(msg,), daemon=True).start()

    elif key == keyboard.Key.esc:
        return False   # stop listener


def on_release(key):
    if key == keyboard.Key.space:
        with state.lock:
            if state.press_time is None:
                return
            duration_ms = (time.time() - state.press_time) * 1000
            state.press_time = None
            state.last_release_time = time.time()
            state.status = "gap"

            if duration_ms < DOT_DASH_THRESHOLD_MS:
                state.current_letter.append(".")
                state.add_log(f"  tap: DOT  ({duration_ms:.0f}ms)")
                threading.Thread(target=beep_dot, daemon=True).start()
            else:
                state.current_letter.append("-")
                state.add_log(f"  tap: DASH ({duration_ms:.0f}ms)")
                threading.Thread(target=beep_dash, daemon=True).start()

        schedule_flush()

# ─────────────────────────────────────────────
# LLM integration
# ─────────────────────────────────────────────
def text_to_morse(text: str) -> str:
    words = text.upper().split()
    morse_words = []
    for word in words:
        letters = []
        for c in word:
            letters.append(CHAR_TO_MORSE.get(c, "?"))
        morse_words.append(" ".join(letters))
    return "  /  ".join(morse_words)

def ask_llm(message: str):
    state.status = "sending"
    state.add_log(f"→ LLM: \"{message}\"")
    try:
        payload = {
            "model": OLLAMA_MODEL,
            "prompt": (
                f"Reply to this message in one short sentence (max 15 words): {message}"
            ),
            "stream": False,
        }
        r = requests.post(OLLAMA_URL, json=payload, timeout=30)
        r.raise_for_status()
        data = r.json()
        reply = data.get("response", "").strip()
        # Clamp to 15 words just in case
        reply = " ".join(reply.split()[:15])
        morse = text_to_morse(reply)
        with state.lock:
            state.llm_response = reply
            state.llm_morse    = morse
            state.status       = "waiting"
            state.add_log(f"← LLM: \"{reply}\"")
        beep_llm()
    except Exception as e:
        with state.lock:
            state.llm_response = f"[LLM error: {e}]"
            state.llm_morse    = ""
            state.status       = "waiting"
            state.add_log(f"LLM error: {e}")

# ─────────────────────────────────────────────
# Rich UI rendering
# ─────────────────────────────────────────────
MORSE_ALPHABET_ROWS = [
    ("A", ".-"),   ("B", "-..."), ("C", "-.-."), ("D", "-.."),
    ("E", "."),    ("F", "..-."), ("G", "--."),  ("H", "...."),
    ("I", ".."),   ("J", ".---"), ("K", "-.-"),  ("L", ".-.."),
    ("M", "--"),   ("N", "-."),   ("O", "---"),  ("P", ".--."),
    ("Q", "--.-"), ("R", ".-."),  ("S", "..."),  ("T", "-"),
    ("U", "..-"),  ("V", "...-"), ("W", ".--"),  ("X", "-..-"),
    ("Y", "-.--"), ("Z", "--.."),
    ("0","-----"), ("1",".----"), ("2","..---"), ("3","...--"),
    ("4","....-"), ("5","....."), ("6","-...."), ("7","--..."),
    ("8","---.."), ("9","----."),
]

STATUS_COLOR = {
    "waiting": "bright_black",
    "tapping": "bright_yellow",
    "gap":     "bright_cyan",
    "sending": "bright_magenta",
}

def make_alphabet_panel() -> Panel:
    t = Table(box=None, show_header=False, padding=(0, 1))
    t.add_column(style="bold cyan",        width=3)
    t.add_column(style="bright_white",     width=7)
    t.add_column(style="bold cyan",        width=3)
    t.add_column(style="bright_white",     width=7)
    for i in range(0, len(MORSE_ALPHABET_ROWS), 2):
        a_char, a_code = MORSE_ALPHABET_ROWS[i]
        if i + 1 < len(MORSE_ALPHABET_ROWS):
            b_char, b_code = MORSE_ALPHABET_ROWS[i + 1]
        else:
            b_char, b_code = "", ""
        t.add_row(a_char, a_code, b_char, b_code)
    return Panel(
        t,
        title="[bold cyan]MORSE[/bold cyan]",
        border_style="cyan",
        width=26,
        padding=(0, 1),
    )

def make_center_panel() -> Panel:
    with state.lock:
        current_letter = "".join(state.current_letter)
        current_word   = "".join(state.decoded_word)
        message        = state.message.strip()
        status         = state.status
        llm_resp       = state.llm_response
        llm_morse      = state.llm_morse
        log_lines      = list(state.log)

    sc = STATUS_COLOR.get(status, "white")

    lines = []

    # ── Status badge ──────────────────────────────
    lines.append(
        Text(f" ◉ {status.upper()} ", style=f"bold {sc} on grey11")
    )
    lines.append(Text(""))

    # ── Active tap display ────────────────────────
    tap_disp = ""
    for sym in current_letter:
        tap_disp += ("●" if sym == "." else "━━━") + "  "
    lines.append(Text("current signal:", style="dim"))
    lines.append(Text(tap_disp or "  —", style=f"bold {sc}"))
    lines.append(Text(""))

    # ── Building word ─────────────────────────────
    lines.append(Text("building word:", style="dim"))
    lines.append(Text(f"  {current_word or '…'}", style="bold white"))
    lines.append(Text(""))

    # ── Full decoded message ──────────────────────
    lines.append(Text("decoded message:", style="dim"))
    full = message
    if current_word:
        full = (full + " " + current_word).strip()
    lines.append(Text(f"  {full or '…'}", style="bold bright_green"))
    lines.append(Text(""))

    # ── LLM response ─────────────────────────────
    if llm_resp:
        lines.append(Text("llm response:", style="dim"))
        lines.append(Text(f"  {llm_resp}", style="bold bright_magenta"))
        lines.append(Text("morse of response:", style="dim"))
        lines.append(Text(f"  {llm_morse}", style="bright_white"))
        lines.append(Text(""))

    # ── Event log ────────────────────────────────
    lines.append(Text("─" * 38, style="bright_black"))
    lines.append(Text("event log:", style="dim"))
    for line in log_lines[-5:]:
        lines.append(Text(f"  {line}", style="bright_black"))

    # ── Controls hint ────────────────────────────
    lines.append(Text(""))
    lines.append(Text(
        "  SPACE = tap   ENTER = send to LLM   ESC = quit",
        style="dim"
    ))

    from rich.console import Group
    body = Group(*lines)

    return Panel(
        body,
        title="[bold green]MORSE DECODER[/bold green]",
        border_style="green",
        padding=(0, 2),
    )

def render_ui():
    from rich.columns import Columns
    return Columns(
        [make_alphabet_panel(), make_center_panel()],
        equal=False,
        expand=True,
    )

# ─────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────
def main():
    console.clear()
    console.print(Panel(
        "[bold cyan]BUILDCORED ORCAS — Day 28[/bold cyan]\n"
        "[dim]Tap spacebar to enter Morse. ENTER sends to LLM. ESC quits.[/dim]",
        border_style="cyan",
    ))

    listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    listener.start()

    try:
        with Live(render_ui(), refresh_per_second=10, screen=False) as live:
            while listener.is_alive():
                live.update(render_ui())
                time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        listener.stop()
        console.print("\n[bold cyan]Goodbye.[/bold cyan]")

if __name__ == "__main__":
    main()