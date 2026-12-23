/* HA Energy Manager — panel shell, version 0.9.6b1 */
class HaEnergyManagerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._panel = null;
    this._config = null;
    this._storedPayload = null;
    this._settingsOpen = false;
    this._dataVisible = false;
    this._busy = false;
    this._loading = false;
    this._loadAttempted = false;
    this._statisticsPayload = null;
    this._statisticsLoading = false;
    this._statisticsRequestId = 0;
    const today = new Date();
    this._historyDate = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
    this._customStart = this._historyDate;
    this._customEnd = this._historyDate;
    this._saveMessage = "";
    this._priceHistory = [];
    this._tariffDeleteConfirm = null;
    this._clockTimer = null;
  }

  connectedCallback() {
    if (!this._clockTimer) this._clockTimer = setInterval(() => {
      if (this._config && !this._settingsOpen) this._render();
    }, 60000);
  }

  disconnectedCallback() {
    if (this._clockTimer) clearInterval(this._clockTimer);
    this._clockTimer = null;
  }

  set hass(value) {
    this._hass = value;
    if (!this._loading && !this._config && !this._loadAttempted) this._loadInitial();
    else if (!this.shadowRoot.activeElement || !["INPUT", "SELECT", "TEXTAREA", "HA-ENTITY-PICKER"].includes(this.shadowRoot.activeElement.tagName)) this._render();
  }

  set panel(value) {
    this._panel = value;
    this._render();
  }

  _escape(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
  }

  async _api(path, options = {}) {
    const token = this._hass?.auth?.data?.access_token;
    if (!token) throw new Error("Home-Assistant-Anmeldung konnte nicht gelesen werden.");
    const response = await fetch(path, {
      ...options,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...(options.headers || {})
      }
    });
    if (!response.ok) {
      let message = `Anfrage fehlgeschlagen (HTTP ${response.status}).`;
      try { message = (await response.text()) || message; } catch (_) {}
      throw new Error(message);
    }
    return response;
  }

  async _loadInitial() {
    if (this._loading || !this._hass) return;
    this._loading = true;
    try {
      this._loadAttempted = true;
      const configResponse = await this._api("/api/ha_energy_manager/config");
      const configPayload = await configResponse.json();
      this._config = this._normalizeConfig(configPayload.config || {});
      this._render();
    } catch (error) {
      this._loadAttempted = true;
      this._loadError = error.message;
      this._render();
    } finally {
      this._loading = false;
    }
  }

  _normalizeConfig(config) {
    return {
      display_name: config.display_name || "HA Energy Manager",
      plants: Array.isArray(config.plants) ? config.plants.map((plant, index) => ({
        id: plant.id || `pv-${index + 1}`,
        name: plant.name || `PV-Anlage ${index + 1}`,
        power_entity: plant.power_entity || "",
        energy_entity: plant.energy_entity || ""
      })) : [],
      grid: {
        power_entity: config.grid?.power_entity || "",
        import_energy_entity: config.grid?.import_energy_entity || "",
        export_energy_entity: config.grid?.export_energy_entity || "",
        power_sign: config.grid?.power_sign || "import_positive"
      },
      battery: {
        power_entity: config.battery?.power_entity || "",
        soc_entity: config.battery?.soc_entity || "",
        power_sign: config.battery?.power_sign || "discharge_positive"
      },
      theme: config.theme === "ha" ? "default" : (config.theme || "default"),
      period: config.period || "day",
      price: { source: config.price?.source || "manual", import_price: Number(config.price?.import_price ?? 0), feedin_price: Number(config.price?.feedin_price ?? 0), price_entity: config.price?.price_entity || "", tariff_profiles: Array.isArray(config.price?.tariff_profiles) ? config.price.tariff_profiles.map((p, i) => ({ id: p.id || "tariff-" + (i + 1), name: p.name || "Tarif " + (i + 1), direction: p.direction || "import", price_eur_kwh: Number(p.price_eur_kwh ?? 0), weekdays: Array.isArray(p.weekdays) ? p.weekdays : [0,1,2,3,4,5,6], start_time: p.start_time || "00:00", end_time: p.end_time || "23:59", valid_from: p.valid_from || "", valid_to: p.valid_to || "", enabled: p.enabled !== false })) : [], tariff_profiles_json: JSON.stringify(config.price?.tariff_profiles || [], null, 2) }
    };
  }


  _availableThemes() {
    const themes = this._hass?.themes?.themes || {};
    return Object.keys(themes).sort((a, b) => a.localeCompare(b, "de"));
  }

  _themeSelectorMarkup() {
    const names = this._availableThemes();
    const options = ['<option value="default">Standarddesign (unabhängig vom HA-Theme)</option>']
      .concat(names.map((name) => '<option value="' + this._escape(name) + '"' +
        (this._config.theme === name ? ' selected' : '') + '>' + this._escape(name) + '</option>'));
    if (this._config.theme !== "default" && !names.includes(this._config.theme)) {
      options.push('<option value="' + this._escape(this._config.theme) + '" selected>' + this._escape(this._config.theme) + ' (nicht verfügbar)</option>');
    }
    return '<label class="field"><span>Theme für den Energy Manager</span><select id="theme-select">' + options.join("") +
      '</select><small>Alle in Home Assistant verfügbaren Themes werden hier angeboten. Die Auswahl ändert nicht das globale Home-Assistant-Theme.</small></label>';
  }

  _applySelectedTheme() {
    if (!this._config || !this.style) return;
    for (const property of (this._themeProperties || [])) this.style.removeProperty(property);
    this._themeProperties = [];
    const dark = !!(this._hass?.themes?.darkMode ?? this._hass?.themes?.dark);
    const themes = this._hass?.themes?.themes || {};
    let theme;
    if (!this._config.theme || this._config.theme === "default") {
      theme = dark ? {
        "primary-color": "#4b9be8", "primary-background-color": "#111827",
        "secondary-background-color": "#172033", "card-background-color": "#1f2937",
        "ha-card-background": "#1f2937", "primary-text-color": "#f3f4f6",
        "secondary-text-color": "#aab4c4", "divider-color": "#374151",
        "input-fill-color": "#172033", "text-primary-color": "#ffffff",
        "success-color": "#43a047", "warning-color": "#d99b20",
        "error-color": "#e35d6a", "info-color": "#3985c6"
      } : {
        "primary-color": "#2879c7", "primary-background-color": "#f5f7fa",
        "secondary-background-color": "#edf1f5", "card-background-color": "#ffffff",
        "ha-card-background": "#ffffff", "primary-text-color": "#1f2937",
        "secondary-text-color": "#64748b", "divider-color": "#dbe2ea",
        "input-fill-color": "#ffffff", "text-primary-color": "#ffffff",
        "success-color": "#43a047", "warning-color": "#d99b20",
        "error-color": "#d32f2f", "info-color": "#3985c6"
      };
    } else {
      const resolveTheme = (name, seen = new Set()) => {
        if (seen.has(name) || !themes[name] || typeof themes[name] !== "object") return {};
        seen.add(name);
        const current = themes[name];
        const inherited = current.extends ? resolveTheme(current.extends, seen) : {};
        const merged = { ...inherited, ...current };
        if (inherited.modes || current.modes) merged.modes = { light: { ...(inherited.modes?.light || {}), ...(current.modes?.light || {}) }, dark: { ...(inherited.modes?.dark || {}), ...(current.modes?.dark || {}) } };
        return merged;
      };
      theme = resolveTheme(this._config.theme);
      if (!Object.keys(theme).length) return;
    }
    const variables = { ...theme };
    delete variables.modes;
    delete variables.extends;
    if (theme.modes && typeof theme.modes === "object") Object.assign(variables, theme.modes[dark ? "dark" : "light"] || {});
    for (const [key, value] of Object.entries(variables)) {
      if (key === "extends" || value == null || typeof value === "object") continue;
      const property = key.startsWith("--") ? key : "--" + key;
      if (!/^--[a-zA-Z0-9_-]+$/.test(property)) continue;
      this.style.setProperty(property, String(value));
      this._themeProperties.push(property);
    }
  }

  _wirePickers() {
    this.shadowRoot.querySelectorAll("ha-entity-picker").forEach((picker) => {
      picker.includeDomains = ["sensor"];
      if (picker.dataset.unit) picker.includeUnitOfMeasurement = [picker.dataset.unit];
      picker.value = picker.getAttribute("value") || "";
      picker.addEventListener("value-changed", (event) => {
        this._setField(picker.dataset.field, event.detail?.value || "");
        this._render();
      });
    });
  }

  _sensor(entityId, label, unit) {
    if (!entityId) return { label, value: "Nicht konfiguriert", unit, status: "empty", missing: true };
    const state = this._hass?.states?.[entityId];
    if (!state || ["unknown", "unavailable"].includes(state.state)) {
      return { label, value: "Nicht verfügbar", unit, entity: entityId, status: "error", missing: true };
    }
    const actualUnit = state.attributes?.unit_of_measurement || "";
    if (actualUnit !== unit) return { label, value: `Falsche Einheit (erwartet ${unit})`, unit: actualUnit, entity: entityId, status: "error", missing: true };
    const number = Number(state.state);
    if (!Number.isFinite(number)) return { label, value: "Ungültiger Wert", unit, entity: entityId, status: "error", missing: true };
    return { label, value: number, unit, entity: entityId, status: "ok", missing: false };
  }

  _sumSensors(entityIds, label, unit) {
    const ids = (entityIds || []).filter(Boolean);
    if (!ids.length) return { label, value: "Nicht konfiguriert", unit, missing: true };
    const readings = ids.map((id) => this._sensor(id, label, unit));
    if (readings.some((item) => item.missing)) return { label, value: "Sensor nicht verfügbar", unit, missing: true };
    return { label, value: readings.reduce((sum, item) => sum + item.value, 0), unit, missing: false, entity: ids.join(", ") };
  }

  _powerMetrics() {
    const config = this._config;
    const plantMetrics = config.plants.map((plant) => ({
      ...plant,
      power: this._sensor(plant.power_entity, plant.name, "W"),
      energy: this._sensor(plant.energy_entity, plant.name + " Energie", "kWh")
    }));
    const pv = this._sumSensors(config.plants.map((p) => p.power_entity), "PV-Gesamtleistung", "W");
    const pvEnergy = this._sumSensors(config.plants.map((p) => p.energy_entity), "PV-Energie", "kWh");
    const grid = this._sensor(config.grid.power_entity, "Netzleistung", "W");
    const battery = this._sensor(config.battery.power_entity, "Speicherleistung", "W");
    const soc = this._sensor(config.battery.soc_entity, "Speicher-Ladezustand", "%");
    let home = { label: "Hausverbrauch (berechnet)", value: "Quellsensor fehlt", unit: "W", missing: true };
    if (!pv.missing && !grid.missing && (!config.battery.power_entity || !battery.missing)) {
      const signedGrid = config.grid.power_sign === "export_positive" ? -grid.value : grid.value;
      const signedBattery = !config.battery.power_entity ? 0 :
        (config.battery.power_sign === "charge_positive" ? -battery.value : battery.value);
      home = { label: "Hausverbrauch (berechnet)", value: Math.max(0, pv.value + signedGrid + signedBattery), unit: "W", missing: false };
    }
    return { plantMetrics, pv, pvEnergy, grid, battery, soc, home };
  }

  _format(value) {
    return Number.isFinite(value) ? new Intl.NumberFormat("de-AT", { maximumFractionDigits: 1 }).format(value) : "–";
  }

  _card(item, icon) {
    return `<article class="metric ${item.missing ? "muted" : ""}">
      <div class="metric-top"><span class="icon">${icon}</span><span>${this._escape(item.label)}</span></div>
      <div class="value">${typeof item.value === "number" ? this._format(item.value) : this._escape(item.value)} <small>${this._escape(item.unit)}</small></div>
      ${item.entity ? `<div class="entity">${this._escape(item.entity)}</div>` : ""}
    </article>`;
  }

  _field(label, field, unit, selected) {
    const encodedUnit = JSON.stringify([unit]).replace(/"/g, "&quot;");
    const reading = this._sensor(selected, label, unit);
    const current = typeof reading.value === "number" ? this._format(reading.value) + " " + unit : reading.value;
    const status = reading.status === "ok" ? "Verfügbar" : reading.status === "empty" ? "Nicht ausgewählt" : "Prüfen";
    return '<div class="sensor-setting"><div class="field"><span>' + this._escape(label) + '</span>' +
      '<ha-entity-picker data-field="' + field + '" data-unit="' + unit + '" include-domains=\'["sensor"]\' include-unit-of-measurement="' + encodedUnit + '" show-entity-id value="' + this._escape(selected || "") + '"></ha-entity-picker></div>' +
      '<div class="sensor-live ' + reading.status + '"><span class="live-dot"></span><span class="live-entity">' + this._escape(selected || "Kein Sensor ausgewählt") + '<small>' + status + '</small></span><strong>' + this._escape(current) + '</strong></div></div>';
  }
  _plantEditor(plant, index) {
    return `<article class="plant-edit">
      <div class="plant-head"><strong>PV-Anlage ${index + 1}</strong><button type="button" class="danger small" data-remove-plant="${index}">Entfernen</button></div>
      <label class="field"><span>Name der Anlage</span><input data-field="plants.${index}.name" maxlength="64" value="${this._escape(plant.name)}"></label>
      ${this._field("Leistungssensor (W)", `plants.${index}.power_entity`, "W", plant.power_entity)}
      ${this._field("Energiezähler (kWh)", `plants.${index}.energy_entity`, "kWh", plant.energy_entity)}
    </article>`;
  }

  _tariffAt(direction, moment) {
    const timeZone = this._hass?.config?.time_zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
    const parts = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {
      timeZone, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23", weekday: "short"
    }).formatToParts(moment).map((part) => [part.type, part.value]));
    const time = parts.hour + ":" + parts.minute;
    const profiles = this._config.price.tariff_profiles.filter((p) => {
      if (!p.enabled || p.direction !== direction) return false;
      const overnight = p.start_time > p.end_time;
      const matchesTime = overnight ? (time >= p.start_time || time <= p.end_time) : (time >= p.start_time && time <= p.end_time);
      if (!matchesTime) return false;
      const anchor = new Date(Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day)));
      if (overnight && time <= p.end_time) anchor.setUTCDate(anchor.getUTCDate() - 1);
      const day = (anchor.getUTCDay() + 6) % 7;
      const date = anchor.getUTCFullYear() + "-" + String(anchor.getUTCMonth() + 1).padStart(2, "0") + "-" + String(anchor.getUTCDate()).padStart(2, "0");
      if (!p.weekdays.includes(day)) return false;
      if (p.valid_from && date < p.valid_from) return false;
      if (p.valid_to && date > p.valid_to) return false;
      return true;
    });
    if (profiles.length) return { ...profiles[profiles.length - 1], isBase: false };
    let basePrice = direction === "import" ? this._config.price.import_price : this._config.price.feedin_price;
    let baseName = "Grundtarif";
    if (direction === "import" && this._config.price.source === "ha_entity") {
      const priceState = this._hass?.states?.[this._config.price.price_entity];
      const sensorPrice = Number(priceState?.state);
      if (priceState?.attributes?.unit_of_measurement === "€/kWh" && Number.isFinite(sensorPrice) && sensorPrice >= 0 && sensorPrice <= 100) {
        basePrice = sensorPrice;
        baseName = "Preis-Sensor (aktueller Wert)";
      }
    }
    return { id: "base_" + direction, name: baseName, price_eur_kwh: basePrice, isBase: true };
  }

  _currentTariff(direction) { return this._tariffAt(direction, new Date()); }

  _formatTariffPrice(value) {
    return Number(value || 0).toLocaleString("de-AT", { minimumFractionDigits: 4, maximumFractionDigits: 4 });
  }

  _tariffForecastMarkup() {
    const start = new Date();
    const end = new Date(start.getTime() + 48 * 60 * 60 * 1000);
    const total = end.getTime() - start.getTime();
    const timeZone = this._hass?.config?.time_zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
    const formatDateTime = (value) => value.toLocaleString("de-AT", {
      timeZone, weekday: "short", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit"
    });
    const lane = (direction, label) => {
      const segments = [];
      for (let cursor = new Date(start); cursor < end; cursor = new Date(cursor.getTime() + 60000)) {
        const tariff = this._tariffAt(direction, cursor);
        const key = String(tariff.id || tariff.name) + "|" + Number(tariff.price_eur_kwh).toFixed(6);
        const previous = segments[segments.length - 1];
        if (previous && previous.key === key) previous.end = new Date(Math.min(end.getTime(), cursor.getTime() + 60000));
        else segments.push({ key, tariff, start: new Date(cursor), end: new Date(Math.min(end.getTime(), cursor.getTime() + 60000)) });
      }
      const bars = segments.map((segment) => {
        const width = (segment.end.getTime() - segment.start.getTime()) / total * 100;
        const title = segment.tariff.name + " · " + this._formatTariffPrice(segment.tariff.price_eur_kwh) + " €/kWh · " + formatDateTime(segment.start) + " bis " + formatDateTime(segment.end);
        const labelText = width >= 11 ? this._formatTariffPrice(segment.tariff.price_eur_kwh) + " €" : "";
        return '<div class="tariff-segment ' + (segment.tariff.isBase ? "base" : "zone") + '" style="width:' + width + '%" title="' + this._escape(title) + '"><span>' + this._escape(labelText) + '</span></div>';
      }).join("");
      const rows = segments.map((segment) => '<div class="forecast-entry"><time>' + this._escape(formatDateTime(segment.start)) + ' – ' + this._escape(formatDateTime(segment.end)) + '</time><strong>' + this._escape(segment.tariff.name) + '</strong><span>' + this._formatTariffPrice(segment.tariff.price_eur_kwh) + ' €/kWh</span></div>').join("");
      return '<section class="forecast-lane"><div class="forecast-lane-head"><strong>' + label + '</strong><span>' + segments.length + ' Preisabschnitte</span></div><div class="tariff-timeline">' + bars + '</div><div class="timeline-ticks"><span>Jetzt</span><span>+12 h</span><span>+24 h</span><span>+36 h</span><span>+48 h</span></div><div class="forecast-entries">' + rows + '</div></section>';
    };
    return '<div class="tariff-forecast"><div class="forecast-heading"><div><h3>Preisvorschau – nächste 48 Stunden</h3><p class="hint">Zeitachse in lokaler Home-Assistant-Zeit. Jeder Abschnitt zeigt den geltenden Preis in €/kWh; Tarifzonen ersetzen den Grundtarif.' + (this._config.price.source === "ha_entity" ? ' Bei einem HA-Preissensor wird dessen aktueller Wert als Fallback angezeigt – künftige Sensoränderungen sind nicht vorhersagbar.' : '') + '</p></div><span class="forecast-range">' + this._escape(formatDateTime(start)) + ' – ' + this._escape(formatDateTime(end)) + '</span></div>' + lane("import", "Netzbezug") + lane("feed_in", "Einspeisung") + '</div>';
  }

  _currentTariffMarkup() {
    const describe = (tariff, label) => '<article class="current-tariff"><span class="tariff-direction">' + label + '</span><strong>' + this._escape(tariff.name) + '</strong><div class="current-price">' + this._formatTariffPrice(tariff.price_eur_kwh) + ' €/kWh</div><small>' + (tariff.isBase ? 'Grundtarif – gilt, wenn keine passende aktive Tarifzone greift.' : 'Tarifzone ersetzt den Grundtarif während ihrer Gültigkeit vollständig.') + '</small></article>';
    return '<div class="current-tariff-grid">' + describe(this._currentTariff("import"), "Aktueller Netzbezug") + describe(this._currentTariff("feed_in"), "Aktuelle Einspeisung") + '</div>';
  }
  _tariffEditor(profile, index) {
    const days = [{v:0,n:"Mo"},{v:1,n:"Di"},{v:2,n:"Mi"},{v:3,n:"Do"},{v:4,n:"Fr"},{v:5,n:"Sa"},{v:6,n:"So"}];
    const selectedDays = profile.weekdays.map((d) => days.find((item) => item.v === d)?.n).filter(Boolean).join(", ") || "Keine Tage ausgewählt";
    return `<details class="tariff-card"><summary class="tariff-summary"><span><strong>${this._escape(profile.name || "Tarifzone " + (index + 1))}</strong><small>${profile.direction === "feed_in" ? "Einspeisung" : "Netzbezug"} · ${this._format(Number(profile.price_eur_kwh), 4)} €/kWh · ${this._escape(profile.start_time)}–${this._escape(profile.end_time)} · ${this._escape(selectedDays)}</small></span><span class="summary-actions"><span class="zone-state">${profile.enabled ? "Aktiv" : "Deaktiviert"}</span><button type="button" class="danger small" data-remove-tariff="${index}">Entfernen</button></span></summary><div class="tariff-card-body">
      <div class="tariff-fields">
        <label class="field"><span>Tarifname</span><input data-tariff="${index}" data-prop="name" maxlength="80" value="${this._escape(profile.name)}"></label>
        <label class="field"><span>Tarifart</span><select data-tariff="${index}" data-prop="direction"><option value="import" ${profile.direction==="import"?"selected":""}>Netzbezug</option><option value="feed_in" ${profile.direction==="feed_in"?"selected":""}>Einspeisung</option></select></label>
        <label class="field"><span>Preis (€/kWh)</span><input type="number" min="0" max="100" step="0.0001" data-tariff="${index}" data-prop="price_eur_kwh" value="${profile.price_eur_kwh}"></label>
        <label class="field"><span>Von</span><input type="time" data-tariff="${index}" data-prop="start_time" value="${profile.start_time}"></label>
        <label class="field"><span>Bis</span><input type="time" data-tariff="${index}" data-prop="end_time" value="${profile.end_time}"></label>
        <label class="field"><span>Gültig ab (optional)</span><input type="date" data-tariff="${index}" data-prop="valid_from" value="${profile.valid_from||""}"></label>
        <label class="field"><span>Gültig bis (optional)</span><input type="date" data-tariff="${index}" data-prop="valid_to" value="${profile.valid_to||""}"></label>
      </div>
      <div class="weekday-row"><span>Wochentage</span>${days.map(d=>`<label><input type="checkbox" data-tariff-day="${index}" value="${d.v}" ${profile.weekdays.includes(d.v)?"checked":""}> ${d.n}</label>`).join("")}</div>
      <label class="toggle-field"><input type="checkbox" data-tariff="${index}" data-prop="enabled" ${profile.enabled?"checked":""}> Tarifzone aktiv</label>
    </div></details>`;
  }

  _priceHistoryMarkup() {
    const groups = new Map();
    for (const item of this._priceHistory) {
      const key = item.effective_at || item.recorded_at || "unknown";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    }
    const weekdayNames = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
    const formatStamp = (value) => {
      if (!value || value === "unknown") return "Zeitpunkt unbekannt";
      const date = new Date(value);
      return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString("de-AT", { dateStyle: "medium", timeStyle: "short" });
    };
    const cards = [...groups.entries()].sort((a, b) => b[0].localeCompare(a[0])).map(([stamp, items]) => {
      const entries = items.map((item) => {
        const direction = item.direction === "feed_in" ? "Einspeisung" : "Netzbezug";
        const days = Array.isArray(item.weekdays) && item.weekdays.length
          ? item.weekdays.map((d) => weekdayNames[d]).filter(Boolean).join(", ") : "Alle Tage";
        const schedule = item.is_base ? "Fallback – außerhalb passender Tarifzonen"
          : (item.start_time && item.end_time ? item.start_time + "–" + item.end_time + " · " + days : "Keine Zeitregel hinterlegt");
        const validity = item.valid_from || item.valid_to
          ? "Profil-Datum: " + (item.valid_from || "offen") + " bis " + (item.valid_to || "offen")
          : "Keine zusätzliche Datumsbegrenzung";
        const effectiveStatus = item.effective_to ? "Ersetzt am " + formatStamp(item.effective_to) : "Aktuelle Version";
        const sourceLabel = item.source === "ha_entity" ? "Preissensor" : item.source === "legacy_price_history" ? "Migrierte Historie" : "Manueller Tarif";
        return '<article class="price-history-entry"><div class="history-entry-main"><strong>' + this._escape(item.name || item.tariff_id || "Tarif") + '</strong><span class="history-direction">' + direction + '</span></div><div class="history-entry-price">' + this._formatTariffPrice(item.price_eur_kwh) + ' €/kWh</div><p>' + this._escape(schedule) + '</p><small>' + this._escape(validity) + ' · ' + this._escape(effectiveStatus) + ' · ' + this._escape(sourceLabel) + ' · ' + (item.enabled === false ? "Deaktiviert" : "Aktiv") + '</small></article>';
      }).join("");
      return '<details class="price-history-group"><summary><span><strong>' + this._escape(formatStamp(stamp)) + '</strong><small>' + items.length + ' Tarifversionen zu diesem Änderungszeitpunkt</small></span><span class="history-chevron">Details anzeigen</span></summary><div class="price-history-grid">' + entries + '</div></details>';
    }).join("");
    return '<section class="price-history-section"><div class="section-head"><div><h3>Preishistorie</h3><p class="hint">Nach Wirksamkeitszeitpunkt gruppierte, unveränderliche Tarifversionen. Sie dokumentieren den Preis, der für die jeweilige Zeitspanne galt.</p></div><span class="history-count">' + this._priceHistory.length + ' Einträge</span></div>' + (cards || '<p class="empty">Noch keine Tarifversionen erfasst.</p>') + '</section>';
  }

  async _loadPriceHistory() {
    try {
      const response = await this._api("/api/ha_energy_manager/price_history");
      const payload = await response.json();
      this._priceHistory = Array.isArray(payload.history) ? payload.history : [];
      if (this._settingsOpen) this._render();
    } catch (error) {
      this._saveMessage = "Preishistorie konnte nicht geladen werden: " + error.message;
    }
  }

  _settingsMarkup() {
    if (!this._settingsOpen) return "";
    const c = this._config;
    return `<section class="settings panel">
      <div class="section-head"><div><div class="eyebrow">Konfiguration</div><h2>Einstellungen</h2></div><button id="close-settings" class="quiet" type="button">Schließen</button></div>
      <nav class="settings-nav"><button type="button" data-settings-jump="settings-sensors">Sensorverwaltung</button><button type="button" class="secondary" data-settings-jump="settings-price">Preisverwaltung</button><button type="button" class="secondary" data-settings-jump="settings-other">Sonstiges</button></nav><section id="settings-sensors"><h3>Sensorverwaltung</h3><p class="hint">Die Sensorzuordnung wird hier im Energy Manager gespeichert. Es ist kein Wechsel in die Home-Assistant-Integrationsverwaltung nötig.</p>
      <label class="field"><span>Dashboard-Name</span><input data-field="display_name" maxlength="64" value="${this._escape(c.display_name)}"></label>
      <div class="section-head compact"><h3>PV-Anlagen</h3><button id="add-plant" type="button" class="secondary">＋ PV-Anlage hinzufügen</button></div>
      <div class="plant-list">${c.plants.length ? c.plants.map((p, i) => this._plantEditor(p, i)).join("") : '<p class="empty">Noch keine PV-Anlage angelegt. Füge deine erste Anlage hinzu.</p>'}</div>
      <div class="subsection"><h3>Netzanschluss / Stromzähler</h3>
        ${this._field("Netzleistung (W)", "grid.power_entity", "W", c.grid.power_entity)}
        ${this._field("Netzbezug-Zähler (kWh)", "grid.import_energy_entity", "kWh", c.grid.import_energy_entity)}
        ${this._field("Einspeise-Zähler (kWh)", "grid.export_energy_entity", "kWh", c.grid.export_energy_entity)}
        <label class="field"><span>Vorzeichen Netzleistung</span><select data-field="grid.power_sign">
          <option value="import_positive" ${c.grid.power_sign === "import_positive" ? "selected" : ""}>Positiv = Netzbezug</option>
          <option value="export_positive" ${c.grid.power_sign === "export_positive" ? "selected" : ""}>Positiv = Einspeisung</option>
        </select></label>
      </div>
      <div class="subsection"><h3>Stromspeicher</h3>
        ${this._field("Speicherleistung (W)", "battery.power_entity", "W", c.battery.power_entity)}
        ${this._field("Ladezustand (%)", "battery.soc_entity", "%", c.battery.soc_entity)}
        <label class="field"><span>Vorzeichen Speicherleistung</span><select data-field="battery.power_sign">
          <option value="discharge_positive" ${c.battery.power_sign === "discharge_positive" ? "selected" : ""}>Positiv = Entladen</option>
          <option value="charge_positive" ${c.battery.power_sign === "charge_positive" ? "selected" : ""}>Positiv = Laden</option>
        </select></label>
      </div>
      </section><section id="settings-price"><div class="subsection"><h3>Preisverwaltung</h3>
        <p class="hint">Der Grundtarif ist der vollständige Preis pro kWh inklusive Netzentgelten, Steuern und Abgaben. Eine passende Tarifzone ersetzt diesen Grundtarif im angegebenen Zeitraum vollständig – die Preise werden nicht addiert. Wenn keine aktive Zone passt, gilt der Grundtarif.</p><h3>Aktuell gültige Tarife</h3>${this._currentTariffMarkup()}
        <label class="field"><span>Preisquelle</span><select data-field="price.source">
          <option value="manual" ${c.price.source === "manual" ? "selected" : ""}>Manuell</option>
          <option value="ha_entity" ${c.price.source === "ha_entity" ? "selected" : ""}>Home-Assistant-Preissensor</option>
          <option value="external" ${c.price.source === "external" ? "selected" : ""}>Externe Quelle (noch nicht angebunden)</option>
        </select></label>
        <label class="field"><span>Netzbezug Gesamtpreis (€/kWh)</span><input type="number" min="0" max="100" step="0.0001" data-field="price.import_price" value="${c.price.import_price}"></label>
        <label class="field"><span>Einspeisevergütung (€/kWh)</span><input type="number" min="0" max="100" step="0.0001" data-field="price.feedin_price" value="${c.price.feedin_price}"></label>
        
        <div class="tariff-editor"><div class="section-head compact"><h3>Tarifzonen & Zeitfenster</h3><button id="add-tariff" type="button" class="secondary">＋ Tarifzone hinzufügen</button></div><div class="tariff-list">${c.price.tariff_profiles.map((p, i) => this._tariffEditor(p, i)).join("") || '<p class="empty">Keine Tarifzone angelegt.</p>'}</div></div>
        ${c.price.source === "ha_entity" ? '<label class="field"><span>Preis-Sensor (€/kWh)</span><input data-field="price.price_entity" value="' + this._escape(c.price.price_entity) + '" placeholder="sensor.strompreis"></label>' : ""}
        <p class="hint">Tarifzonen sind standardmäßig eingeklappt. Öffne eine Zone, um ihre Einstellungen zu ändern. Bei mehreren gleichzeitig passenden Zonen hat die zuletzt konfigurierte Zone Vorrang. Preisänderungen werden als Historie gespeichert; vergangene Kosten werden nicht rückwirkend neu berechnet.</p>${this._priceHistoryMarkup()}
      </div>
      </div></section><section id="settings-other"><div class="subsection"><h3>Sonstiges</h3>${this._themeSelectorMarkup()}</div></section>
      <div class="actions"><span id="save-status" role="status">${this._escape(this._saveMessage)}</span><button id="save-config" type="button">Einstellungen speichern</button></div>
    </section>`;
  }

  _historyMarkup() {
    if (!this._dataVisible) return "";
    const data = this._storedPayload?.data || {};
    const daily = data.daily_energy || {};
    const finance = data.daily_financials || {};
    const legacy = data.daily_totals || {};
    const period = this._config.period;
    const date = this._historyDate;
    const [year, month] = date.split("-").map(Number);
    const inPeriod = (key) => {
      if (period === "day") return key === date;
      if (period === "month") return key.startsWith(`${year}-${String(month).padStart(2, "0")}`);
      if (period === "year") return key.startsWith(`${year}-`);
      return key >= this._customStart && key <= this._customEnd;
    };
    const keys = [...new Set([...Object.keys(daily), ...Object.keys(legacy)])].filter(inPeriod).sort();
    const snapshotId = period === "month" ? `month:${date.slice(0, 7)}` : period === "year" ? `year:${date.slice(0, 4)}` : null;
    const snapshot = snapshotId ? (data.billing_periods || []).find((item) => item.period_id === snapshotId && item.locked) : null;
    const snapshotEnergy = snapshot?.report?.energy_kwh || {};
    const snapshotFinance = snapshot?.report?.financial_eur || {};
    const observedFlows = new Set(snapshot?.report?.observed_flows || keys.flatMap((key) => (daily[key] || {}).observed_flows || []));
    const observedValuations = new Set(snapshot?.report?.observed_valuations || keys.flatMap((key) => (finance[key] || data.daily_costs?.[key] || {}).observed_valuations || []));
    let hasCostData = observedValuations.has("cost"), hasRevenueData = observedValuations.has("revenue"), hasAvoidedData = observedValuations.has("avoided_cost"), hasNetData = hasCostData || hasRevenueData;
    const totals = {
      pv: 0, home: 0, self: 0, import: 0, export: 0,
      cost: 0, revenue: 0, avoided: 0, net: 0
    };
    let hasSelfConsumption = false;
    let hasSelfConsumptionIncomplete = false;
    const rows = keys.map((key) => {
      const energy = daily[key] || legacy[key] || {};
      const money = finance[key] || data.daily_costs?.[key] || {};
      const flows = new Set(energy.observed_flows || []);
      if (!energy.observed_flows && legacy[key]) {
        if ("pv_production_kwh" in legacy[key]) flows.add("pv_generation");
        if ("grid_import_kwh" in legacy[key]) flows.add("grid_import");
        if ("grid_export_kwh" in legacy[key]) flows.add("grid_export");
      }
      const pv = Number(energy.pv_generation_kwh ?? energy.pv_production_kwh ?? 0);
      const home = Number(energy.home_consumption_kwh || 0);
      const self = energy.pv_self_consumption_kwh;
      const selfIncomplete = Array.isArray(energy.quality_flags) && energy.quality_flags.includes("pv_self_consumption_incomplete");
      if (selfIncomplete) hasSelfConsumptionIncomplete = true;
      const imp = Number(energy.grid_import_kwh || 0);
      const exp = Number(energy.grid_export_kwh || 0);
      const cost = Number(money.grid_import_cost_eur || 0);
      const revenue = Number(money.feed_in_revenue_eur || 0);
      const avoided = Number(money.avoided_grid_cost_eur || 0);
      const net = Number(money.net_energy_cost_eur ?? (cost - revenue));
      const qualityFlags = [...new Set([...(energy.quality_flags || []), ...(money.quality_flags || [])])];
      const qualityLabel = qualityFlags.length ? qualityFlags.join(", ") : "Keine Qualitätswarnung";
      const valuations = new Set(money.observed_valuations || []);
      if (!money.observed_valuations && data.daily_costs?.[key]) {
        if ("grid_import_cost_eur" in money) valuations.add("cost");
        if ("feed_in_revenue_eur" in money) valuations.add("revenue");
      }
      hasCostData ||= valuations.has("cost");
      hasRevenueData ||= valuations.has("revenue");
      hasAvoidedData ||= valuations.has("avoided_cost");
      hasNetData ||= valuations.has("cost") || valuations.has("revenue");
      totals.pv += pv; totals.home += home; totals.import += imp; totals.export += exp;
      totals.cost += cost; totals.revenue += revenue; totals.avoided += avoided; totals.net += net;
      if (typeof self === "number" && !selfIncomplete) { totals.self += self; hasSelfConsumption = true; }
      return `<tr><td>${key}</td><td>${flows.has("pv_generation") ? this._format(pv) : "–"}</td><td>${flows.has("home_consumption") ? this._format(home) : "–"}</td><td>${selfIncomplete ? "Unvollständig" : flows.has("pv_self_consumption") && typeof self === "number" ? this._format(self) : "–"}</td><td>${flows.has("grid_import") ? this._format(imp) : "–"}</td><td>${flows.has("grid_export") ? this._format(exp) : "–"}</td><td>${valuations.has("cost") ? this._format(cost) + " €" : "–"}</td><td>${valuations.has("revenue") ? this._format(revenue) + " €" : "–"}</td><td>${valuations.has("avoided_cost") ? this._format(avoided) + " €" : "–"}</td><td>${valuations.has("cost") || valuations.has("revenue") ? this._format(net) + " €" : "–"}</td><td>${this._escape(qualityLabel)}</td></tr>`;
    }).join("");
    if (snapshot) {
      totals.pv = Number(snapshotEnergy.pv_generation_kwh || 0);
      totals.home = Number(snapshotEnergy.home_consumption_kwh || 0);
      totals.self = Number(snapshotEnergy.pv_self_consumption_kwh || 0);
      totals.import = Number(snapshotEnergy.grid_import_kwh || 0);
      totals.export = Number(snapshotEnergy.grid_export_kwh || 0);
      totals.cost = Number(snapshotFinance.grid_import_cost_eur || 0);
      totals.revenue = Number(snapshotFinance.feed_in_revenue_eur || 0);
      totals.avoided = Number(snapshotFinance.avoided_grid_cost_eur || 0);
      totals.net = totals.cost - totals.revenue;
      hasSelfConsumption = typeof snapshotEnergy.pv_self_consumption_kwh === "number";
      hasSelfConsumptionIncomplete = (snapshot.report?.quality_flags || []).includes("pv_self_consumption_incomplete");
      hasCostData = observedValuations.has("cost");
      hasRevenueData = observedValuations.has("revenue");
      hasAvoidedData = observedValuations.has("avoided_cost");
      hasNetData = hasCostData || hasRevenueData;
    }
    const label = period === "day" ? "Tageswerte" : period === "month" ? "Monatssumme" : period === "year" ? "Jahressumme" : "Zeitraumsumme";
    const metric = (name, value, unit = "") => `<article><span>${name}</span><strong>${value}${unit ? " " + unit : ""}</strong></article>`;
    return `<section class="panel history">
      <div class="section-head"><div><div class="eyebrow">Historie &amp; Abrechnung</div><h2>Energie- und Kostenverlauf</h2></div><span class="hint">${snapshot ? "Gespeicherter Abrechnungsstand" : label}</span></div>
      <div class="filters">
        <label class="field"><span>Ansicht</span><select id="period-select">
          <option value="day" ${period === "day" ? "selected" : ""}>Täglich</option>
          <option value="month" ${period === "month" ? "selected" : ""}>Monatlich</option>
          <option value="year" ${period === "year" ? "selected" : ""}>Jährlich</option>
          <option value="custom" ${period === "custom" ? "selected" : ""}>Benutzerdefiniert</option>
        </select></label>
        ${period !== "custom" ? `<label class="field"><span>${period === "day" ? "Tag auswählen" : period === "month" ? "Monat auswählen" : "Jahr auswählen"}</span><input id="history-date" type="${period === "month" ? "month" : period === "year" ? "number" : "date"}" ${period === "year" ? 'min="2000" max="2100"' : ""} value="${period === "month" ? date.slice(0, 7) : period === "year" ? date.slice(0, 4) : date}"></label>` : `
          <label class="field"><span>Von</span><input id="custom-start" type="date" value="${this._customStart}"></label>
          <label class="field"><span>Bis</span><input id="custom-end" type="date" value="${this._customEnd}"></label>`}
      </div>
      <div class="history-summary">
        ${metric("PV-Erzeugung", observedFlows.has("pv_generation") ? this._format(totals.pv) : "Nicht verfügbar", observedFlows.has("pv_generation") ? "kWh" : "")}
        ${metric("Hausverbrauch", observedFlows.has("home_consumption") ? this._format(totals.home) : "Nicht verfügbar", observedFlows.has("home_consumption") ? "kWh" : "")}
        ${metric("PV-Eigenverbrauch", hasSelfConsumptionIncomplete ? "Unvollständig" : hasSelfConsumption ? this._format(totals.self) : "Nicht ermittelbar", hasSelfConsumption && !hasSelfConsumptionIncomplete ? "kWh" : "")}
        ${metric("Netzbezug", observedFlows.has("grid_import") ? this._format(totals.import) : "Nicht verfügbar", observedFlows.has("grid_import") ? "kWh" : "")}
        ${metric("Netzeinspeisung", observedFlows.has("grid_export") ? this._format(totals.export) : "Nicht verfügbar", observedFlows.has("grid_export") ? "kWh" : "")}
        ${metric("Bezugskosten", hasCostData ? this._format(totals.cost) : "Nicht verfügbar", hasCostData ? "€" : "")}
        ${metric("Einspeiseerlöse", hasRevenueData ? this._format(totals.revenue) : "Nicht verfügbar", hasRevenueData ? "€" : "")}
        ${metric("Vermiedene Kosten", hasAvoidedData ? this._format(totals.avoided) : "Nicht verfügbar", hasAvoidedData ? "€" : "")}
        ${metric("Nettostromkosten", hasNetData ? this._format(totals.net) : "Nicht verfügbar", hasNetData ? "€" : "")}
      </div>
      ${this._statisticsChartsMarkup()}
      <div class="table-wrap"><table><thead><tr><th>Datum</th><th>PV (kWh)</th><th>Haus (kWh)</th><th>PV selbst (kWh)</th><th>Bezug (kWh)</th><th>Einspeisung (kWh)</th><th>Kosten (€)</th><th>Erlös (€)</th><th>Ersparnis (€)</th><th>Netto (€)</th><th>Datenqualität</th></tr></thead><tbody>${rows || '<tr><td colspan="11">Für diesen Zeitraum sind noch keine lokalen Energiedaten vorhanden.</td></tr>'}</tbody></table></div>
      <p class="hint">Direkte Zählerintervalle werden als gemessen ausgewiesen. Hausverbrauch und Speicherflüsse aus Leistungssensoren sind zeitintegrierte Schätzungen. Tarifbewertungen zwischen zwei Zählerständen sind zeitgewichtet; vermiedene Kosten sind ein rechnerischer PV-Vorteil und keine Auszahlung.</p>
    </section>`;
  }

  _render() {
    if (!this.shadowRoot || !this._hass || !this._panel) return;
    if (!this._config) {
      this.shadowRoot.innerHTML = `<main class="page"><section class="panel"><h2>HA Energy Manager</h2><p>${this._escape(this._loadError || "Konfiguration wird geladen …")}</p><button id="retry-load" type="button">Erneut versuchen</button></section></main>`;
      this.shadowRoot.querySelector("#retry-load")?.addEventListener("click", () => { this._loadError = ""; this._loadAttempted = false; this._loadInitial(); });
      return;
    }
    this._applySelectedTheme();
    if (this._settingsOpen) {
      this.shadowRoot.innerHTML = '<style>:host{display:block;color:var(--primary-text-color);background:var(--primary-background-color)}.page{max-width:1440px;margin:auto;padding:28px}.sensor-setting{display:flex;flex-direction:column;gap:8px;min-width:0}.sensor-live{display:flex;align-items:center;gap:9px;padding:10px;border:1px solid var(--divider-color);border-radius:10px;background:var(--secondary-background-color);font-size:12px}.sensor-live strong{margin-left:auto;white-space:nowrap}.sensor-live small{display:block;color:var(--secondary-text-color);margin-top:3px}.live-entity{min-width:0;overflow-wrap:anywhere}.live-dot{width:9px;height:9px;border-radius:50%;background:var(--disabled-text-color,#999);flex:none}.sensor-live.ok .live-dot{background:var(--success-color,#43a047)}.sensor-live.error .live-dot{background:var(--error-color,#db4437)}.settings-nav{display:flex;gap:8px;flex-wrap:wrap;margin:18px 0}.settings section{scroll-margin-top:20px}.settings .subsection{grid-template-columns:repeat(auto-fit,minmax(240px,1fr))}.settings .subsection h3{grid-column:1/-1}.settings .tariff-card{border:1px solid var(--divider-color);border-radius:14px;margin:12px 0;background:var(--secondary-background-color);overflow:hidden}.tariff-summary{display:flex;justify-content:space-between;align-items:center;gap:14px;padding:15px;cursor:pointer;list-style:none}.tariff-summary::-webkit-details-marker{display:none}.tariff-summary>span:first-child{min-width:0}.tariff-summary strong,.tariff-summary small{display:block;overflow-wrap:anywhere}.tariff-summary small{color:var(--secondary-text-color);font-size:12px;margin-top:5px}.summary-actions{display:flex;align-items:center;gap:10px;flex-shrink:0}.zone-state{font-size:12px;color:var(--success-color)}.tariff-card-body{padding:0 16px 16px}.tariff-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,190px),1fr));gap:14px}.current-tariff-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin:12px 0 20px}.current-tariff{border:1px solid var(--divider-color);border-radius:12px;padding:15px;background:var(--secondary-background-color);min-width:0}.tariff-direction{display:block;color:var(--secondary-text-color);font-size:12px}.current-tariff strong{display:block;margin:7px 0}.current-price{font-size:24px;font-weight:700}.current-tariff small{display:block;color:var(--secondary-text-color);line-height:1.5;margin-top:8px}.tariff-forecast{margin:22px 0;padding:16px;border:1px solid var(--divider-color);border-radius:14px;background:var(--secondary-background-color)}.forecast-heading,.forecast-lane-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap}.forecast-heading h3{margin:0 0 5px}.forecast-range,.forecast-lane-head span,.history-count{font-size:12px;color:var(--secondary-text-color)}.forecast-lane{margin-top:20px}.forecast-lane-head{align-items:center;margin-bottom:8px}.tariff-timeline{display:flex;width:100%;height:34px;overflow:hidden;border-radius:8px;background:var(--divider-color);gap:2px}.tariff-segment{height:100%;display:flex;align-items:center;justify-content:center;min-width:2px;overflow:hidden;color:#fff;font-size:11px;font-weight:700;white-space:nowrap}.tariff-segment.zone{background:var(--primary-color)}.tariff-segment.base{background:var(--success-color,#438a57)}.timeline-ticks{display:flex;justify-content:space-between;color:var(--secondary-text-color);font-size:10px;margin-top:5px}.forecast-entries{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:7px;margin-top:12px}.forecast-entry{display:grid;grid-template-columns:1fr auto;gap:3px 8px;padding:9px 10px;border:1px solid var(--divider-color);border-radius:9px;font-size:12px;min-width:0}.forecast-entry time{grid-column:1/-1;color:var(--secondary-text-color)}.forecast-entry strong{overflow-wrap:anywhere}.forecast-entry span{font-weight:700;white-space:nowrap}.price-history-section{border-top:1px solid var(--divider-color);margin-top:24px;padding-top:18px}.price-history-group{border:1px solid var(--divider-color);border-radius:12px;margin:9px 0;overflow:hidden}.price-history-group summary{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:13px 15px;cursor:pointer;list-style:none}.price-history-group summary::-webkit-details-marker{display:none}.price-history-group summary strong,.price-history-group summary small{display:block}.price-history-group summary small{margin-top:4px;color:var(--secondary-text-color);font-size:12px}.history-chevron{font-size:12px;color:var(--primary-color);white-space:nowrap}.price-history-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:9px;padding:0 12px 12px}.price-history-entry{padding:12px;border:1px solid var(--divider-color);border-radius:9px;min-width:0}.history-entry-main{display:flex;justify-content:space-between;gap:8px;align-items:center}.history-entry-main strong{overflow-wrap:anywhere}.history-direction{font-size:11px;color:var(--secondary-text-color)}.history-entry-price{font-size:20px;font-weight:700;margin:7px 0}.price-history-entry p{margin:4px 0;font-size:12px}.price-history-entry small{color:var(--secondary-text-color);font-size:11px;line-height:1.4}.tariff-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px}.weekday-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:16px 0}.weekday-row label,.toggle-field{display:flex;align-items:center;gap:6px}.weekday-row input,.toggle-field input{width:auto;min-height:auto}.danger{background:var(--error-color,#c62828);color:white}.small{padding:6px 10px}.settings-nav button.active{background:var(--primary-color);color:white}.settings [hidden]{display:none!important}.settings .plant-edit{display:flex;flex-direction:column;gap:12px}.settings .plant-head{display:flex;justify-content:space-between;align-items:center}.settings .field{display:flex;flex-direction:column;gap:7px}.settings input,.settings select{width:100%;min-height:40px;padding:8px;border:1px solid var(--divider-color);border-radius:9px;background:var(--secondary-background-color);color:var(--primary-text-color)}button{border:0;border-radius:9px;padding:10px 14px;background:var(--primary-color);color:var(--text-primary-color,#fff);font:inherit;cursor:pointer}.quiet{background:transparent;color:var(--primary-text-color);border:1px solid var(--divider-color)}.secondary{background:var(--secondary-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color)}.actions{display:flex;justify-content:space-between;gap:12px;margin-top:20px;align-items:center}.hint{color:var(--secondary-text-color);font-size:13px}.settings.panel{padding:22px;border:1px solid var(--divider-color);border-radius:16px;background:var(--ha-card-background,var(--card-background-color,var(--secondary-background-color)));box-shadow:var(--ha-card-box-shadow,none)}.section-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.section-head.compact{margin:22px 0 12px}.plant-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px}.plant-edit{padding:15px;border:1px solid var(--divider-color);border-radius:12px;background:var(--secondary-background-color)}.plant-head{margin-bottom:12px}.subsection{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px;border-top:1px solid var(--divider-color);margin-top:20px;padding-top:18px}.subsection h3{grid-column:1/-1}.field{display:flex;flex-direction:column;gap:7px;min-width:0;color:var(--secondary-text-color);font-size:13px}.field small{line-height:1.45;color:var(--secondary-text-color)}.actions{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:22px}.plant-edit input,.settings select{width:100%;min-height:40px;padding:8px 10px;border:1px solid var(--divider-color);border-radius:9px;background:var(--secondary-background-color);color:var(--primary-text-color)}.settings .hint{line-height:1.5}.settings #settings-price>.subsection{display:block}.settings #settings-price .field{margin:12px 0;max-width:650px}.settings #settings-price h3{margin-top:14px}.settings #settings-price .tariff-editor{margin-top:20px}.settings #settings-price .table-wrap{overflow-x:auto}.settings #settings-price table{width:100%;border-collapse:collapse}.settings #settings-price th,.settings #settings-price td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--divider-color);font-size:12px}.settings #settings-price th{color:var(--secondary-text-color)}.settings .empty{color:var(--secondary-text-color);font-size:13px}</style><main class="page">' +
        this._settingsMarkup() + '</main>';
      this.shadowRoot.querySelector("#theme-select")?.addEventListener("change", (event) => {
        this._config.theme = event.target.value;
        this._applySelectedTheme();
      });
      this.shadowRoot.querySelector("#close-settings")?.addEventListener("click", () => { this._settingsOpen = false; this._render(); });
      this.shadowRoot.querySelectorAll("[data-settings-jump]").forEach((button) => button.addEventListener("click", () => {
        this._settingsPage = button.dataset.settingsJump;
        ["settings-sensors", "settings-price", "settings-other"].forEach((id) => {
          const section = this.shadowRoot.querySelector("#" + id);
          if (section) section.hidden = id !== this._settingsPage;
        });
        this.shadowRoot.querySelectorAll("[data-settings-jump]").forEach((item) => item.classList.toggle("active", item.dataset.settingsJump === this._settingsPage));
      }));
      ["settings-sensors", "settings-price", "settings-other"].forEach((id) => {
        const section = this.shadowRoot.querySelector("#" + id);
        if (section) section.hidden = id !== (this._settingsPage || "settings-sensors");
      });

      this.shadowRoot.querySelectorAll("[data-settings-jump]").forEach((button) => button.addEventListener("click", () => this.shadowRoot.querySelector("#" + button.dataset.settingsJump)?.scrollIntoView({ behavior: "smooth", block: "start" })));
      this.shadowRoot.querySelector("#add-plant")?.addEventListener("click", () => {
        this._config.plants.push({ id: "pv-" + Date.now(), name: "PV-Anlage " + (this._config.plants.length + 1), power_entity: "", energy_entity: "" });
        this._render();
      });
      this.shadowRoot.querySelectorAll("[data-remove-plant]").forEach((button) => button.addEventListener("click", () => {
        this._config.plants.splice(Number(button.dataset.removePlant), 1); this._render();
      }));
      this.shadowRoot.querySelectorAll("[data-field]").forEach((field) => {
        if (field.tagName === "HA-ENTITY-PICKER") return;
        field.addEventListener(field.tagName === "INPUT" ? "input" : "change", () => this._setField(field.dataset.field, field.value));
      });
      this._wirePickers();
      if (!this._priceHistoryLoaded) { this._priceHistoryLoaded = true; this._loadPriceHistory(); }
      this.shadowRoot.querySelector("#add-tariff")?.addEventListener("click", () => {
        this._config.price.tariff_profiles.push({id: "tariff-" + Date.now(), name: "Neuer Tarif", direction: "import", price_eur_kwh: this._config.price.import_price, weekdays: [0,1,2,3,4], start_time: "22:00", end_time: "06:00", valid_from: "", valid_to: "", enabled: true});
        this._render();
      });
      this.shadowRoot.querySelectorAll("[data-remove-tariff]").forEach((button) => button.addEventListener("click", (event) => { event.preventDefault(); event.stopPropagation(); const index = Number(button.dataset.removeTariff); const profile = this._config.price.tariff_profiles[index]; if (!profile) return; if (!window.confirm("Tarifzone „" + profile.name + "“ wirklich entfernen? Diese Änderung ist erst nach dem Speichern dauerhaft.")) return; if (!window.confirm("Sicher? Tarifzone „" + profile.name + "“ wird gelöscht. Zum Abbrechen „Abbrechen“ wählen.")) return; this._config.price.tariff_profiles.splice(index, 1); this._render(); }));
      this.shadowRoot.querySelectorAll("[data-tariff][data-prop]").forEach((field) => field.addEventListener("change", () => {
        const profile = this._config.price.tariff_profiles[Number(field.dataset.tariff)];
        profile[field.dataset.prop] = field.type === "checkbox" ? field.checked : field.dataset.prop === "price_eur_kwh" ? Number(field.value) : field.value;
        this._saveMessage = "";
      }));
      this.shadowRoot.querySelectorAll("[data-tariff-day]").forEach((field) => field.addEventListener("change", () => {
        const profile = this._config.price.tariff_profiles[Number(field.dataset.tariff)];
        profile.weekdays = Array.from(this.shadowRoot.querySelectorAll('[data-tariff-day="' + field.dataset.tariff + '"]:checked')).map((item) => Number(item.value));
        this._saveMessage = "";
      }));
      this.shadowRoot.querySelector("#save-config")?.addEventListener("click", () => this._saveConfig());
      return;
    }
    const m = this._powerMetrics();
    const available = [m.pv, m.grid, m.battery, m.home, m.soc, m.pvEnergy].filter((x) => !x.missing).length;
    const plants = m.plantMetrics.map((p) => `<article class="plant-card"><div class="plant-title">☀ ${this._escape(p.name)}</div><div class="plant-values"><div><span>Leistung</span><strong>${p.power.missing ? this._escape(p.power.value) : this._format(p.power.value) + " W"}</strong></div><div><span>Energiezähler</span><strong>${p.energy.missing ? this._escape(p.energy.value) : this._format(p.energy.value) + " kWh"}</strong></div></div></article>`).join("");
    this.shadowRoot.innerHTML = `
      <style>
        :host{display:block;min-height:100%;color:var(--primary-text-color);background:var(--primary-background-color)}
        *{box-sizing:border-box}.page{max-width:1440px;margin:0 auto;padding:clamp(16px,3vw,34px)}
        .eyebrow{font-size:11px;letter-spacing:.13em;text-transform:uppercase;font-weight:700;color:var(--secondary-text-color)}
        h1{font-size:clamp(26px,3vw,36px);margin:5px 0 0;letter-spacing:-.03em}h2{font-size:19px;margin:4px 0 0}h3{font-size:15px;margin:0 0 12px}
        .hero,.section-head{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}
        .hero{margin-bottom:22px}.status,.hint{color:var(--secondary-text-color);font-size:13px}.status{border:1px solid var(--divider-color);border-radius:99px;padding:8px 13px}
        .dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--success-color,#43a047);margin-right:7px}
        .section-title{font-size:17px;margin:0 0 12px}.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:13px}
        .metric,.panel,.plant-card{border:var(--ha-card-border-width,1px) solid var(--ha-card-border-color,var(--divider-color));border-radius:var(--ha-card-border-radius,16px);background:var(--ha-card-background,var(--card-background-color,var(--secondary-background-color)));box-shadow:var(--ha-card-box-shadow,none)}
        .metric{padding:17px;min-width:0}.metric-top{display:flex;gap:8px;align-items:center;color:var(--secondary-text-color);font-size:13px}.icon{color:var(--primary-color);font-size:18px}
        .value{font-size:clamp(21px,2.2vw,29px);font-weight:650;margin-top:16px;overflow-wrap:anywhere}.value small{font-size:12px;color:var(--secondary-text-color);font-weight:500}.entity{font-size:11px;color:var(--secondary-text-color);margin-top:7px;overflow-wrap:anywhere}.muted .value{font-size:14px;color:var(--secondary-text-color);font-weight:500}
        .panel{padding:19px;margin-top:18px}.plants{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-top:12px}.plant-card{padding:15px}.plant-title{font-weight:650}.plant-values{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:14px}.plant-values span,.history-summary span{display:block;color:var(--secondary-text-color);font-size:12px}.plant-values strong{display:block;margin-top:5px;font-size:17px;overflow-wrap:anywhere}
        button{border:0;border-radius:10px;padding:10px 14px;background:var(--primary-color);color:var(--text-primary-color,#fff);font:inherit;font-weight:600;cursor:pointer}button.secondary{background:var(--secondary-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color)}button.quiet{background:transparent;color:var(--primary-text-color);border:1px solid var(--divider-color)}button.danger{background:transparent;color:var(--error-color,#c62828);border:1px solid var(--divider-color)}button.small{font-size:12px;padding:7px 10px}
        .toolbar{display:flex;gap:10px;flex-wrap:wrap;margin-top:17px}.settings .hint{line-height:1.5}.compact{margin:20px 0 10px}.plant-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px}.plant-edit{border:1px solid var(--divider-color);border-radius:12px;padding:14px;background:var(--secondary-background-color)}.plant-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}.subsection{border-top:1px solid var(--divider-color);margin-top:20px;padding-top:18px;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}.subsection h3{grid-column:1/-1}
        .field{display:flex;flex-direction:column;gap:6px;min-width:0;font-size:13px;color:var(--secondary-text-color)}input,select{width:100%;min-height:40px;border:1px solid var(--divider-color);border-radius:9px;padding:8px 10px;background:var(--input-fill-color,var(--primary-background-color));color:var(--primary-text-color);font:inherit}
        .actions{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-top:20px}#save-status{font-size:13px;color:var(--secondary-text-color)}.empty{color:var(--secondary-text-color);font-size:13px}
        .filters{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}.filters .field{min-width:190px}.history-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-bottom:14px}.history-summary article{padding:13px;border-radius:11px;background:var(--secondary-background-color)}.history-summary strong{display:block;font-size:20px;margin-top:5px}
        .table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:right;padding:10px;border-bottom:1px solid var(--divider-color);white-space:nowrap}th:first-child,td:first-child{text-align:left}th{color:var(--secondary-text-color);font-weight:600}
        .sensor-setting{display:flex;flex-direction:column;gap:8px;min-width:0}.sensor-live{display:flex;align-items:center;gap:9px;padding:10px;border:1px solid var(--divider-color);border-radius:10px;background:var(--secondary-background-color);font-size:12px}.sensor-live strong{margin-left:auto;white-space:nowrap}.sensor-live small{display:block;color:var(--secondary-text-color);margin-top:3px}.live-entity{min-width:0;overflow-wrap:anywhere}.live-dot{width:9px;height:9px;border-radius:50%;background:var(--disabled-text-color,#999);flex:none}.sensor-live.ok .live-dot{background:var(--success-color,#43a047)}.sensor-live.error .live-dot{background:var(--error-color,#db4437)}
        .stats-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:14px 0}.stats-summary article{padding:14px;border:1px solid var(--divider-color);border-radius:12px;background:var(--secondary-background-color);display:flex;flex-direction:column;gap:7px}.stats-summary article>span{font-size:12px;color:var(--secondary-text-color)}.stats-summary strong{font-size:22px}.stats-summary strong small{font-size:12px;color:var(--secondary-text-color)}.stats-summary em{font-size:11px;color:var(--secondary-text-color);font-style:normal;line-height:1.4}
        .chart-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}.chart-heading p{font-size:12px;color:var(--secondary-text-color);margin-top:6px;line-height:1.45}.chart-unit{font-size:12px;font-weight:700;padding:5px 9px;border-radius:7px;background:var(--secondary-background-color);white-space:nowrap}.chart-meta{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;color:var(--secondary-text-color);font-size:11px;margin:12px 0 5px}.chart-legend{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin-top:12px;padding-top:12px;border-top:1px solid var(--divider-color)}.legend-item{display:flex;align-items:flex-start;gap:9px;min-width:0}.legend-dot{width:11px;height:11px;border-radius:3px;flex:none;margin-top:3px}.legend-item span{display:flex;flex-direction:column;gap:3px;min-width:0}.legend-item strong{font-size:12px}.legend-item small{font-size:10px;color:var(--secondary-text-color);overflow-wrap:anywhere}.chart-hint{font-size:11px;color:var(--secondary-text-color);margin-top:10px}.donut-layout{display:flex;align-items:center;gap:24px;flex-wrap:wrap;margin-top:10px}.donut-chart{width:220px;max-width:100%;flex:none}.donut-total{font-size:21px;font-weight:700;fill:var(--primary-text-color)}.donut-unit{font-size:10px;fill:var(--secondary-text-color)}.donut-layout .chart-legend{flex:1;min-width:220px;border:0;padding:0;margin:0}
        .chart-empty,.chart-error{padding:18px;border:1px dashed var(--divider-color);border-radius:10px;color:var(--secondary-text-color);font-size:13px;line-height:1.5;margin-top:12px}.chart-error{color:var(--error-color,#c62828)}.chart-hint{line-height:1.45}

        @media(max-width:850px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:540px){.grid{grid-template-columns:1fr}.page{padding:14px}.history-summary{grid-template-columns:1fr}.plant-values{grid-template-columns:1fr 1fr}}
      </style>
      <main class="page">
        <header class="hero"><div><div class="eyebrow">Dein Energie-Dashboard</div><h1>${this._escape(this._config.display_name)}</h1></div><div class="status"><span class="dot"></span> Integration geladen · ${available}/6 Messwerte verfügbar</div></header>
        <section><h2 class="section-title">Energie in Echtzeit</h2><div class="grid">
          ${this._card(m.pv,"☀")}${this._card(m.grid,"↔")}${this._card(m.battery,"▣")}${this._card(m.home,"⌂")}
          ${this._card(m.soc,"%")}${this._card(m.pvEnergy,"▤")}
          ${this._card(this._sensor(this._config.grid.import_energy_entity,"Netzbezug","kWh"),"↓")}
          ${this._card(this._sensor(this._config.grid.export_energy_entity,"Netzeinspeisung","kWh"),"↑")}
        </div></section>
        <section class="panel tariff-dashboard"><div class="section-head"><div><div class="eyebrow">Preisübersicht</div><h2>Stromtarif aktuell &amp; Vorschau</h2></div><span class="hint">Nächste 48 Stunden</span></div>
          ${this._currentTariffMarkup()}${this._tariffForecastMarkup()}
        </section>
        <section class="panel"><div class="section-head"><div><div class="eyebrow">Erzeugung</div><h2>Meine PV-Anlagen</h2></div><span class="hint">${this._config.plants.length} Anlage(n)</span></div>
          <div class="plants">${plants || '<p class="empty">Noch keine PV-Anlage konfiguriert.</p>'}</div>
        </section>
        <div class="toolbar"><button id="configure-button" type="button">Sensoren verwalten / ergänzen</button><button id="history-button" class="secondary" type="button">${this._dataVisible ? "Historie ausblenden" : "Historie anzeigen"}</button><button id="backup-button" class="secondary" type="button">Excel-Backup herunterladen</button></div>
        ${this._settingsMarkup()}
        ${this._historyMarkup()}
        <section class="panel"><h2>Grundversion – nur Monitoring</h2><p class="hint">Die Integration liest Sensorwerte aus Home Assistant und berechnet den Hausverbrauch aus PV, Netz und Speicher. Es werden keine Geräte geschaltet und keine Ladevorgänge gestartet.</p></section>
        <p class="hint" id="global-status"></p>
      </main>`;
    this.shadowRoot.querySelector("#configure-button")?.addEventListener("click", () => {
      this._settingsOpen = true; this._render();
    });
    this.shadowRoot.querySelector("#close-settings")?.addEventListener("click", () => {
      this._settingsOpen = false; this._render();
    });
    this.shadowRoot.querySelector("#add-plant")?.addEventListener("click", () => {
      const id = `pv-${Date.now()}`;
      this._config.plants.push({ id, name: `PV-Anlage ${this._config.plants.length + 1}`, power_entity: "", energy_entity: "" });
      this._render();
    });
    this.shadowRoot.querySelectorAll("[data-remove-plant]").forEach((button) => button.addEventListener("click", () => {
      this._config.plants.splice(Number(button.dataset.removePlant), 1); this._render();
    }));
    this.shadowRoot.querySelectorAll("[data-field]").forEach((field) => {
      if (field.tagName === "HA-ENTITY-PICKER") {
        field.addEventListener("value-changed", (event) => this._setField(field.dataset.field, event.detail?.value || ""));
      } else {
        const inputEvent = field.tagName === "INPUT" ? "input" : "change";
        field.addEventListener(inputEvent, () => this._setField(field.dataset.field, field.value));
      }
    });
    this.shadowRoot.querySelector("#save-config")?.addEventListener("click", () => this._saveConfig());
    this.shadowRoot.querySelector("#history-button")?.addEventListener("click", async () => {
      this._dataVisible = !this._dataVisible;
      if (this._dataVisible) {
        if (!this._storedPayload) await this._loadStoredData();
        await this._loadStatistics();
      }
      this._render();
    });
    this.shadowRoot.querySelector("#period-select")?.addEventListener("change", async (event) => {
      this._config.period = event.target.value;
      await this._saveConfig(true);
      await this._loadStatistics();
      this._render();
    });
    this.shadowRoot.querySelector("#history-date")?.addEventListener("change", async (event) => {
      this._historyDate = event.target.value;
      await this._loadStatistics();
      this._render();
    });
    this.shadowRoot.querySelector("#custom-start")?.addEventListener("change", async (event) => {
      this._customStart = event.target.value;
      await this._loadStatistics();
      this._render();
    });
    this.shadowRoot.querySelector("#custom-end")?.addEventListener("change", async (event) => {
      this._customEnd = event.target.value;
      await this._loadStatistics();
      this._render();
    });
    this.shadowRoot.querySelector("#backup-button")?.addEventListener("click", () => this._downloadBackup());
  }


  _statisticsRange() {
    const period = this._config.period;
    let start, end;
    if (period === "custom") {
      start = new Date(this._customStart + "T00:00:00");
      end = new Date(this._customEnd + "T00:00:00");
      end.setDate(end.getDate() + 1);
    } else if (period === "month") {
      const parts = this._historyDate.split("-").map(Number);
      start = new Date(parts[0], parts[1] - 1, 1);
      end = new Date(parts[0], parts[1], 1);
    } else if (period === "year") {
      const year = Number(this._historyDate.slice(0, 4));
      start = new Date(year, 0, 1);
      end = new Date(year + 1, 0, 1);
    } else {
      start = new Date(this._historyDate + "T00:00:00");
      end = new Date(start);
      end.setDate(end.getDate() + 1);
    }
    return { start, end };
  }

  async _loadStatistics() {
    if (!this._hass?.callWS || !this._config) return;
    const requestId = ++this._statisticsRequestId;
    const energyIds = [...this._config.plants.map((p) => p.energy_entity), this._config.grid.import_energy_entity, this._config.grid.export_energy_entity].filter(Boolean);
    const powerIds = [...this._config.plants.map((p) => p.power_entity), this._config.grid.power_entity, this._config.battery.power_entity].filter(Boolean);
    if (!energyIds.length && !powerIds.length) {
      this._statisticsPayload = { energy: {}, power: {}, error: "Bitte zuerst Sensoren zuordnen." };
      this._statisticsLoading = false;
      return;
    }
    this._statisticsLoading = true;
    this._render();
    try {
      const range = this._statisticsRange();
      const start = range.start, end = range.end;
      if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime()) || end <= start) throw new Error("Der ausgewählte Zeitraum ist ungültig.");
      const days = (end - start) / 86400000;
      const energyPeriod = this._config.period === "day" ? "hour" : this._config.period === "month" ? "day" : this._config.period === "year" ? "month" : days <= 7 ? "hour" : days <= 100 ? "day" : "month";
      const recentWindow = end.getTime() >= Date.now() - 7 * 86400000;
      const powerPeriod = days <= 7 && recentWindow ? "5minute" : days <= 31 ? "hour" : "day";
      const energyPromise = energyIds.length ? this._hass.callWS({
        type: "recorder/statistics_during_period", start_time: start.toISOString(), end_time: end.toISOString(),
        statistic_ids: [...new Set(energyIds)], period: energyPeriod, types: ["change"]
      }) : Promise.resolve({});
      const powerPromise = powerIds.length ? this._hass.callWS({
        type: "recorder/statistics_during_period", start_time: start.toISOString(), end_time: end.toISOString(),
        statistic_ids: [...new Set(powerIds)], period: powerPeriod, types: ["mean"]
      }) : Promise.resolve({});
      const results = await Promise.all([energyPromise, powerPromise]);
      if (requestId === this._statisticsRequestId) {
        this._statisticsPayload = { energy: results[0], power: results[1], error: "" };
      }
    } catch (error) {
      if (requestId === this._statisticsRequestId) {
        this._statisticsPayload = { energy: {}, power: {}, error: error.message || "Statistiken konnten nicht geladen werden." };
      }
    } finally {
      if (requestId === this._statisticsRequestId) {
        this._statisticsLoading = false;
        this._render();
      }
    }
  }

  _rangeLabel() {
    const period = this._config.period;
    let start, end;
    if (period === "custom") {
      start = new Date(this._customStart + "T00:00:00");
      end = new Date(this._customEnd + "T00:00:00");
      end.setDate(end.getDate() + 1);
    } else if (period === "month") {
      const parts = this._historyDate.split("-").map(Number);
      start = new Date(parts[0], parts[1] - 1, 1);
      end = new Date(parts[0], parts[1], 1);
    } else if (period === "year") {
      const year = Number(this._historyDate.slice(0, 4));
      start = new Date(year, 0, 1);
      end = new Date(year + 1, 0, 1);
    } else {
      start = new Date(this._historyDate + "T00:00:00");
      end = new Date(start);
      end.setDate(end.getDate() + 1);
    }
    const last = new Date(end.getTime() - 1);
    const fmt = (date) => date.toLocaleDateString("de-AT", { day: "2-digit", month: "2-digit", year: "numeric" });
    return fmt(start) + " – " + fmt(last);
  }

  _timestamp(value) {
    if (typeof value === "number") return value < 1000000000000 ? value * 1000 : value;
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) ? parsed : NaN;
  }

  _seriesTotals(sourceMap, series, key) {
    return series.map((item) => ({
      ...item,
      total: (sourceMap?.[item.entity] || []).reduce((sum, row) => {
        const value = Number(row[key]);
        return sum + (Number.isFinite(value) ? value : 0);
      }, 0)
    }));
  }

  _chartMarkup(title, description, sourceMap, series, valueKey, unit, kind, rangeLabel) {
    const merged = new Map();
    for (const item of series) {
      for (const row of sourceMap?.[item.entity] || []) {
        const value = Number(row[valueKey]);
        const start = this._timestamp(row.start);
        if (!Number.isFinite(value) || !Number.isFinite(start)) continue;
        if (!merged.has(start)) merged.set(start, { start, values: {} });
        merged.get(start).values[item.entity] = value;
      }
    }
    const points = [...merged.values()].sort((a, b) => a.start - b.start);
    const heading = '<div class="chart-heading"><div><h3>' + this._escape(title) + '</h3><p>' + this._escape(description) + '</p></div><span class="chart-unit">' + unit + '</span></div>';
    if (!points.length) return '<section class="chart-panel">' + heading + '<div class="chart-meta">' + this._escape(rangeLabel) + '</div><div class="chart-empty">Für diesen Zeitraum liegen keine passenden Home-Assistant-Statistiken vor. Prüfe unter Entwicklerwerkzeuge → Statistik, ob die Sensoren Langzeitstatistiken liefern.</div></section>';
    const width = 900, height = 270, left = 58, right = 18, top = 18, bottom = 42;
    const plotW = width - left - right, plotH = height - top - bottom;
    const values = points.flatMap((point) => series.map((item) => point.values[item.entity]).filter(Number.isFinite));
    const min = kind === "bar" ? 0 : Math.min(0, ...values);
    const max = Math.max(1, ...values);
    const y = (value) => top + (max - value) / (max - min || 1) * plotH;
    const x = (index) => left + (points.length <= 1 ? plotW / 2 : index * plotW / (points.length - 1));
    const colors = ["var(--energy-solar-color,var(--success-color,#43a047))", "var(--energy-grid-consumption-color,var(--warning-color,#d99b20))", "var(--energy-grid-return-color,var(--info-color,#3985c6))", "var(--primary-color)", "var(--accent-color,#9c6ade)"];
    let svg = "";
    for (let i = 0; i < 5; i++) {
      const value = max - (max - min) * i / 4, yy = top + plotH * i / 4;
      svg += '<line x1="' + left + '" y1="' + yy + '" x2="' + (width - right) + '" y2="' + yy + '" stroke="var(--divider-color)"/><text x="' + (left - 8) + '" y="' + (yy + 4) + '" text-anchor="end" fill="var(--secondary-text-color)" font-size="11">' + this._format(value) + '</text>';
    }
    if (kind === "bar") {
      const group = plotW / points.length;
      const barWidth = Math.max(2, Math.min(20, group * .72 / Math.max(1, series.length)));
      points.forEach((point, index) => series.forEach((item, seriesIndex) => {
        const value = point.values[item.entity];
        if (!Number.isFinite(value)) return;
        const bx = x(index) - group * .36 + seriesIndex * barWidth, by = y(Math.max(0, value));
        const stamp = new Date(point.start).toLocaleString("de-AT");
        svg += '<rect x="' + bx + '" y="' + by + '" width="' + (barWidth - 1) + '" height="' + Math.max(1, top + plotH - by) + '" rx="2" fill="' + colors[seriesIndex % colors.length] + '"><title>' + this._escape(item.label) + ' · ' + stamp + ': ' + this._format(value, 3) + ' ' + unit + '</title></rect>';
      }));
    } else {
      series.forEach((item, seriesIndex) => {
        let coords = "", markers = "";
        points.forEach((point, index) => {
          const value = point.values[item.entity];
          if (!Number.isFinite(value)) return;
          const px = x(index), py = y(value);
          coords += px + "," + py + " ";
          const stamp = new Date(point.start).toLocaleString("de-AT");
          markers += '<circle cx="' + px + '" cy="' + py + '" r="4" fill="' + colors[seriesIndex % colors.length] + '" stroke="var(--card-background-color,var(--primary-background-color))" stroke-width="1.5"><title>' + this._escape(item.label) + ' · ' + stamp + ': ' + this._format(value, 2) + ' ' + unit + '</title></circle>';
        });
        svg += '<polyline points="' + coords.trim() + '" fill="none" stroke="' + colors[seriesIndex % colors.length] + '" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round"/>' + markers;
      });
    }
    const indexes = [...new Set([0, Math.floor((points.length - 1) / 2), points.length - 1])];
    for (const index of indexes) {
      const date = new Date(points[index].start);
      const label = date.toLocaleString("de-AT", kind === "line" ? { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" } : { day: "2-digit", month: "2-digit" });
      svg += '<text x="' + x(index) + '" y="' + (height - 10) + '" text-anchor="middle" fill="var(--secondary-text-color)" font-size="11">' + this._escape(label) + '</text>';
    }
    const legend = series.map((item, index) => {
      const values = (sourceMap?.[item.entity] || []).map((row) => Number(row[valueKey])).filter(Number.isFinite);
      const total = values.length ? values.reduce((sum, value) => sum + value, 0) : 0;
      const shown = valueKey === "mean" && values.length ? total / values.length : total;
      const label = valueKey === "mean" ? "Durchschnitt" : "Summe im Zeitraum";
      return '<div class="legend-item"><i class="legend-dot" style="background:' + colors[index % colors.length] + '"></i><span><strong>' + this._escape(item.label) + '</strong><small>' + this._escape(item.entity) + ' · Zeitraum: ' + this._escape(rangeLabel) + ' · ' + label + ': ' + this._format(shown, 2) + ' ' + unit + '</small></span></div>';
    }).join("");
    return '<section class="chart-panel">' + heading + '<div class="chart-meta"><span>Zeitraum: ' + this._escape(rangeLabel) + '</span><span>' + points.length + ' Messpunkte · lokale Zeit</span></div><div class="chart-wrap"><svg class="energy-chart" viewBox="0 0 ' + width + ' ' + height + '" role="img" aria-label="' + this._escape(title) + '">' + svg + '</svg></div><div class="chart-legend">' + legend + '</div><p class="chart-hint">Mauszeiger über einen Balken oder Messpunkt bewegen, um den exakten Wert mit Datum und Uhrzeit zu sehen.</p></section>';
  }

  _donutMarkup(series, rangeLabel) {
    const valid = series.filter((item) => Number.isFinite(item.value) && item.value > 0);
    const total = valid.reduce((sum, item) => sum + item.value, 0);
    const heading = '<div class="chart-heading"><div><h3>Energieflüsse im Überblick</h3><p>Verteilung der erfassten Energiezähler im ausgewählten Zeitraum.</p></div><span class="chart-unit">kWh</span></div>';
    if (!total) return '<section class="chart-panel">' + heading + '<div class="chart-meta">' + this._escape(rangeLabel) + '</div><div class="chart-empty">Für diesen Zeitraum liegen keine positiven Energiezähleränderungen vor.</div></section>';
    const colors = ["var(--energy-solar-color,var(--success-color,#43a047))", "var(--energy-grid-consumption-color,var(--warning-color,#d99b20))", "var(--energy-grid-return-color,var(--info-color,#3985c6))"];
    const radius = 72, circumference = 2 * Math.PI * radius;
    let offset = 0;
    const arcs = valid.map((item, index) => {
      const length = item.value / total * circumference;
      const arc = '<circle cx="100" cy="100" r="' + radius + '" fill="none" stroke="' + colors[index % colors.length] + '" stroke-width="24" stroke-dasharray="' + length + ' ' + (circumference - length) + '" stroke-dashoffset="' + (-offset) + '" transform="rotate(-90 100 100)"><title>' + this._escape(item.label) + ': ' + this._format(item.value, 2) + ' kWh (' + this._format(item.value / total * 100, 1) + ' %)</title></circle>';
      offset += length;
      return arc;
    }).join("");
    const legend = valid.map((item, index) => '<div class="legend-item"><i class="legend-dot" style="background:' + colors[index % colors.length] + '"></i><span><strong>' + this._escape(item.label) + '</strong><small>' + this._format(item.value, 2) + ' kWh · ' + this._format(item.value / total * 100, 1) + ' %</small></span></div>').join("");
    return '<section class="chart-panel">' + heading + '<div class="chart-meta">Zeitraum: ' + this._escape(rangeLabel) + '</div><div class="donut-layout"><svg viewBox="0 0 200 200" class="donut-chart" role="img" aria-label="Energieflüsse">' + arcs + '<text x="100" y="96" text-anchor="middle" class="donut-total">' + this._format(total, 1) + '</text><text x="100" y="116" text-anchor="middle" class="donut-unit">kWh gesamt</text></svg><div class="chart-legend">' + legend + '</div></div><p class="chart-hint">Die Grafik zeigt die Summe der erfassten Zähleränderungen, nicht den Hausverbrauch.</p></section>';
  }

  _statisticsChartsMarkup() {
    if (this._statisticsLoading) return '<div class="chart-empty">Home-Assistant-Statistiken werden geladen …</div>';
    const data = this._statisticsPayload;
    if (!data) return '<div class="chart-empty">Statistiken werden beim Öffnen der Historie geladen.</div>';
    if (data.error) return '<p class="chart-error">' + this._escape(data.error) + '</p>';
    const energy = [
      ...this._config.plants.filter((p) => p.energy_entity).map((p) => ({ entity: p.energy_entity, label: p.name })),
      ...(this._config.grid.import_energy_entity ? [{ entity: this._config.grid.import_energy_entity, label: "Netzbezug" }] : []),
      ...(this._config.grid.export_energy_entity ? [{ entity: this._config.grid.export_energy_entity, label: "Netzeinspeisung" }] : [])
    ];
    const power = [
      ...this._config.plants.filter((p) => p.power_entity).map((p) => ({ entity: p.power_entity, label: p.name + " · PV-Leistung" })),
      ...(this._config.grid.power_entity ? [{ entity: this._config.grid.power_entity, label: "Netzleistung" }] : []),
      ...(this._config.battery.power_entity ? [{ entity: this._config.battery.power_entity, label: "Speicherleistung" }] : [])
    ];
    const range = this._rangeLabel();
    const totals = this._seriesTotals(data.energy, energy, "change");
    const pv = totals.filter((item) => this._config.plants.some((plant) => plant.energy_entity === item.entity)).reduce((sum, item) => sum + Math.max(0, item.total), 0);
    const imported = Math.max(0, totals.find((item) => item.entity === this._config.grid.import_energy_entity)?.total || 0);
    const exported = Math.max(0, totals.find((item) => item.entity === this._config.grid.export_energy_entity)?.total || 0);
    const ownUse = Math.max(0, pv - exported);
    const ownUseRate = pv > 0 ? ownUse / pv * 100 : null;
    const estimatedLoad = ownUse + imported;
    const solarCoverage = estimatedLoad > 0 ? ownUse / estimatedLoad * 100 : null;
    const summary = '<div class="stats-summary">' +
      '<article><span>☀ PV-Erzeugung</span><strong>' + this._format(pv, 2) + ' <small>kWh</small></strong><em>Summe der PV-Energiezähler</em></article>' +
      '<article><span>↙ Netzbezug</span><strong>' + this._format(imported, 2) + ' <small>kWh</small></strong><em>Bezug aus dem öffentlichen Netz</em></article>' +
      '<article><span>↗ Netzeinspeisung</span><strong>' + this._format(exported, 2) + ' <small>kWh</small></strong><em>Abgabe an das öffentliche Netz</em></article>' +
      '<article><span>⌂ PV-Eigenverbrauchsanteil</span><strong>' + this._format(ownUseRate, 1) + ' <small>' + (ownUseRate == null ? "" : "%") + '</small></strong><em>Anteil der PV-Erzeugung, der nicht eingespeist wurde</em></article>' +
      '<article><span>⚡ Rechnerischer Solar-Anteil</span><strong>' + this._format(solarCoverage, 1) + ' <small>' + (solarCoverage == null ? "" : "%") + '</small></strong><em>Näherung aus PV-Eigenverbrauch und Netzbezug</em></article></div>';
    const energyChart = energy.length ? this._chartMarkup("Energieverlauf", "Zeigt die Energieänderung je Zeitabschnitt. Die Balkenhöhe entspricht der in diesem Abschnitt erfassten Energiemenge.", data.energy, energy, "change", "kWh", "bar", range) : "";
    const powerChart = power.length ? this._chartMarkup("Leistungsverlauf", "Zeigt die mittlere Leistung der ausgewählten Sensoren. So lassen sich Erzeugungs- und Netzlastspitzen im Verlauf erkennen.", data.power, power, "mean", "W", "line", range) : "";
    const donut = this._donutMarkup([{ label: "PV-Erzeugung", value: pv }, { label: "Netzbezug", value: imported }, { label: "Netzeinspeisung", value: exported }], range);
    return summary + energyChart + powerChart + donut;
  }

  _setField(path, value) {
    const parts = path.split(".");
    let target = this._config;
    for (const part of parts.slice(0, -1)) target = /^\d+$/.test(part) ? target[Number(part)] : target[part];
    target[parts[parts.length - 1]] = value;
    this._saveMessage = "";
  }

  async _saveConfig(silent = false) {
    const status = this.shadowRoot.querySelector("#save-status") || this.shadowRoot.querySelector("#global-status");
    if (status) status.textContent = "Speichere …";
    try {
      const payload = JSON.parse(JSON.stringify(this._config));
      delete payload.price.tariff_profiles_json;
      delete payload.price.monthly_fee;
      const response = await this._api("/api/ha_energy_manager/config", {
        method: "POST", body: JSON.stringify(payload)
      });
      const result = await response.json();
      this._config = this._normalizeConfig(result.config);
      this._saveMessage = silent ? "" : "Einstellungen gespeichert.";
      this._loadError = "";
      if (!silent) this._settingsOpen = true;
      if (this._dataVisible && !silent) {
        this._statisticsPayload = null;
        await this._loadStatistics();
      }
      this._render();
    } catch (error) {
      if (status) status.textContent = error.message || "Speichern fehlgeschlagen.";
    }
  }

  async _loadStoredData() {
    try {
      const response = await this._api("/api/ha_energy_manager/data");
      this._storedPayload = await response.json();
    } catch (error) {
      this._loadError = error.message;
    }
  }

  async _downloadBackup() {
    try {
      const response = await this._api("/api/ha_energy_manager/export");
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url; link.download = "ha-energy-manager-backup.xlsx"; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      const status = this.shadowRoot.querySelector("#global-status");
      if (status) status.textContent = error.message;
    }
  }
}

if (!customElements.get("ha-energy-manager-panel")) {
  customElements.define("ha-energy-manager-panel", HaEnergyManagerPanel);
}
