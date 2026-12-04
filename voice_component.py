"""Browser voice input for Carolits (Streamlit Custom Components v2).

The Web Speech API lives in the browser, so this is the one place where raw
JavaScript is justified: Streamlit has no native voice widget. The transcript is
sent back to Python as a trigger; all interpretation and alerting stays in
``alerts.py``. Nothing is recorded or uploaded by this component itself.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import streamlit as st

_HTML = """
<div class="voice-card">
  <button id="voice-btn" type="button">Start listening</button>
  <p id="voice-status">Tap to speak a distress command.</p>
</div>
"""

_CSS = """
.voice-card {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  padding: 0.25rem 0;
}
.voice-card button {
  border: 1px solid var(--st-border-color, #24324a);
  border-radius: var(--st-border-radius, 0.5rem);
  background: var(--st-secondary-background-color, #131d31);
  color: var(--st-text-color, #e2e8f0);
  padding: 0.6rem 0.9rem;
  cursor: pointer;
  font: inherit;
}
.voice-card button:focus-visible {
  outline: 2px solid var(--st-primary-color, #0b7a57);
  outline-offset: 2px;
}
.voice-card p {
  margin: 0;
  color: var(--st-text-color, #e2e8f0);
  font-size: 0.9rem;
}
"""

_JS = """\
export default function (component) {
  const { parentElement, setTriggerValue } = component
  const button = parentElement.querySelector("#voice-btn")
  const status = parentElement.querySelector("#voice-status")
  if (!button || !status) return

  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition
  if (!SpeechRecognition) {
    button.disabled = true
    status.innerText = "Voice input is not supported in this browser. Type the distress code instead."
    return
  }

  const recognition = new SpeechRecognition()
  recognition.lang = navigator.language || "en-US"
  recognition.interimResults = true
  recognition.continuous = false
  recognition.maxAlternatives = 1

  let listening = false
  let finalText = ""

  const setListening = (next) => {
    listening = next
    button.innerText = next ? "Stop listening" : "Start listening"
    status.innerText = next ? "Listening… say your command now." : "Tap to speak a distress command."
  }

  button.onclick = () => {
    if (listening) {
      recognition.stop()
      setListening(false)
      return
    }
    finalText = ""
    setListening(true)
    try {
      recognition.start()
    } catch (error) {
      setListening(false)
      status.innerText = "Could not start the microphone. Check browser permissions."
    }
  }

  recognition.onresult = (event) => {
    let interim = ""
    for (let i = event.resultIndex; i < event.results.length; i++) {
      const text = event.results[i][0].transcript
      if (event.results[i].isFinal) finalText += text
      else interim += text
    }
    if (interim) status.innerText = "Heard: " + interim
    if (finalText.trim()) setTriggerValue("transcript", finalText.trim())
  }

  recognition.onerror = (event) => {
    setListening(false)
    status.innerText = event.error === "not-allowed"
      ? "Microphone permission was denied. Type the distress code instead."
      : "Voice input failed (" + event.error + "). Try again or type the code."
  }

  recognition.onend = () => {
    setListening(false)
    if (finalText.trim()) status.innerText = "Heard: " + finalText.trim()
  }

  return () => {
    recognition.onresult = null
    recognition.onerror = null
    recognition.onend = null
    recognition.abort()
  }
}
"""

_VOICE_COMPONENT = st.components.v2.component(
    "carolits_voice_input",
    html=_HTML,
    css=_CSS,
    js=_JS,
)


def voice_input(
    *,
    key: str = "voice_input",
    on_transcript_change: Callable[[], None] | None = None,
) -> Any:
    """Mount a browser voice button and return its ``transcript`` trigger."""
    if on_transcript_change is None:
        on_transcript_change = lambda: None
    return _VOICE_COMPONENT(
        key=key,
        on_transcript_change=on_transcript_change,
    )
