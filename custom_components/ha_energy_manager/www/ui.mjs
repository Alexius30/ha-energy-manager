/** Shared UI primitives. Keep markup and semantic colors independent of data sources. */
export const escape = value => String(value ?? "").replace(/[&<>"']/g, char =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[char]);
export const pages = [
  ["overview", "Übersicht", "mdi:view-dashboard-outline"],
  ["analysis", "Energieanalyse", "mdi:chart-line"],
  ["tariffs", "Stromtarife", "mdi:flash-outline"],
  ["costs", "Stromkosten", "mdi:cash-multiple"],
  ["charging", "Laden", "mdi:ev-station"],
  ["settings", "Einstellungen", "mdi:cog-outline"],
];
export const settingsPages = [
  ["general", "Allgemein", "mdi:tune"],
  ["sensors", "Sensoren", "mdi:meter-electric-outline"],
  ["pv", "PV-Anlagen", "mdi:solar-power"],
  ["price", "Tarife", "mdi:cash-clock"],
  ["ev", "E-Auto", "mdi:car-electric"],
  ["checks", "Konfigurationsstatus", "mdi:clipboard-check-outline"],
  ["design", "Darstellung", "mdi:palette-outline"],
  ["logs", "Logs", "mdi:text-box-search-outline"],
  ["data", "Daten & Backup", "mdi:database-outline"],
];
export const icon = name => '<ha-icon icon="' + escape(name) + '" aria-hidden="true"></ha-icon>';
export function navigation(items, active, attr, label, cssClass = "") {
  return '<nav class="navigation ' + cssClass + '" aria-label="' + escape(label) + '">' +
    items.map(([id, name, glyph]) => '<button type="button" class="nav-button' +
      (id === active ? ' active' : '') + '" data-' + attr + '="' + escape(id) + '"' +
      (id === active ? ' aria-current="page"' : '') + '>' + icon(glyph) + '<span>' +
      escape(name) + '</span></button>').join("") + '</nav>';
}
export function heading(title, description = "", action = "") {
  return '<div class="section-head"><div><h2>' + escape(title) + '</h2>' +
    (description ? '<p class="hint">' + escape(description) + '</p>' : '') + '</div>' + action + '</div>';
}
export function section(title, content, description = "", action = "", extra = "") {
  return '<section class="panel ' + extra + '">' + heading(title, description, action) + content + '</section>';
}
export function metric({label, value, unit = "", detail = "", tone = "", glyph = "", missing = false}) {
  return '<article class="metric ' + (missing ? "muted " : "") + escape(tone) + '"><div class="metric-top">' +
    (glyph ? '<span class="metric-icon">' + icon(glyph) + '</span>' : '') + '<span>' + escape(label) +
    '</span></div><div class="value">' + escape(value) + (unit ? ' <small>' + escape(unit) + '</small>' : '') +
    '</div>' + (detail ? '<div class="metric-detail">' + escape(detail) + '</div>' : '') + '</article>';
}
export function formatPrice(value) {
  return value == null || !Number.isFinite(Number(value)) ? "–" :
    Number(value).toLocaleString("de-AT", {minimumFractionDigits:4, maximumFractionDigits:4});
}
export function dateTime(value, timeZone, options = {}) {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleString("de-AT", {
    timeZone, day:"2-digit", month:"2-digit", hour:"2-digit", minute:"2-digit", ...options
  }) : "–";
}

export function editorSection(title,body,hint=""){
  return '<section class="editor-section"><h4>'+escape(title)+'</h4>'+body+
    (hint?'<small>'+escape(hint)+'</small>':"")+'</section>';
}
export function choiceList(options){
  return options.map(([key,label],i)=>`<label class="rule-toggle"><input type="radio" name="decision" value="${escape(key)}" ${i?"":"checked"}>${escape(label)}</label>`).join("");
}
