/** Optional provider; no top-level requests, writes or global style changes. */
const base = "/ha-ui-core-alexius30";
export async function loadSharedUI(load = () => import(base + "/v1.js")) {
  try {
    const api = await load();
    if (api.apiVersion === 1 && ["mount", "metric", "card", "chart", "notice"]
        .every(key => typeof api[key] === "function")) return api;
  } catch {
    // Missing, incompatible or unavailable providers are optional.
  }
  return null;
}

let provider;
export function getSharedLogs(
  loadUI = loadSharedUI,
  loadLogs = () => import(base + "/logs.js")
) {
  return (async () => {
    try {
      const ui = await loadUI();
      if (!ui || typeof ui.styles !== "string") return null;
      const logs = await loadLogs();
      return typeof logs.logView === "function" ? {ui, logs} : null;
    } catch { return null; }
  })();
}

/** Embed in an isolated shadow root; never call mount() on the Energy panel. */
export async function mountSharedLogs(root, getHass, load = () => (provider ??= getSharedLogs())) {
  if (!root || getHass()?.user?.is_admin !== true) return false;
  const status = document.createElement("p");
  status.className = "hint";
  status.textContent = "Zentrales Logcenter wird geladen …";
  root.replaceChildren(status);
  const unavailable = () => {
    if (!root.isConnected) return;
    status.textContent = "Zentrales Logcenter nicht verfügbar. Das lokale Systemprotokoll bleibt aktiv.";
    root.replaceChildren(status);
  };
  try {
    const shared = await load();
    const hass = getHass();
    if (!root.isConnected) return false;
    if (!shared || hass?.user?.is_admin !== true || !hass.callWS || hass.connected === false) {
      unavailable();
      return false;
    }
    const host = document.createElement("div");
    const shadow = host.attachShadow({mode:"open"});
    const style = document.createElement("style");
    style.textContent = shared.ui.styles + `
      :host{height:auto;min-height:0;overflow:visible;background:transparent;
        color-scheme:inherit;--ok:var(--success-color,#167962);
        --warn:var(--warning-color,#a86108);--bad:var(--error-color,#ba3547)}
    `;
    const heading = shared.ui.element?.("h2", "Zentrales Logcenter") ?? document.createElement("h2");
    heading.textContent = "Zentrales Logcenter";
    const view = shared.logs.logView(hass, "ha_energy_manager", unavailable);
    shadow.append(style, heading, view);
    root.replaceChildren(host);
    return true;
  } catch {
    unavailable();
    return false;
  }
}
