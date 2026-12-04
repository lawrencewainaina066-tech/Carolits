"""Browser geolocation button for Carolits (Custom Components v2).

The browser owns the GPS permission prompt, so a small client-side component is
required. It only captures a location when the user explicitly taps the button;
there is no silent or background tracking.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import streamlit as st

_HTML = """
<div class="loc-card">
  <button id="loc-btn" type="button">Share my location now</button>
  <p id="loc-status">Location is shared only when you tap this button.</p>
</div>
"""

_CSS = """
.loc-card {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  padding: 0.25rem 0;
}
.loc-card button {
  border: 1px solid var(--st-border-color, #24324a);
  border-radius: var(--st-border-radius, 0.5rem);
  background: var(--st-secondary-background-color, #131d31);
  color: var(--st-text-color, #e2e8f0);
  padding: 0.6rem 0.9rem;
  cursor: pointer;
  font: inherit;
}
.loc-card button:focus-visible {
  outline: 2px solid var(--st-primary-color, #0b7a57);
  outline-offset: 2px;
}
.loc-card p {
  margin: 0;
  color: var(--st-text-color, #e2e8f0);
  font-size: 0.9rem;
}
"""

_JS = """\
export default function (component) {
  const { parentElement, setTriggerValue } = component
  const button = parentElement.querySelector("#loc-btn")
  const status = parentElement.querySelector("#loc-status")
  if (!button || !status) return

  if (!navigator.geolocation) {
    button.disabled = true
    status.innerText = "This browser cannot share a location."
    return
  }

  button.onclick = () => {
    status.innerText = "Asking your browser for permission…"
    button.disabled = true
    navigator.geolocation.getCurrentPosition(
      (position) => {
        const { latitude, longitude, accuracy } = position.coords
        setTriggerValue("location", {
          lat: latitude,
          lon: longitude,
          accuracy: accuracy,
        })
        status.innerText = "Location shared at " + new Date().toLocaleTimeString() + "."
        button.disabled = false
      },
      (error) => {
        status.innerText = error.code === 1
          ? "Location permission was denied. You can allow it in browser settings."
          : "Could not get a location. Try again outdoors or near a window."
        button.disabled = false
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 }
    )
  }
}
"""

_LOCATION_COMPONENT = st.components.v2.component(
    "carolits_location_input",
    html=_HTML,
    css=_CSS,
    js=_JS,
)


def location_input(
    *,
    key: str = "location_input",
    on_location_change: Callable[[], None] | None = None,
) -> Any:
    """Mount a one-tap location button and return its ``location`` trigger."""
    if on_location_change is None:
        on_location_change = lambda: None
    return _LOCATION_COMPONENT(
        key=key,
        on_location_change=on_location_change,
    )
