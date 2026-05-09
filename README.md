# Day 28 — MorseDecoder

## What it does
Tap the spacebar to enter Morse code in real time.
Python measures how long each key is held: a short tap is a **dot**, a long hold is a **dash**.
Silence between taps controls framing — a short gap ends a letter, a longer gap ends a word.
Once you press ENTER, the decoded sentence is sent to a local Ollama LLM which replies in one sentence.
The reply is then encoded back into Morse and displayed.
Every tap plays a sound: high beep for a dot, lower/longer beep for a dash.

## Hardware concept
**Serial bit encoding, pulse-width timing, framing.**
Morse is manual UART. A dot is a short voltage pulse; a dash is a long one.
The gaps between pulses are framing — exactly how a UART receiver distinguishes bits from a continuous voltage stream.
The `DOT_DASH_THRESHOLD_MS` constant is equivalent to a baud rate: it sets the timing boundary between a 0-bit and a 1-bit.

## Run it
```bash
# 1. Activate your venv
.\.venv\Scripts\Activate.ps1        # Windows PowerShell

# 2. Install deps
pip install pynput rich requests

# 3. Make sure Ollama is running with a model pulled
ollama pull llama3
ollama serve                         # in a separate terminal if not running

# 4. Launch
python morse_decoder.py
```

## Controls
| Key      | Action                              |
|----------|-------------------------------------|
| SPACE    | Hold to tap (dot < 200ms, dash ≥ 200ms) |
| ENTER    | Flush current word → send to LLM   |
| ESC      | Quit                                |

## Timing constants (tune these first if it misbehaves)
| Constant              | Default | What it controls                          |
|-----------------------|---------|-------------------------------------------|
| `DOT_DASH_THRESHOLD_MS` | 200   | Hold duration boundary: dot vs dash       |
| `LETTER_GAP_MS`        | 600    | Silence to end a letter                   |
| `WORD_GAP_MS`          | 1400   | Silence to end a word                     |

## Common fixes
- **All taps read as dots** — lower `DOT_DASH_THRESHOLD_MS` to 150 or even 120ms
- **Letters run together** — raise `LETTER_GAP_MS` to 800ms
- **No sound on Windows** — `winsound` is stdlib, should work; check audio is not muted
- **Mac: pynput needs Accessibility** — System Settings → Privacy → Accessibility → add Terminal
- **Linux: pynput fails** — try `pip install keyboard` (needs sudo) and swap the listener

## What I would do differently
- Add a visual waveform that draws the dot/dash pulses as they're tapped
- Support punctuation codes (period, comma, question mark)
- Stream the LLM response token-by-token instead of waiting for the full reply
- Add a training mode that plays random Morse and asks you to decode it
- Replace `winsound` with `pygame.mixer` for cross-platform audio tones
