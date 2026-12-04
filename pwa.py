"""Installable-app plumbing for Carolits.

The Streamlit page is the app, but browsers need a manifest link and a service
worker before they offer "Install". ``st.html`` is not iframed and can run a
small, trusted script, so this module adds the missing head tags on every run.
The script is idempotent.
"""

from __future__ import annotations

import streamlit as st

MANIFEST_PATH = "/app/static/manifest.webmanifest"
SERVICE_WORKER_PATH = "/app/static/sw.js"
SERVICE_WORKER_SCOPE = "/app/static/"

PWA_SCRIPT = """
<script>
(() => {
  const mark = "data-carolits-pwa";
  if (document.head.querySelector(`link[${mark}]`)) {
    return;
  }

  const add = (tag, attrs) => {
    const element = document.createElement(tag);
    element.setAttribute(mark, "1");
    Object.entries(attrs).forEach(([key, value]) => element.setAttribute(key, value));
    document.head.appendChild(element);
    return element;
  };

  add("link", { rel: "manifest", href: "/app/static/manifest.webmanifest" });
  add("link", { rel: "apple-touch-icon", href: "/app/static/icons/apple-touch-icon.png" });
  add("link", { rel: "icon", type: "image/png", href: "/app/static/icons/favicon-64.png" });
  add("meta", { name: "theme-color", content: "#0b1220" });
  add("meta", { name: "mobile-web-app-capable", content: "yes" });
  add("meta", { name: "apple-mobile-web-app-capable", content: "yes" });
  add("meta", { name: "apple-mobile-web-app-status-bar-style", content: "black-translucent" });
  add("meta", { name: "apple-mobile-web-app-title", content: "Carolits" });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker
      .register("/app/static/sw.js", { scope: "/app/static/" })
      .catch(() => {});
  }
})();
</script>
"""


def inject() -> None:
    """Attach the manifest and service worker to the surrounding page."""
    st.html(PWA_SCRIPT, unsafe_allow_javascript=True)
