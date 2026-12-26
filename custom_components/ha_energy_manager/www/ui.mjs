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
export {icon,navigation,heading,section,metric} from "./dashboard-provider.mjs?v=0.9.8b14";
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
