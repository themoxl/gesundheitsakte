// Sidebar panel of the Gesundheitsakte integration: the whole app in a frame, logged in through a
// one-time link. The token stays in Home Assistant; the browser only ever sees a single-use path.
// Plain custom element without a build step (Home Assistant loads it as a module).
//
// The app may be configured under several browser addresses (e.g. HTTPS via Tailscale and plain HTTP
// at home). Its session cookie is SameSite=Strict, so a login only sticks in a frame on the same site
// as this page: the frame uses the address with the same host name and scheme as the page Home
// Assistant is open under, otherwise the main address (see pickAppUrl).

const TEXT = {
  de: {
    title: "Gesundheitsakte",
    failed: "Automatische Anmeldung nicht möglich – bitte normal anmelden.",
    retry: "Erneut anmelden",
    mismatch:
      "Für {host} ist keine Adresse der Akte eingetragen. Home Assistant über die HTTPS-Adresse öffnen " +
      "oder bei der Integration unter „Konfigurieren“ eine weitere Browser-Adresse mit diesem Namen ergänzen.",
  },
  en: {
    title: "Gesundheitsakte",
    failed: "Automatic login failed – please log in normally.",
    retry: "Log in again",
    mismatch:
      "No Gesundheitsakte address is configured for {host}. Open Home Assistant via its HTTPS address " +
      "or add a further browser address with this name under the integration's “Configure”.",
  },
};

const STYLE = `
  /* A fixed viewport height: the panel's parents don't give it a definite height, and without one the
     frame falls back to the browser default of 150 px. */
  :host {
    display: flex;
    flex-direction: column;
    height: 100vh;
    height: 100dvh;
    overflow: hidden;
    background: var(--primary-background-color);
  }
  .toolbar {
    display: flex;
    align-items: center;
    gap: 4px;
    box-sizing: border-box;
    height: calc(var(--header-height, 56px) + var(--safe-area-inset-top, 0px));
    padding: var(--safe-area-inset-top, 0px) 12px 0;
    background: var(--app-header-background-color);
    color: var(--app-header-text-color, white);
    border-bottom: var(--app-header-border-bottom, none);
    font-size: 20px;
    flex: none;
  }
  .title {
    flex: 1;
    margin-inline-start: 12px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .notice {
    padding: 8px 16px;
    background: var(--warning-color, #ffa600);
    color: var(--text-primary-color, white);
    font-size: 14px;
    display: flex;
    gap: 12px;
    align-items: center;
    flex-wrap: wrap;
  }
  .notice[hidden], .hint[hidden] { display: none; }
  .hint {
    padding: 8px 16px;
    background: var(--secondary-background-color, #e5e5e5);
    color: var(--primary-text-color, #212121);
    font-size: 14px;
  }
  .notice button {
    font: inherit;
    color: inherit;
    background: transparent;
    border: 1px solid currentColor;
    border-radius: 4px;
    padding: 2px 10px;
    cursor: pointer;
  }
  iframe {
    flex: 1 1 auto;
    min-height: 0;
    width: 100%;
    border: 0;
    display: block;
    background: var(--primary-background-color);
  }
`;

// The configured address with the same host name and scheme as this page, otherwise the main one.
function pickAppUrl(urls, here) {
  for (const url of urls) {
    try {
      const parsed = new URL(url);
      if (parsed.hostname === here.hostname && parsed.protocol === here.protocol) return url;
    } catch (_err) {
      // not a usable address
    }
  }
  return urls[0] || "";
}

class GesundheitsaktePanel extends HTMLElement {
  constructor() {
    super();
    this._started = false;
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${STYLE}</style>
      <div class="toolbar"><span class="menu"></span><div class="title"></div></div>
      <div class="notice" hidden><span class="message"></span><button type="button"></button></div>
      <div class="hint" hidden></div>
      <iframe allow="fullscreen; clipboard-write" referrerpolicy="no-referrer"></iframe>`;
    this._frame = root.querySelector("iframe");
    this._notice = root.querySelector(".notice");
    this._hint = root.querySelector(".hint");
    this._notice.querySelector("button").addEventListener("click", () => this._open());
    // Home Assistant's own menu button (opens the sidebar on phones); simply absent if unavailable.
    this._menu = document.createElement("ha-menu-button");
    root.querySelector(".menu").append(this._menu);
  }

  set hass(hass) {
    this._hass = hass;
    this._menu.hass = hass;
    this._texts();
    this._start();
  }

  set narrow(narrow) {
    this._menu.narrow = narrow;
  }

  set panel(panel) {
    this._panel = panel;
    this._start();
  }

  _t() {
    const language = (this._hass && this._hass.language) || "en";
    return TEXT[language.startsWith("de") ? "de" : "en"];
  }

  _texts() {
    const t = this._t();
    this.shadowRoot.querySelector(".title").textContent = (this._panel && this._panel.title) || t.title;
    this._notice.querySelector(".message").textContent = t.failed;
    this._notice.querySelector("button").textContent = t.retry;
  }

  _start() {
    if (this._started || !this._hass || !this._panel) return;
    this._started = true;
    this._texts();
    this._open();
  }

  async _open() {
    const config = (this._panel && this._panel.config) || {};
    const urls = (Array.isArray(config.urls) && config.urls.length ? config.urls : [config.url]).filter(Boolean);
    const here = window.location;
    const baseUrl = pickAppUrl(urls, here);
    this._notice.hidden = true;
    // A page opened via plain HTTP cannot keep a login of an HTTPS frame (different site for cookies).
    let mismatch = false;
    try {
      mismatch = here.protocol === "http:" && new URL(baseUrl).protocol === "https:";
    } catch (_err) {
      mismatch = false;
    }
    this._hint.textContent = this._t().mismatch.replace("{host}", here.hostname);
    this._hint.hidden = !mismatch;
    try {
      const result = await this._hass.callWS({
        type: "gesundheitsakte/login_url",
        entry_id: config.entry_id,
        url: baseUrl,
      });
      this._frame.src = result.url;
    } catch (_err) {
      // Fall back to the normal login page of the app.
      this._notice.hidden = false;
      if (baseUrl) this._frame.src = `${baseUrl}/`;
    }
  }
}

if (!customElements.get("gesundheitsakte-panel")) {
  customElements.define("gesundheitsakte-panel", GesundheitsaktePanel);
}
