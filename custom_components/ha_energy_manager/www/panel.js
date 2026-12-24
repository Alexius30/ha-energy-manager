/* HA Energy Manager — shared shell and view controller */
import {styles} from "./styles.mjs?v=0.9.8b8";
import {pages, settingsPages, navigation, heading, section, metric, icon, formatPrice, dateTime} from "./ui.mjs?v=0.9.8b8";
import {tariffMetrics, tariffForecastMarkup, wireTimelines} from "./timeline.mjs?v=0.9.8b8";
import {deviceMatches} from "./ev-discovery.mjs?v=0.9.8b8";
import {deviceButton, selectedDevices, scopeEntities, reviewMarkup} from "./device-picker.mjs?v=0.9.8b8";
import {normalizeEV, createDevice, matchingEntities, readEV, readingText, evSettingsMarkup, evLiveMarkup} from "./charging.mjs?v=0.9.8b8";
import {requestAPI, clearAuthBlock, authBlocked} from "./api-client.mjs?v=0.9.8b8";
import {flowMarkup,gaugeMarkup,balanceMarkup} from "./charts.mjs?v=0.9.8b8";
import {mountRules} from "./rules.mjs?v=0.9.8b8";
class HaEnergyManagerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._panel = null;
    this._config = null;
    this._evFields = {};
    this._evSnapshot=null;
    this._evSignature=null;
    this._evRequest=null;
    this._profiles = {};
    this._registry = null;
    this._registryRequest = null;
    this._scopeAll = new Set();
    this._excludedEntities = [];
    this._storedPayload = null;
    this._page = "overview";
    this._settingsPage = "sensors";
    this._draft = null;
    this._forecast = null;
    this._forecastRequest = 0;
    this._priceHistoryFilter = "all";
    this._priceHistoryPage = 1;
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
    this._beforeUnload=e=>{if(this._dirty){e.preventDefault();e.returnValue="";}};
  }

  connectedCallback() {
    this._resetReadScope();
    window.addEventListener("beforeunload",this._beforeUnload);
    if (!this._clockTimer) this._clockTimer = setInterval(() => {
      if (this.isConnected && !document.hidden && !authBlocked() && this._config && this._showsTariffs()) this._loadForecast();
    }, 60000);
  }

  disconnectedCallback() {
    this._readScope?.abort();
    window.removeEventListener("beforeunload",this._beforeUnload);
    if (this._clockTimer) clearInterval(this._clockTimer);
    this._clockTimer = null;
    clearTimeout(this._evTimer); this._evTimer=null;
  }

  set hass(value) {
    const previous = this._hass;
    this._hass = value;
    if (!this._loading && !this._config && !this._loadAttempted) this._loadInitial();
    if (!this._config) { if (!this.shadowRoot.querySelector(".page")) this._render(); return; }
    if (previous?.themes !== value?.themes || previous?.themes?.darkMode !== value?.themes?.darkMode) this._applySelectedTheme();
    if (!this.shadowRoot.querySelector("#view")) { this._render(); return; }
    if (this._page === "overview") this._updateLiveOverview();
    if (this._page === "settings") {this._updateSensorReadings();this._updateEVReadings(previous);}
    if (this._page === "charging") this._updateCharging();
    const priceId=this._config.price.source==="ha_entity"?this._config.price.price_entity:null;
    if(this.isConnected && this._showsTariffs() && !document.hidden && !authBlocked() && priceId && previous?.states?.[priceId]?.state!==value?.states?.[priceId]?.state &&
        !this._forecastError && Date.now()-(this._forecastLoadedAt||0)>10000) this._loadForecast(true);
  }

  set panel(value) {
    this._panel = value;
    if (!this.shadowRoot.querySelector("#view")) this._render();
  }

  _escape(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
  }

  async _api(path, options = {}) {
    // Writes must receive their result even if the user leaves a page.
    const read=!options.method||options.method.toUpperCase()==="GET";
    const opts=read&&this._readScope?{...options,signal:this._readScope.signal}:options;
    try{return await requestAPI(()=>this._hass,path,opts);}
    catch(error){
      if(error.authBlocked){
        clearTimeout(this._evTimer); this._evTimer=null;
        const status=this.shadowRoot.querySelector("#global-status");
        if(status){status.textContent=error.message;const button=document.createElement("button");button.textContent="Nach HA-Neuanmeldung erneut verbinden";button.className="secondary";button.dataset.authRetry="";status.append(button);}
      }
      throw error;
    }
  }

  _resetReadScope(){
    this._readScope?.abort();
    this._readScope=new AbortController();
  }

  async _retryAuth(){
    if(!window.confirm("Erst nach erneuter erfolgreicher HA-Anmeldung erneut verbinden?"))return;
    clearAuthBlock();
    this._resetReadScope();
    if(!this._config){await this._loadInitial();return;}
    try{await this._api("/api/ha_energy_manager/config");this._forecastError="";this._evSignature=null;this._evRetryAfter=0;this._showSaveStatus("HA-Verbindung wiederhergestellt.");this._render();this._loadForecast();}
    catch(error){if(!error.authBlocked)this._showSaveStatus(error.message);}
  }

  async _loadInitial() {
    if (this._loading || !this._hass) return;
    this._loading = true;
    try {
      this._loadAttempted = true;
      const configResponse = await this._api("/api/ha_energy_manager/config");
      const configPayload = await configResponse.json();
      this._evFields = configPayload.ev_fields || {};
      this._profiles = configPayload.device_profiles || this._evFields;
      this._excludedEntities = configPayload.excluded_entities || [];
      this._config = this._normalizeConfig(configPayload.config || {});
      this._restoreDraft();
      this._render();
      this._loadForecast();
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
      ev: normalizeEV(config.ev,this._evFields),
      display_name: config.display_name || "HA Energy Manager",
      plants: Array.isArray(config.plants) ? config.plants.map((plant, index) => ({
        id: plant.id || `pv-${index + 1}`,
        ha_device_ids: selectedDevices(plant),
        name: plant.name || `PV-Anlage ${index + 1}`,
        power_entity: plant.power_entity || "",
        energy_entity: plant.energy_entity || ""
      })) : [],
      grid: {
        ha_device_ids: selectedDevices(config.grid),
        power_entity: config.grid?.power_entity || "",
        import_energy_entity: config.grid?.import_energy_entity || "",
        export_energy_entity: config.grid?.export_energy_entity || "",
        power_sign: config.grid?.power_sign || "import_positive"
      },
      battery: {
        ha_device_ids: selectedDevices(config.battery),
        power_entity: config.battery?.power_entity || "",
        soc_entity: config.battery?.soc_entity || "",
        power_sign: config.battery?.power_sign || "discharge_positive"
      },
      theme: config.theme === "ha" ? "default" : (config.theme || "default"),
      period: config.period || "day",
      price: { ...(config.price?.ha_device_ids?{ha_device_ids:config.price.ha_device_ids}:{}), source: config.price?.source || "manual", import_price: Number(config.price?.import_price ?? 0), feedin_price: Number(config.price?.feedin_price ?? 0), price_entity: config.price?.price_entity || "", tariff_profiles: Array.isArray(config.price?.tariff_profiles) ? config.price.tariff_profiles.map((p, i) => ({ id: p.id || "tariff-" + (i + 1), name: p.name || "Tarif " + (i + 1), direction: p.direction || "import", price_eur_kwh: Number(p.price_eur_kwh ?? 0), weekdays: Array.isArray(p.weekdays) ? p.weekdays : [0,1,2,3,4,5,6], start_time: p.start_time || "00:00", end_time: p.end_time || "23:59", valid_from: p.valid_from || "", valid_to: p.valid_to || "", effective_at: p.effective_at || null, effective_to: p.effective_to || null, enabled: p.enabled !== false })) : [], tariff_profiles_json: JSON.stringify(config.price?.tariff_profiles || [], null, 2) }
    };
  }


  _availableThemes() {
    const themes = this._hass?.themes?.themes || {};
    return Object.keys(themes).sort((a, b) => a.localeCompare(b, "de"));
  }

  _themeSelectorMarkup() {
    const names = this._availableThemes();
    const selected = this._draft?.theme || this._config.theme;
    const options = ['<option value="default"'+(selected==="default"?" selected":"")+'>Standarddesign (unabhängig vom HA-Theme)</option>']
      .concat(names.map((name) => '<option value="' + this._escape(name) + '"' +
        (selected === name ? ' selected' : '') + '>' + this._escape(name) + '</option>'));
    if (selected !== "default" && !names.includes(selected)) {
      options.push('<option value="' + this._escape(selected) + '" selected>' + this._escape(selected) + ' (nicht verfügbar)</option>');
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
    const selected = this._page === "settings" ? this._draft?.theme || this._config.theme : this._config.theme;
    if (!selected || selected === "default") {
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
      theme = resolveTheme(selected);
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
    this.shadowRoot.querySelectorAll("ha-entity-picker:not([data-ev-binding])").forEach((picker) => {
      picker.hass = this._hass;
      picker.disabled = this._busy;
      picker.includeDomains = ["sensor"];
      picker.includeUnitOfMeasurement = [picker.dataset.unit];
      // Explicit include list also protects older native pickers without unit filters.
      picker.includeEntities = this._scoped(picker.dataset.field,this._unitEntities(picker.dataset.unit),this._getField(this._draft,picker.dataset.field));
      picker.value = picker.getAttribute("value") || "";
      picker.addEventListener("value-changed", (event) => {
        if(this._busy)return;
        const value = event.detail?.value || "";
        if (value && !this._scoped(picker.dataset.field,this._unitEntities(picker.dataset.unit),this._getField(this._draft,picker.dataset.field)).includes(value)) {
          picker.value = this._getField(this._draft, picker.dataset.field) || "";
          this._showSaveStatus("Bitte einen Sensor mit der Einheit " + picker.dataset.unit + " auswählen.");
          return;
        }
        if (value === this._getField(this._draft, picker.dataset.field)) return;
        this._setField(picker.dataset.field, value);
        this._updateSensorReadings();
      });
    });
  }

  _unitEntities(unit) {
    return Object.entries(this._hass?.states || {}).filter(([id,state]) =>
      id.startsWith("sensor.") && !this._excludedEntities.includes(id) && state.attributes?.unit_of_measurement === unit).map(([id])=>id);
  }

  _getField(obj, path) { return path.split(".").reduce((v,k)=>v?.[k], obj); }

  _updateSensorReadings() {
    if (!this._draft) return;
    this.shadowRoot.querySelectorAll("ha-entity-picker:not([data-ev-binding])").forEach(picker=>{
      picker.hass = this._hass;
      const ids=this._scoped(picker.dataset.field,this._unitEntities(picker.dataset.unit),this._getField(this._draft,picker.dataset.field));
      if(JSON.stringify(picker.includeEntities)!==JSON.stringify(ids))picker.includeEntities=ids;
      const reading = this._sensor(this._getField(this._draft,picker.dataset.field), "", picker.dataset.unit);
      const live = picker.closest(".sensor-setting")?.querySelector(".sensor-live");
      if (!live) return;
      const markup = this._sensorLive(reading);
      if (live._lastMarkup !== markup) {live.innerHTML = markup;live._lastMarkup=markup;}
      live.className = "sensor-live " + reading.status;
    });
  }

  _sensorLive(reading) {
    const current = typeof reading.value === "number" ? this._format(reading.value) + " " + reading.unit : reading.value;
    const status = reading.status === "ok" ? "Verfügbar" : reading.status === "empty" ? "Nicht ausgewählt" : "Prüfen";
    return '<span class="live-dot"></span><span class="live-entity">' + this._escape(reading.entity || "Kein Sensor ausgewählt") + '<small>' + status + '</small></span><strong>' + this._escape(current) + '</strong>';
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

  _format(value, digits = 1) {
    return Number.isFinite(value) ? new Intl.NumberFormat("de-AT", { maximumFractionDigits: digits }).format(value) : "–";
  }

  _card(item, glyph, tone = "") {
    return metric({label:item.label,value:typeof item.value==="number"?this._format(item.value):item.value,
      unit:item.missing?"":item.unit,detail:item.entity,tone,glyph,missing:item.missing});
  }

  _field(label, field, unit, selected) {
    const reading = this._sensor(selected,label,unit);
    return '<div class="sensor-setting"><div class="field"><span>' + this._escape(label) + '</span>' +
      '<ha-entity-picker aria-label="' + this._escape(label) + '" data-field="' + field + '" data-unit="' + unit +
      '" show-entity-id value="' + this._escape(selected || "") + '"></ha-entity-picker></div>' +
      '<div class="sensor-live ' + reading.status + '">' + this._sensorLive(reading) + '</div></div>';
  }
  _plantEditor(plant, index) {
    return `<article class="plant-edit">
      <div class="plant-head"><strong>PV-Anlage ${index + 1}</strong><button type="button" class="danger small" data-remove-plant="${index}">Entfernen</button></div>
      <label class="field"><span>Name der Anlage</span><input data-field="plants.${index}.name" maxlength="64" value="${this._escape(plant.name)}"></label>
      ${deviceButton("pv","plants."+index,plant)}
      ${this._field("Leistungssensor (W)", `plants.${index}.power_entity`, "W", plant.power_entity)}
      ${this._field("Energiezähler (kWh)", `plants.${index}.energy_entity`, "kWh", plant.energy_entity)}
    </article>`;
  }

  _formatTariffPrice(value) { return formatPrice(value); }

  _showsTariffs() { return ["overview","tariffs"].includes(this._page); }

  async _loadForecast(force = false) {
    if (!this._showsTariffs() || !this._config || this._forecastLoading || (!force && this._forecastError)) return;
    if (!force && this._forecast && Date.now() - this._forecastLoadedAt < 55000) return;
    const request = ++this._forecastRequest;
    this._forecastLoading = true;
    try {
      const response = await this._api("/api/ha_energy_manager/tariff_forecast");
      const data = await response.json();
      if (request !== this._forecastRequest) return;
      this._forecast = data;
      this._forecastError = "";
      this._forecastLoadedAt = Date.now();
    } catch (error) {
      if (request !== this._forecastRequest) return;
      if(error.name==="AbortError")return;
      this._forecastError = error.message;
      this._forecast = null;
    } finally {
      if (request === this._forecastRequest) {
        this._forecastLoading = false;
        this._updateForecast();
      }
    }
  }

  _forecastMarkup() {
    if (this._forecastError) return '<p class="chart-error">' + this._escape(this._forecastError) + '</p><button class="secondary" data-refresh-forecast>Erneut versuchen</button>';
    if (!this._forecast) return '<p class="empty" role="status">Tarifvorschau wird geladen …</p>';
    const full = this._page === "tariffs";
    return tariffMetrics(this._forecast,full) + (full ? tariffForecastMarkup(this._forecast) : "");
  }

  _updateForecast() {
    const node=this.shadowRoot.querySelector("#forecast-content");
    if (!node) return;
    // Do not steal focus or close expanded intervals during automatic refresh.
    const active=this.shadowRoot.activeElement;
    const focusedIndex = active && node.contains(active) ? active.dataset.timelineDescription : undefined;
    const summaryIndex=[...node.querySelectorAll("summary")].indexOf(active);
    if(active && node.contains(active) && focusedIndex === undefined && summaryIndex===-1 && !active.matches("[data-refresh-forecast]")) return;
    const open=[...node.querySelectorAll("details")].map(d=>d.open);
    node.innerHTML=this._forecastMarkup();
    node.querySelectorAll("details").forEach((d,i)=>d.open=!!open[i]);
    wireTimelines(node);
    if(focusedIndex!==undefined) node.querySelector('[data-timeline-description="'+focusedIndex+'"]')?.focus();
    else if(summaryIndex>=0)node.querySelectorAll("summary")[summaryIndex]?.focus();
  }

  _tariffEditor(profile, index) {
    const days = [{v:0,n:"Mo"},{v:1,n:"Di"},{v:2,n:"Mi"},{v:3,n:"Do"},{v:4,n:"Fr"},{v:5,n:"Sa"},{v:6,n:"So"}];
    const selectedDays = profile.weekdays.map((d) => days.find((item) => item.v === d)?.n).filter(Boolean).join(", ") || "Keine Tage ausgewählt";
    return `<details class="tariff-card"><summary class="tariff-summary"><span><strong>${this._escape(profile.name || "Tarifzone " + (index + 1))}</strong><small>${profile.direction === "feed_in" ? "Einspeisung" : "Netzbezug"} · ${this._formatTariffPrice(profile.price_eur_kwh)} €/kWh · ${this._escape(profile.start_time)}–${this._escape(profile.end_time)} · ${this._escape(selectedDays)}</small></span><span class="summary-actions"><span class="zone-state">${profile.enabled ? "Aktiv" : "Deaktiviert"}</span><button type="button" class="danger small" data-remove-tariff="${index}">Entfernen</button></span></summary><div class="tariff-card-body">
      <div class="tariff-fields">
        <label class="field"><span>Tarifname</span><input data-tariff="${index}" data-prop="name" maxlength="80" value="${this._escape(profile.name)}"></label>
        <label class="field"><span>Tarifart</span><select data-tariff="${index}" data-prop="direction"><option value="import" ${profile.direction==="import"?"selected":""}>Netzbezug</option><option value="feed_in" ${profile.direction==="feed_in"?"selected":""}>Einspeisung</option></select></label>
        <label class="field"><span>Preis (€/kWh)</span><input type="number" min="0" max="100" step="0.0001" data-tariff="${index}" data-prop="price_eur_kwh" value="${profile.price_eur_kwh}"></label>
        <label class="field"><span>Von</span><input type="time" data-tariff="${index}" data-prop="start_time" value="${this._escape(profile.start_time)}"></label>
        <label class="field"><span>Bis</span><input type="time" data-tariff="${index}" data-prop="end_time" value="${this._escape(profile.end_time)}"></label>
        <label class="field"><span>Gültig ab (optional)</span><input type="date" data-tariff="${index}" data-prop="valid_from" value="${this._escape(profile.valid_from||"")}"></label>
        <label class="field"><span>Gültig bis (optional)</span><input type="date" data-tariff="${index}" data-prop="valid_to" value="${this._escape(profile.valid_to||"")}"></label>
      </div>
      <div class="weekday-row"><span>Wochentage</span>${days.map(d=>`<label><input type="checkbox" data-tariff-day="${index}" value="${d.v}" ${profile.weekdays.includes(d.v)?"checked":""}> ${d.n}</label>`).join("")}</div>
      <label class="toggle-field"><input type="checkbox" data-tariff="${index}" data-prop="enabled" ${profile.enabled?"checked":""}> Tarifzone aktiv</label>
    </div></details>`;
  }

  _priceHistoryMarkup() {
    const groups = new Map();
    const cutoff = this._priceHistoryFilter === "all" ? -Infinity : Date.now() - Number(this._priceHistoryFilter)*86400000;
    for (const item of this._priceHistory) {
      if (Date.parse(item.effective_at || item.recorded_at) < cutoff) continue;
      const key = item.effective_at || item.recorded_at || "unknown";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    }
    const weekdayNames = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
    const formatStamp = (value) => {
      if (!value || value === "unknown") return "Zeitpunkt unbekannt";
      const date = new Date(value);
      return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString("de-AT", { dateStyle: "medium", timeStyle: "short", timeZone: this._hass?.config?.time_zone });
    };
    const cards = [...groups.entries()].sort((a, b) => Date.parse(b[0])-Date.parse(a[0])).slice(0,this._priceHistoryPage*20).map(([stamp, items]) => {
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
    return '<section class="price-history-section"><div class="section-head"><div><h3>Preishistorie</h3><p class="hint">Nach Wirksamkeitszeitpunkt gruppierte, unveränderliche Tarifversionen. Sie dokumentieren den Preis, der für die jeweilige Zeitspanne galt.</p></div><span class="history-count">' + this._priceHistory.length + ' Einträge</span></div>' + (this._priceHistoryError ? '<p class="chart-error">'+this._escape(this._priceHistoryError)+'</p>' : this._priceHistoryLoading ? '<p class="empty">Preishistorie wird geladen …</p>' : cards || '<p class="empty">Keine Tarifversionen im Zeitraum.</p>') + (groups.size>this._priceHistoryPage*20?'<button class="secondary" id="more-prices">Weitere Änderungen laden</button>':'') + '</section>' ;
  }

  async _loadPriceHistory() {
    if (this._priceHistoryLoading) return;
    this._priceHistoryLoading=true;
    this._updatePriceHistory();
    try {
      const response = await this._api("/api/ha_energy_manager/price_history");
      const payload = await response.json();
      this._priceHistory = Array.isArray(payload.history) ? payload.history : [];
      this._priceHistoryError="";
    } catch (error) { this._priceHistoryError=error.message; }
    finally { this._priceHistoryLoading=false; this._updatePriceHistory(); }
  }

  _updatePriceHistory() {
    const root=this.shadowRoot.querySelector("#price-history");
    if(root) root.innerHTML=this._priceHistoryMarkup();
  }

  _settingsMarkup() {
    const c=this._draft;
    const sign=(label,field,options)=>'<label class="field"><span>'+label+'</span><select data-field="'+field+'">'+options.map(([value,name])=>'<option value="'+value+'" '+(this._getField(c,field)===value?"selected":"")+'>'+name+'</option>').join("")+'</select></label>';
    let body="";
    switch(this._settingsPage){
      case "general":
        body=section("Allgemein",'<label class="field"><span>Dashboard-Name</span><input data-field="display_name" maxlength="64" value="'+this._escape(c.display_name)+'"></label>')+section("Integration",'<p class="hint">Nur Monitoring: keine Geräte werden geschaltet. Die bestehenden Sensoren und Daten bleiben erhalten.</p><p>Version 0.9.8b8</p>'); break;
      case "sensors":
        body=section("Stromnetz",deviceButton("grid","grid",c.grid)+'<div class="form-grid">'+
          this._field("Netzleistung (W)","grid.power_entity","W",c.grid.power_entity)+this._field("Netzbezug-Zähler (kWh)","grid.import_energy_entity","kWh",c.grid.import_energy_entity)+this._field("Einspeise-Zähler (kWh)","grid.export_energy_entity","kWh",c.grid.export_energy_entity)+sign("Vorzeichen Netzleistung","grid.power_sign",[["import_positive","Positiv = Netzbezug"],["export_positive","Positiv = Einspeisung"]])+'</div>')+
          section("Batteriespeicher",deviceButton("battery","battery",c.battery)+'<div class="form-grid">'+this._field("Speicherleistung (W)","battery.power_entity","W",c.battery.power_entity)+this._field("Ladezustand (%)","battery.soc_entity","%",c.battery.soc_entity)+sign("Vorzeichen Speicherleistung","battery.power_sign",[["discharge_positive","Positiv = Entladen"],["charge_positive","Positiv = Laden"]])+'</div>'); break;
      case "pv":
        body=section("PV-Anlagen",'<div class="plant-list">'+(c.plants.map((p,i)=>this._plantEditor(p,i)).join("")||'<p class="empty">Noch keine PV-Anlage angelegt.</p>')+'</div>',"Leistung und Zähler je Anlage.",'<button id="add-plant" class="secondary" type="button">PV-Anlage hinzufügen</button>'); break;
      case "price":
        body=section("Grundtarife",'<div class="form-grid">'+sign("Preisquelle","price.source",[["manual","Manuell"],["ha_entity","Home-Assistant-Preissensor"],["external","Externe Quelle (nicht angebunden)"]])+
          '<label class="field"><span>Netzbezug Gesamtpreis (€/kWh)</span><input type="number" min="0" max="100" step="0.0001" data-field="price.import_price" value="'+this._escape(c.price.import_price)+'"></label><label class="field"><span>Einspeisevergütung (€/kWh)</span><input type="number" min="0" max="100" step="0.0001" data-field="price.feedin_price" value="'+this._escape(c.price.feedin_price)+'"></label>'+
          (c.price.source==="ha_entity"?deviceButton("price","price",c.price)+this._field("Preis-Sensor (€/kWh)","price.price_entity","€/kWh",c.price.price_entity):"")+'</div>',"Vollständiger Bezugspreis inklusive Netzentgelten, Steuern und Abgaben.")+
          section("Tarifzonen & Zeitfenster",'<div class="tariff-list">'+(c.price.tariff_profiles.map((p,i)=>this._tariffEditor(p,i)).join("")||'<p class="empty">Keine Tarifzone angelegt.</p>')+'</div><p class="hint">Die zuletzt konfigurierte passende Tarifzone hat Vorrang und ersetzt den Grundtarif vollständig. Änderungen werden erst beim Speichern wirksam. Historische Kosten werden nicht rückwirkend neu berechnet.</p>',"",'<button id="add-tariff" class="secondary" type="button">Tarifzone hinzufügen</button>'); break;
      case "ev":
        body=evSettingsMarkup(c.ev,this._evFields,this._hass?.states)+'<p class="hint">Steuerungsentitäten werden nur zugeordnet. Es werden keine Geräte geschaltet.</p>'; break;
      case "checks":
        body=section("Konfigurationsstatus",'<div id="config-checks" role="status"><p class="hint">Prüfung wird geladen …</p></div>',"Prüft auch ungespeicherte Eingaben. Keine Ladeprogramme werden aktiviert.",'<button type="button" class="secondary" data-check-config>Aktualisieren</button>'); break;
      case "design":
        body=section("Darstellung",this._themeSelectorMarkup(),"Das ausgewählte Theme gilt nur für den Energy Manager."); break;
      case "data":
        body=section("Datensicherung",'<button id="backup-button" class="secondary" type="button">'+icon("mdi:download")+' Excel-Backup herunterladen</button><p class="hint">Export der gespeicherten Energie-, Tarif- und Abrechnungsdaten.</p>')+
          section("Datenspeicherung",'<p>Home Assistant Store</p><p class="hint">Bestehende Daten werden nicht verändert. Eine externe Datenbank wird separat angebunden.</p>'); break;
    }
    return '<div class="settings-layout">'+navigation(settingsPages,this._settingsPage,"settings-page","Einstellungsbereiche","settings-nav")+
      '<div class="settings-content"><fieldset '+(this._busy?"disabled":"")+'>'+body+'</fieldset><div class="actions"><span id="save-status" role="status">'+this._escape(this._saveMessage || (this._dirty?"Ungespeicherte Änderungen":"Änderungen werden erst beim Speichern übernommen."))+'</span><button id="discard-config" class="secondary" type="button" '+(!this._dirty||this._busy?"disabled":"")+'>Verwerfen</button><button id="save-config" type="button" '+(this._busy?"disabled":"")+'>Einstellungen speichern</button></div></div></div>';
  }

  _historyMarkup() {
    if (!this._storedPayload) return '<section class="panel"><p class="hint">'+this._escape(this._storedError || "Historische Daten werden geladen …")+'</p><button class="secondary" data-refresh-history>Aktualisieren</button></section>';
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
      return `<tr><td>${key}</td><td>${flows.has("pv_generation") ? this._format(pv) : "–"}</td><td>${flows.has("home_consumption") ? this._format(home) : "–"}</td><td>${selfIncomplete ? "Unvollständig" : flows.has("pv_self_consumption") && typeof self === "number" ? this._format(self) : "–"}</td><td>${flows.has("grid_import") ? this._format(imp) : "–"}</td><td>${flows.has("grid_export") ? this._format(exp) : "–"}</td><td>${valuations.has("cost") ? this._format(cost,2) + " €" : "–"}</td><td>${valuations.has("revenue") ? this._format(revenue,2) + " €" : "–"}</td><td>${valuations.has("avoided_cost") ? this._format(avoided,2) + " €" : "–"}</td><td>${valuations.has("cost") || valuations.has("revenue") ? this._format(net,2) + " €" : "–"}</td><td>${this._escape(qualityLabel)}</td></tr>`;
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
    const observed=(key,value)=>observedFlows.has(key)&&Number.isFinite(value)?value:null;
    const batteryTotal=flow=>snapshot?observed(flow,snapshotEnergy[flow+"_kwh"]):observed(flow,keys.reduce((sum,k)=>sum+(daily[k]?.observed_flows?.includes(flow)&&Number.isFinite(daily[k]?.[flow+"_kwh"])?daily[k][flow+"_kwh"]:0),0));
    const flowValues={pv:observed("pv_generation",totals.pv),home:observed("home_consumption",totals.home),import:observed("grid_import",totals.import),export:observed("grid_export",totals.export),charge:batteryTotal("battery_charge"),discharge:batteryTotal("battery_discharge")};
    const ratio=hasSelfConsumption&&!hasSelfConsumptionIncomplete&&flowValues.pv>0?totals.self/flowValues.pv*100:null;
    // Net grid/house ratio is only indicative; storage charging affects the balance.
    const autarky=flowValues.home>0&&flowValues.import!==null?100*(1-flowValues.import/flowValues.home):null;
    const flowCards=flowMarkup({title:"Energieverteilung · Zeitraum",unit:"kWh",values:flowValues})+'<div class="mini-chart-grid">'+balanceMarkup(flowValues.import,flowValues.export)+gaugeMarkup("PV-Eigenverbrauch",ratio,"solar")+gaugeMarkup("Autarkie (rechnerisch)",autarky,"home")+'</div>';
    const label = period === "day" ? "Tageswerte" : period === "month" ? "Monatssumme" : period === "year" ? "Jahressumme" : "Zeitraumsumme";
    const tile = (name, value, unit = "") => metric({label:name,value,unit,tone:["Bezugskosten","Einspeiseerlöse","Vermiedene Kosten","Nettostromkosten"].includes(name)?"financial cost-tone":"energy-only",missing:!unit});
    return `<section class="panel history" data-mode="${this._page}">
      <div class="section-head"><div><h2>${this._page==="costs"?"Stromkosten im Zeitraum":"Energieanalyse"}</h2></div><span class="hint">${snapshot ? "Gespeicherter Abrechnungsstand" : label}</span><button class="secondary" data-refresh-history>Aktualisieren</button></div>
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
      <div class="history-summary metric-grid">
        ${tile("PV-Erzeugung", observedFlows.has("pv_generation") ? this._format(totals.pv) : "Nicht verfügbar", observedFlows.has("pv_generation") ? "kWh" : "")}
        ${tile("Hausverbrauch", observedFlows.has("home_consumption") ? this._format(totals.home) : "Nicht verfügbar", observedFlows.has("home_consumption") ? "kWh" : "")}
        ${tile("PV-Eigenverbrauch", hasSelfConsumptionIncomplete ? "Unvollständig" : hasSelfConsumption ? this._format(totals.self) : "Nicht ermittelbar", hasSelfConsumption && !hasSelfConsumptionIncomplete ? "kWh" : "")}
        ${tile("Netzbezug", observedFlows.has("grid_import") ? this._format(totals.import) : "Nicht verfügbar", observedFlows.has("grid_import") ? "kWh" : "")}
        ${tile("Netzeinspeisung", observedFlows.has("grid_export") ? this._format(totals.export) : "Nicht verfügbar", observedFlows.has("grid_export") ? "kWh" : "")}
        ${tile("Bezugskosten", hasCostData ? this._format(totals.cost,2) : "Nicht verfügbar", hasCostData ? "€" : "")}
        ${tile("Einspeiseerlöse", hasRevenueData ? this._format(totals.revenue,2) : "Nicht verfügbar", hasRevenueData ? "€" : "")}
        ${tile("Vermiedene Kosten", hasAvoidedData ? this._format(totals.avoided,2) : "Nicht verfügbar", hasAvoidedData ? "€" : "")}
        ${tile("Nettostromkosten", hasNetData ? this._format(totals.net,2) : "Nicht verfügbar", hasNetData ? "€" : "")}
      </div>
      ${this._page==="analysis"?flowCards+this._statisticsChartsMarkup():""}
      <div class="table-wrap"><table><thead><tr><th>Datum</th><th>PV (kWh)</th><th>Haus (kWh)</th><th>PV selbst (kWh)</th><th>Bezug (kWh)</th><th>Einspeisung (kWh)</th><th>Kosten (€)</th><th>Erlös (€)</th><th>Ersparnis (€)</th><th>Netto (€)</th><th>Datenqualität</th></tr></thead><tbody>${rows || '<tr><td colspan="11">Für diesen Zeitraum sind noch keine lokalen Energiedaten vorhanden.</td></tr>'}</tbody></table></div>
      <p class="hint">Direkte Zählerintervalle werden als gemessen ausgewiesen. Hausverbrauch und Speicherflüsse aus Leistungssensoren sind zeitintegrierte Schätzungen. Tarifbewertungen zwischen zwei Zählerständen sind zeitgewichtet; vermiedene Kosten sind ein rechnerischer PV-Vorteil und keine Auszahlung.</p>
    </section>`;
  }

  _render() {
    if (!this.shadowRoot || !this._hass || !this._panel) return;
    if (!this._config) {
      this.shadowRoot.innerHTML = '<style>'+styles+'</style><main class="page">'+section("HA Energy Manager",'<p>'+this._escape(this._loadError || "Konfiguration wird geladen …")+'</p><button id="retry-load" type="button">Erneut versuchen</button>')+'</main>';
      this.shadowRoot.querySelector("#retry-load")?.addEventListener("click",()=>authBlocked()?this._retryAuth():this._loadInitial());
      return;
    }
    if (!this.shadowRoot.querySelector("#view")) {
      this.shadowRoot.innerHTML='<style>'+styles+'</style><main class="page"><header class="hero"><div class="hero-brand">'+icon("mdi:home-lightning-bolt")+'<h1 id="dashboard-title"></h1></div><div class="status"><span class="dot"></span>Integration geladen</div></header><div id="main-navigation"></div><div class="view" id="view"></div><p id="global-status" class="hint" role="status"></p></main>';
      if(!this._clickWired){this.shadowRoot.addEventListener("click",event=>this._handleClick(event));this._clickWired=true;}
    }
    this._applySelectedTheme();
    this.shadowRoot.querySelector("#dashboard-title").textContent=this._config.display_name;
    const nav=this.shadowRoot.querySelector("#main-navigation");
    const markup=navigation(pages,this._page,"page","Hauptnavigation");
    if(nav._lastMarkup!==markup){nav.innerHTML=markup;nav._lastMarkup=markup;}
    const view=this.shadowRoot.querySelector("#view");
    if(this._page==="overview"){
      view.innerHTML='<div class="stack" id="live-metrics"></div>'+section("Stromtarife",'<div class="stack" id="forecast-content">'+this._forecastMarkup()+'</div>',"",'<button class="secondary" data-page="tariffs">Zum 48-h-Vorausblick</button>')+
        '<div id="plant-metrics"></div>';
      this._updateLiveOverview();
    } else if(this._page==="tariffs"){
      view.innerHTML=heading("Stromtarife","Aktuelle Preise, Tarifvorschau und Preisänderungen.",'<button class="secondary" data-refresh-forecast>Aktualisieren</button>')+
        '<div class="stack" id="forecast-content">'+this._forecastMarkup()+'</div>'+section("Preisänderungen",'<div class="filters"><label class="field"><span>Zeitraum</span><select id="price-history-filter">'+[["all","Alle"],["30","Letzte 30 Tage"],["90","Letzte 90 Tage"],["365","Letztes Jahr"]].map(([v,n])=>'<option value="'+v+'" '+(v===this._priceHistoryFilter?"selected":"")+'>'+n+'</option>').join("")+'</select></label><button class="secondary" id="refresh-price-history">Aktualisieren</button></div><div id="price-history">'+this._priceHistoryMarkup()+'</div>');
      wireTimelines(view);
      view.querySelector("#price-history-filter").addEventListener("change",e=>{this._priceHistoryFilter=e.target.value;this._priceHistoryPage=1;this._updatePriceHistory();});
    } else if(this._page==="charging"){
      view.innerHTML='<div id="charging-rules"></div><div id="charging-live"></div>';mountRules(view.querySelector('#charging-rules'),this._api.bind(this),this._config.ev.charge_points,{...this._config.price,live_price:this._sensor(this._config.price.price_entity,"","€/kWh").value});this._evSignature=null;this._evSnapshot=null;this._updateCharging();
    } else if(this._page==="settings"){
      this._draft ||= structuredClone(this._config);
      view.innerHTML=this._settingsMarkup();
      this._wireSettings();
      if(this._settingsPage==="checks")this._loadChecks();
      else if(["sensors","pv","ev","price"].includes(this._settingsPage))this._loadRegistry().then(()=>this._updatePickerScopes()).catch(()=>this._updatePickerScopes());
    } else {
      view.innerHTML=this._historyMarkup()+(this._page==="costs"?this._invoiceMarkup():"");
      this._wireHistory();
      this.shadowRoot.querySelector("#invoice-form")?.addEventListener("submit",event=>this._submitInvoice(event));
    }
  }

  _updateLiveOverview() {
    const root=this.shadowRoot.querySelector("#live-metrics"), plantRoot=this.shadowRoot.querySelector("#plant-metrics");
    if(!root || !plantRoot) return;
    const m=this._powerMetrics();
    const cards=[
      this._card(m.pv,"mdi:solar-power","solar-tone"),this._card(m.home,"mdi:home-lightning-bolt-outline","home-tone"),
      this._card(m.grid,"mdi:transmission-tower","grid-tone"),this._card(m.battery,"mdi:battery-charging","battery-tone"),
      this._card(m.soc,"mdi:battery","battery-tone"),this._card(m.pvEnergy,"mdi:counter","solar-tone"),
      this._card(this._sensor(this._config.grid.import_energy_entity,"Netzbezug-Zähler","kWh"),"mdi:arrow-bottom-left","grid-tone"),
      this._card(this._sensor(this._config.grid.export_energy_entity,"Einspeise-Zähler","kWh"),"mdi:arrow-top-right","export-tone")
    ];
    const val=m=>!m.missing&&Number.isFinite(m.value)?m.value:null;
    const grid=val(m.grid), battery=val(m.battery);
    const signedGrid=grid===null?null:grid*(this._config.grid.power_sign==="export_positive"?-1:1);
    const signedBattery=battery===null?null:battery*(this._config.battery.power_sign==="charge_positive"?-1:1);
    const pos=(n,d=1)=>n===null?null:Math.max(0,n*d);
    const flow=flowMarkup({title:"Leistungsflüsse · aktuell",unit:"W",values:{pv:val(m.pv),home:val(m.home),import:pos(signedGrid),export:pos(signedGrid,-1),charge:pos(signedBattery,-1),discharge:pos(signedBattery)}});
    const live=heading("Energie in Echtzeit","Aktuelle Messwerte und Zählerstände")+flow+'<div class="metric-grid">'+cards.join("")+'</div>';
    if(root._lastMarkup!==live){root.innerHTML=live;root._lastMarkup=live;}
    const plants=m.plantMetrics.map(p=>'<article class="plant-card"><div class="plant-title">'+this._escape(p.name)+'</div><div class="plant-values"><div><span>Leistung</span><strong>'+this._escape(p.power.missing?p.power.value:this._format(p.power.value)+" W")+'</strong></div><div><span>Energiezähler</span><strong>'+this._escape(p.energy.missing?p.energy.value:this._format(p.energy.value)+" kWh")+'</strong></div></div></article>').join("");
    const plantMarkup=section("Meine PV-Anlagen",'<div class="plants">'+(plants||'<p class="empty">Noch keine PV-Anlage konfiguriert.</p>')+'</div>',"",'<button class="secondary" data-page="settings" data-target-settings="pv">PV-Anlagen verwalten</button>');
    if(plantRoot._lastMarkup!==plantMarkup){plantRoot.innerHTML=plantMarkup;plantRoot._lastMarkup=plantMarkup;}
  }

  async _navigate(page, settingsPage) {
    if (!pages.some(p=>p[0]===page) || this._busy) return;
    if(this._dirty&&page!=="settings")this._showSaveStatus("Ungespeicherte Einstellungen bleiben im Entwurf.");
    if(page==="settings"&&settingsPage) this._settingsPage=settingsPage;
    if(page!==this._page){this._resetReadScope();clearTimeout(this._evTimer);this._evTimer=null;this._evSignature=null;}
    this._page=page;
    this._render();
    if(this._showsTariffs()) this._loadForecast();
    if(page==="tariffs") this._loadPriceHistory();
    if(["analysis","costs"].includes(page)){
      await this._loadStoredData();
      if(this._page==="analysis") await this._loadStatistics();
      if(["analysis","costs"].includes(this._page)) this._render();
    }
  }

  _handleClick(event) {
    const button=event.target.closest?.("button");
    if(!button) return;
    if(button.hasAttribute("data-auth-retry")){this._retryAuth();return;}
    if(button.hasAttribute("data-ev-preview")){this._previewEV(button);return;}
    if(button.dataset.page) {this._navigate(button.dataset.page,button.dataset.targetSettings);return;}
    if(button.dataset.settingsPage && !this._busy){this._settingsPage=button.dataset.settingsPage;this._render();return;}
    if(button.hasAttribute("data-refresh-forecast")){this._loadForecast(true);return;}
    if(button.id==="refresh-price-history"){this._loadPriceHistory();return;}
    if(button.id==="more-prices"){this._priceHistoryPage++;this._updatePriceHistory();return;}
    if(button.hasAttribute("data-refresh-history")){this._navigate(this._page);return;}
    if(button.id==="backup-button"){this._downloadBackup();return;}
    if(this._page!=="settings"||this._busy) return;
    if(button.id==="discard-config"){if(this._dirty&&!window.confirm("Ungespeicherte Änderungen verwerfen?"))return;this._draft=structuredClone(this._config);this._dirty=false;this._clearDraft();this._saveMessage="";this._render();return;}
    if(button.id==="save-config"){this._saveConfig();return;}
    if(button.dataset.deviceSelect){this._discoverDevice(button.dataset.deviceSelect,button);return;}
    if(button.hasAttribute("data-check-config")){this._loadChecks();return;}
    if(button.dataset.scopePicker){const path=button.dataset.scopePicker;this._scopeAll.has(path)?this._scopeAll.delete(path):this._scopeAll.add(path);this._updatePickerScopes();return;}
    if(button.dataset.evAdd){if(this._draft.ev[button.dataset.evAdd].length>=20)return;this._draft.ev[button.dataset.evAdd].push(createDevice(button.dataset.evAdd,this._evFields));this._markDirty();this._render();const path="ev."+button.dataset.evAdd+"."+(this._draft.ev[button.dataset.evAdd].length-1);const picker=this.shadowRoot.querySelector('[data-device-select="'+button.dataset.evAdd+":"+path+'"]');if(picker)this._discoverDevice(button.dataset.evAdd+":"+path,picker);return;}
    else if(button.dataset.evRemove){const [kind,index]=button.dataset.evRemove.split(":");const device=this._draft.ev[kind][Number(index)];if(!device||!window.confirm("Gerät aus der Konfiguration entfernen? Historische Daten bleiben erhalten.")||!window.confirm("Entfernen beim Speichern bestätigen?"))return;this._draft.ev[kind].splice(Number(index),1);if(kind==="vehicles")for(const p of this._draft.ev.charge_points)for(const k of ["default_vehicle_id","selected_vehicle_id"])if(p[k]===device.id)p[k]="";}
    else if(button.id==="add-plant"){this._draft.plants.push({id:"pv-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2,10),name:"PV-Anlage "+(this._draft.plants.length+1),power_entity:"",energy_entity:""});}
    else if(button.dataset.removePlant!==undefined){if(!window.confirm("PV-Anlage aus der Konfiguration entfernen? Historische Daten bleiben erhalten."))return;this._draft.plants.splice(Number(button.dataset.removePlant),1);}
    else if(button.id==="add-tariff"){this._draft.price.tariff_profiles.push({id:"tariff-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2,10),name:"Neuer Tarif",direction:"import",price_eur_kwh:this._draft.price.import_price,weekdays:[0,1,2,3,4],start_time:"22:00",end_time:"06:00",valid_from:"",valid_to:"",enabled:true});}
    else if(button.dataset.removeTariff!==undefined){event.preventDefault();event.stopPropagation();if(!window.confirm("Tarifzone wirklich entfernen?")||!window.confirm("Löschung beim Speichern bestätigen?"))return;this._draft.price.tariff_profiles.splice(Number(button.dataset.removeTariff),1);}
    else return;
    this._markDirty();this._render();
    if(button.id==="add-tariff") this.shadowRoot.querySelector(".tariff-card:last-child")?.setAttribute("open","");
  }

  _wireSettings() {
    this._wirePickers();
    this._wireEVPickers();
    this._updatePickerScopes();
    this.shadowRoot.querySelectorAll("[data-field]:not(ha-entity-picker)").forEach(field=>field.addEventListener(field.tagName==="INPUT"&&field.type!=="checkbox"?"input":"change",()=>{
      this._setField(field.dataset.field,field.type==="checkbox"?field.checked:field.type==="number"?(field.value===""?"":Number(field.value)):field.value);
      if(field.dataset.field==="price.source") this._render();
      if(field.dataset.evRefresh!==undefined || field.dataset.field.endsWith(".auto_phase"))this._rerenderEV();
    }));
    for(const field of this.shadowRoot.querySelectorAll("[data-raw-mapping]"))field.addEventListener("change",()=>{
      const path=field.dataset.rawMapping, mapping={};
      for(const row of this.shadowRoot.querySelectorAll("[data-raw-mapping]"))if(row.dataset.rawMapping===path&&row.value)(mapping[row.value]??=[]).push(row.dataset.rawValue);
      this._setField(path+".mapping",Object.fromEntries(Object.entries(mapping).map(([k,v])=>[k,v.length===1?v[0]:v])));
      this._updateEVReadings();
    });
    this.shadowRoot.querySelector("#theme-select")?.addEventListener("change",e=>{this._setField("theme",e.target.value);this._applySelectedTheme();});
    this.shadowRoot.querySelectorAll("[data-tariff][data-prop]").forEach(field=>field.addEventListener(field.tagName==="INPUT"&&field.type!=="checkbox"?"input":"change",()=>{
      const profile=this._draft.price.tariff_profiles[Number(field.dataset.tariff)];
      profile[field.dataset.prop]=field.type==="checkbox"?field.checked:field.type==="number"?(field.value===""?"":Number(field.value)):field.value;
      this._markDirty();
    }));
    this.shadowRoot.querySelectorAll("[data-tariff-day]").forEach(field=>field.addEventListener("change",()=>{
      this._draft.price.tariff_profiles[Number(field.dataset.tariff)].weekdays=[...this.shadowRoot.querySelectorAll('[data-tariff-day="'+field.dataset.tariff+'"]:checked')].map(e=>Number(e.value));this._markDirty();
    }));
  }

  async _previewEV(button){
    if(button.disabled)return;
    button.disabled=true;
    try{
      const data=await (await this._api("/api/ha_energy_manager/ev_protection")).json();
      if(button.isConnected)button.textContent=data.quality==="valid"?
        "Momentanes Budget: "+this._format(data.available_w,0)+" W (ohne ungeprüften Puffer)":"Messwerte fehlen oder sind ungültig";
    }catch(error){if(button.isConnected)button.textContent="Berechnung nicht verfügbar";}
    finally{button.disabled=false;}
  }

  async _loadRegistry(force=false){
    if(this._registry&&!force)return this._registry;
    if(this._registryFailed&&!force)return null;
    if(this._registryRequest)return this._registryRequest;
    this._registryRequest=(async()=>{
      try{this._registry=await (await this._api("/api/ha_energy_manager/device_registry")).json();this._registryFailed=false;return this._registry;}
      catch(error){this._registryFailed=true;throw error;}
      finally{this._registryRequest=null;}
    })();
    return this._registryRequest;
  }
  _pickerTarget(path){
    const parts=path.split(".");
    const target=parts[0]==="ev"?parts.slice(0,3).join("."):parts[0]==="plants"?parts.slice(0,2).join("."):parts[0];
    return this._getField(this._draft,target);
  }
  _scoped(path,ids,current){
    return scopeEntities(ids,this._pickerTarget(path),this._registry?.entries,current,this._scopeAll.has(path));
  }
  _updatePickerScopes(){
    if(!this._draft||this._page!=="settings")return;
    for(const picker of this.shadowRoot.querySelectorAll("ha-entity-picker")){
      const path=picker.dataset.evBinding||picker.dataset.field;
      if(!path)continue;
      const spec=picker.dataset.evBinding?this._evSpec(path):{domains:["sensor"],unit:picker.dataset.unit};
      if(!spec)continue;
      const current=picker.dataset.evBinding?this._getField(this._draft,path)?.entity_id:this._getField(this._draft,path);
      const ids=this._scoped(path,matchingEntities(this._hass.states,spec,this._excludedEntities),current);
      if(JSON.stringify(picker.includeEntities)!==JSON.stringify(ids))picker.includeEntities=ids;
      let toggle=picker.parentElement.querySelector("[data-scope-picker]");
      if(selectedDevices(this._pickerTarget(path)).length){
        if(!toggle){toggle=document.createElement("button");toggle.type="button";toggle.className="quiet small";toggle.dataset.scopePicker=path;picker.after(toggle);}
        toggle.textContent=this._scopeAll.has(path)?"Nur ausgewählte Geräte":this._registryFailed?"Geräteliste nicht verfügbar – alle Entitäten anzeigen":"Andere HA-Entitäten anzeigen";
      }else toggle?.remove();
    }
  }
  async _discoverDevice(location,button){
    const [profile,path]=location.split(":");
    const target=this._getField(this._draft,path), draft=this._draft;
    if(!target||button.disabled)return;
    button.disabled=true;
    try{
      const registry=await this._loadRegistry(true);
      if(this._draft!==draft||!button.isConnected)return;
      const schema=this._profiles[profile]||this._evFields[profile]||{};
      const selected=new Set(selectedDevices(target));
      const candidates=registry.devices.sort((a,b)=>(a.name_by_user||a.name||a.id).localeCompare(b.name_by_user||b.name||b.id,"de"));
      const dialog=document.createElement("dialog");dialog.className="ev-discovery";
      dialog.innerHTML='<h3>HA-Geräte auswählen</h3><p class="hint">Ein Gerät auswählen, Zuordnungen gemeinsam prüfen, dann übernehmen. Weitere Geräte können ergänzt werden.</p><label class="field"><span>Gerät suchen</span><input type="search" data-device-search placeholder="Name, Hersteller, Modell"></label><label class="field"><span>Gerät hinzufügen</span><select data-discovery-device><option value="">Bitte wählen</option></select></label><div data-selected-devices></div><div data-discovery-results></div><div class="ev-discovery-actions"><button type="button" class="secondary" data-discovery-cancel>Abbrechen</button><button type="button" data-discovery-apply>Zuordnungen übernehmen</button></div>';
      this.shadowRoot.append(dialog);
      dialog.addEventListener("close",()=>dialog.remove(),{once:true});
      const picker=dialog.querySelector("[data-discovery-device]"), chips=dialog.querySelector("[data-selected-devices]"), results=dialog.querySelector("[data-discovery-results]"), apply=dialog.querySelector("[data-discovery-apply]"), search=dialog.querySelector("[data-device-search]");
      const label=d=>[d.name_by_user||d.name||d.id,d.manufacturer,d.model].filter(Boolean).join(" · ");
      let rows=[];
      const updateOptions=()=>{picker.innerHTML='<option value="">Bitte wählen</option>'+candidates.filter(d=>!selected.has(d.id)&&label(d).toLowerCase().includes(search.value.toLowerCase())).map(d=>'<option value="'+this._escape(d.id)+'">'+this._escape(label(d))+'</option>').join("");};
      const excluded=[...this._excludedEntities];
      for(const obj of [...draft.plants,draft.grid,draft.battery,draft.price,...draft.ev.vehicles,...draft.ev.charge_points])if(obj!==target){
        for(const [key,value] of Object.entries(obj))if(key.endsWith("_entity")&&typeof value==="string")excluded.push(value);
        for(const b of Object.values(obj.bindings||{}))if(b.entity_id)excluded.push(b.entity_id);
      }
      const update=()=>{
        updateOptions();
        chips.innerHTML=[...selected].map(id=>'<button type="button" class="quiet small" data-remove-device="'+this._escape(id)+'">'+this._escape(candidates.find(d=>d.id===id)?label(candidates.find(d=>d.id===id)):id)+' ×</button>').join("");
        for(const b of chips.querySelectorAll("[data-remove-device]"))b.onclick=()=>{selected.delete(b.dataset.removeDevice);update();};
        rows=deviceMatches([...selected],registry.entries,this._hass.states,schema,target,excluded,profile);
        results.innerHTML='<p class="hint">'+rows.filter(r=>r.recommended).length+' neue automatische Vorschläge · bestehende Zuordnungen bleiben vorausgewählt.</p>'+reviewMarkup(rows);
        apply.disabled=!selected.size;
      };
      search.oninput=updateOptions;
      picker.onchange=()=>{if(picker.value&&selected.size<10){selected.add(picker.value);update();}};
      update();dialog.querySelector("[data-discovery-cancel]").onclick=()=>dialog.close();
      apply.onclick=()=>{
        if(this._draft!==draft||this._getField(draft,path)!==target){dialog.close();return;}
        const assignments=[];
        for(const el of results.querySelectorAll("[data-discovery-role]")){
          const row=rows.find(r=>r.role===el.dataset.discoveryRole);
          if(el.value===row.old.entity_id)continue;
          const c=row.candidates.find(c=>c.id===el.value);
          if(el.value&&(!c||!matchingEntities(this._hass.states,schema[row.role],excluded).includes(c.id)))continue;
          assignments.push([row.role, c?{entity_id:c.id,mapping:c.mapping}:{entity_id:"",mapping:{}}]);
        }
        // Reject accidental double choices for independent roles, allow read/control aliases.
        const final=rows.map(r=>({control:r.control,id:assignments.find(a=>a[0]===r.role)?.[1].entity_id??r.old.entity_id})).filter(x=>x.id);
        if(assignments.some(([role,b])=>b.entity_id&&final.filter(x=>x.control===schema[role].control&&x.id===b.entity_id).length>1)){results.insertAdjacentHTML("afterbegin",'<p class="chart-error">Eine Entität wurde mehreren gleichartigen Rollen zugeordnet. Bitte prüfen.</p>');return;}
        target.ha_device_ids=[...selected];
        if(target.bindings)target.ha_device_id=target.ha_device_ids[0]||"";
        const primary=candidates.find(d=>d.id===target.ha_device_ids[0]);
        if(primary){
          if("name" in target&&(!target.name||/^(Neues E-Auto|Neuer Ladepunkt|PV-Anlage \d+)$/.test(target.name)))target.name=(primary.name_by_user||primary.name||target.name).slice(0,64);
          if(target.bindings){if(!target.manufacturer)target.manufacturer=String(primary.manufacturer||"").slice(0,128);if(!target.model)target.model=String(primary.model||"").slice(0,128);}
        }
        for(const [role,binding] of assignments){if(target.bindings)target.bindings[role]=binding;else target[role]=binding.entity_id;}
        dialog.close();this._markDirty();this._rerenderEV();
      };
      dialog.showModal();
    }catch(error){this._showSaveStatus("Geräte konnten nicht geladen werden: "+error.message);}
    finally{button.disabled=false;}
  }
  async _loadChecks(){
    const root=this.shadowRoot.querySelector("#config-checks");if(!root)return;
    root.textContent="Prüfung läuft …";
    try{
      const data=await (await this._api("/api/ha_energy_manager/configuration_checks",{method:"POST",body:JSON.stringify(this._draft)})).json();
      if(!root.isConnected)return;
      const labels={ready:"Voraussetzungen vorhanden",offline:"Momentan nicht verfügbar",missing:"Unvollständig",invalid:"Fehlerhaft",not_required:"Nicht erforderlich"};
      const card=g=>'<details class="check-card"><summary><strong>'+this._escape(g.label)+'</strong><span class="check-'+g.status+'">'+this._escape(labels[g.status])+'</span></summary>'+g.checks.map(c=>'<div class="check-row"><span>'+this._escape(c.label)+'</span><span class="check-'+c.status+'">'+this._escape(labels[c.status]+(c.detail?" · "+c.detail:""))+(c.solution?'<small class="rule-solution">'+this._escape(c.solution)+'</small>':'')+'</span></div>').join("")+'<button type="button" class="quiet small" data-settings-page="'+this._escape(g.page)+'">Zur Konfiguration</button></details>';
      root.innerHTML=data.groups.map(card).join("")+'<h3>Voraussetzungen für spätere Ladeprogramme</h3><p class="hint">Noch keine aktive Steuerung. Die Prüfung zeigt nur die Voraussetzungen.</p>'+ (data.programs.length?data.programs.map(p=>'<h3>'+this._escape(p.name)+'</h3>'+p.functions.map(card).join("")).join(""):'<p class="hint">Noch kein aktiver Ladepunkt konfiguriert.</p>');
    }catch(error){if(root.isConnected)root.textContent="Konfiguration prüfen: "+error.message;}
  }

  _evSpec(path){ const parts=path.split(".");return this._evFields[parts[1]]?.[parts[4]]; }
  _rerenderEV(){
    const open=[...this.shadowRoot.querySelectorAll("details")].map(d=>d.open);
    this._render();this.shadowRoot.querySelectorAll("details").forEach((d,i)=>d.open=!!open[i]);
  }
  _wireEVPickers(){
    const cache=new Map();
    for(const picker of this.shadowRoot.querySelectorAll("[data-ev-binding]")){
      const path=picker.dataset.evBinding,spec=this._evSpec(path);
      if(!spec)continue;
      picker.hass=this._hass;picker.disabled=this._busy;picker.includeDomains=spec.domains;
      if(spec.unit&&!spec.amp_select)picker.includeUnitOfMeasurement=spec.accepted_units||[spec.unit];
      const key=JSON.stringify([spec.domains,spec.unit,spec.accepted_units,!!spec.amp_select]);
      if(!cache.has(key))cache.set(key,matchingEntities(this._hass.states,spec,this._excludedEntities));
      picker.includeEntities=this._scoped(path,cache.get(key),this._getField(this._draft,path)?.entity_id);picker.value=this._getField(this._draft,path)?.entity_id||"";
      picker.addEventListener("value-changed",e=>{
        if(this._busy)return;
        const id=e.detail?.value||"",current=this._getField(this._draft,path)?.entity_id||"";
        if(id===current)return;
        if(id&&!this._scoped(path,matchingEntities(this._hass.states,spec,this._excludedEntities),current).includes(id)){
          picker.value=current;this._showSaveStatus("Entität oder Einheit nicht zulässig.");return;
        }
        this._setField(path,{entity_id:id,mapping:{}});this._rerenderEV();
      });
    }
  }
  _updateEVReadings(previous){
    if(!this._draft||this._settingsPage!=="ev")return;
    const cache=new Map();
    for(const picker of this.shadowRoot.querySelectorAll("[data-ev-binding]")){
      const path=picker.dataset.evBinding,spec=this._evSpec(path), binding=this._getField(this._draft,path);
      if(!spec)continue;
      picker.hass=this._hass;
      const key=JSON.stringify([spec.domains,spec.unit,spec.accepted_units,!!spec.amp_select]);
      if(!cache.has(key))cache.set(key,matchingEntities(this._hass.states,spec,this._excludedEntities));
      const ids=this._scoped(path,cache.get(key),binding?.entity_id);if(JSON.stringify(picker.includeEntities)!==JSON.stringify(ids))picker.includeEntities=ids;
      const live=picker.closest(".sensor-setting")?.querySelector(".sensor-live strong");
      if(live){const text=readingText(readEV(this._hass.states,binding,spec));if(live.textContent!==text)live.textContent=text;}
    }
  }
  _requestEVSnapshot(){
    if(!this.isConnected||document.hidden||authBlocked()||this._page!=="charging"||Date.now()<(this._evRetryAfter||0))return;
    const ev=this._config.ev;
    const ids=[...new Set([...ev.vehicles,...ev.charge_points].flatMap(d=>Object.values(d.bindings||{}).map(b=>b.entity_id).filter(Boolean)))].sort();
    const signature=JSON.stringify([ev,ids.map(id=>[id,this._hass.states[id]?.state,this._hass.states[id]?.attributes])]);
    if(signature===this._evSignature)return;
    if(this._evRequest||this._evTimer)return;
    this._evSignature=signature;
    this._evTimer=setTimeout(async()=>{
      this._evTimer=null;
      if(!this.isConnected||document.hidden||authBlocked()||this._page!=="charging"){this._evSignature=null;return;}
      this._evRequest=true;this._evLastRequest=Date.now();
      try{this._evSnapshot=await (await this._api("/api/ha_energy_manager/ev_state")).json();}
      catch(_){this._evSnapshot=null;this._evRetryAfter=Date.now()+30000;}
      finally{this._evRequest=null;if(this.isConnected&&this._page==="charging")this._updateCharging();}
    },Math.max(1000,5000-(Date.now()-(this._evLastRequest||0))));
  }
  _updateCharging(){
    const root=this.shadowRoot.querySelector("#charging-live");
    if(!root)return;
    this._requestEVSnapshot();
    const html=evLiveMarkup(this._config.ev,this._evFields,this._hass.states,this._evSnapshot);
    if(root._lastMarkup===html)return;
    if(root.contains(this.shadowRoot.activeElement)&&this.shadowRoot.activeElement?.matches("[data-live-assignment]"))return;
    root.innerHTML=html;root._lastMarkup=html;
    root.querySelectorAll("[data-live-assignment]").forEach(el=>el.addEventListener("change",async()=>{
      if(this._busy)return;
      if(this._dirty){this._showSaveStatus("Bitte zuerst die ungespeicherten Einstellungen speichern oder verwerfen.");root._lastMarkup=null;this._updateCharging();return;}
      this._busy=true;el.disabled=true;
      try{
        const response=await this._api("/api/ha_energy_manager/ev_assignment",{method:"POST",body:JSON.stringify({charge_point_id:el.dataset.liveAssignment,vehicle_id:el.value})});
        this._config.ev=normalizeEV((await response.json()).ev,this._evFields);this._draft=structuredClone(this._config);this._dirty=false;
        this.shadowRoot.querySelector("#global-status").textContent="Fahrzeugzuordnung gespeichert.";
      }catch(err){this.shadowRoot.querySelector("#global-status").textContent=err.message;}
      finally{this._busy=false;el.disabled=false;el.blur();root._lastMarkup=null;this._updateCharging();}
    }));
  }

  _wireHistory() {
    for(const [id,prop] of [["history-date","_historyDate"],["custom-start","_customStart"],["custom-end","_customEnd"]]){
      this.shadowRoot.querySelector("#"+id)?.addEventListener("change",e=>{let v=e.target.value;if(!v||!e.target.checkValidity())return;if(id==="history-date"){if(this._config.period==="year")v=v+"-01-01";else if(this._config.period==="month")v=v+"-01";}this[prop]=v;this._refreshHistoryView();});
    }
    this.shadowRoot.querySelector("#period-select")?.addEventListener("change",e=>{this._config.period=e.target.value;this._refreshHistoryView();});
  }

  _refreshHistoryView(){this._render();if(this._page==="analysis")this._loadStatistics();}

  _invoiceMarkup(){
    if(!this._storedPayload)return "";
    const invoices=this._storedPayload.data?.invoices||[];
    const form='<details class="plain-details"><summary>Rechnung vergleichen und Abgleich speichern</summary><form id="invoice-form" class="form-grid" style="padding:14px"><label class="field"><span>Rechnungs-ID</span><input name="id" maxlength="80" required></label><label class="field"><span>Zeitraum von</span><input name="period_start" type="date" required></label><label class="field"><span>Zeitraum bis</span><input name="period_end" type="date" required></label><label class="field"><span>Tatsächlicher Nettostromkostenbetrag inkl. Abgaben (€)</span><input name="actual_total_eur" type="number" min="0" step="0.01" required></label><label class="field"><span>Notiz (optional)</span><textarea name="note" maxlength="1000"></textarea></label><div class="stack"><p class="hint">Nur ein vergleichbarer Rechnungsbetrag; gespeicherte Kosten werden nicht überschrieben.</p><button type="submit">Rechnungsabgleich speichern</button><span id="invoice-status" role="status"></span></div></form></details>';
    return section("Rechnungsvergleich",'<p class="hint">Gespeicherte Rechnungsabgleiche. Differenzen sind separate Korrekturposten und verändern keine historischen Messwerte.</p><div class="table-wrap"><table><thead><tr><th>Rechnung</th><th>Zeitraum</th><th>Ist</th><th>Berechnet</th><th>Differenz</th></tr></thead><tbody>'+ (invoices.map(i=>'<tr><td>'+this._escape(i.id)+'</td><td>'+this._escape(i.period_start+" – "+i.period_end)+'</td><td>'+this._format(i.actual_total_eur,2)+' €</td><td>'+this._format(i.calculated_total_eur,2)+' €</td><td>'+this._format(i.difference_eur,2)+' €</td></tr>').join("")||'<tr><td colspan="5">Keine Rechnungsabgleiche gespeichert.</td></tr>')+'</tbody></table></div>'+form);
  }

  async _submitInvoice(event){
    event.preventDefault();
    const form=event.currentTarget,status=form.querySelector("#invoice-status"),button=form.querySelector("button");
    const payload=Object.fromEntries(new FormData(form));
    payload.actual_total_eur=Number(payload.actual_total_eur);
    if(payload.period_end<payload.period_start){status.textContent="Rechnungsende liegt vor Rechnungsbeginn.";return;}
    if(!window.confirm("Rechnungsabgleich speichern? Historische Messwerte bleiben unverändert."))return;
    button.disabled=true;status.textContent="Speichere …";
    try{
      await this._api("/api/ha_energy_manager/invoices",{method:"POST",body:JSON.stringify(payload)});
      await this._loadStoredData();
      this.shadowRoot.querySelector("#global-status").textContent="Rechnungsabgleich gespeichert.";
    }catch(error){status.textContent=error.message;}
    finally{button.disabled=false;}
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
      if(this._page==="analysis") this._render();
      return;
    }
    this._statisticsLoading = true;
    if(this._page==="analysis") this._render();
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
        if(this._page==="analysis") this._render();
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
    const min = kind === "bar" ? 0 : values.reduce((min,v)=>Math.min(min,v),0);
    const max = values.reduce((max,v)=>Math.max(max,v),1);
    const y = (value) => top + (max - value) / (max - min || 1) * plotH;
    const x = (index) => left + (kind === "bar" ? (index+.5)*plotW/points.length : points.length <= 1 ? plotW / 2 : index * plotW / (points.length - 1));
    const colors = ["var(--em-solar)", "var(--em-grid)", "var(--em-export)", "var(--primary-color)", "var(--accent-color,#9c6ade)"];
    let svg = "";
    for (let i = 0; i < 5; i++) {
      const value = max - (max - min) * i / 4, yy = top + plotH * i / 4;
      svg += '<line x1="' + left + '" y1="' + yy + '" x2="' + (width - right) + '" y2="' + yy + '" stroke="var(--divider-color)"/><text x="' + (left - 8) + '" y="' + (yy + 4) + '" text-anchor="end" fill="var(--secondary-text-color)" font-size="11">' + this._format(value) + '</text>';
    }
    if (kind === "bar") {
      const group = plotW / points.length;
      const barWidth = Math.max(.15, Math.min(20, group * .72 / Math.max(1, series.length)));
      points.forEach((point, index) => series.forEach((item, seriesIndex) => {
        const value = point.values[item.entity];
        if (!Number.isFinite(value)) return;
        const bx = x(index) - group * .36 + seriesIndex * barWidth, by = y(Math.max(0, value));
        const stamp = new Date(point.start).toLocaleString("de-AT");
        svg += '<rect x="' + bx + '" y="' + by + '" width="' + Math.max(.1,barWidth*.9) + '" height="' + Math.max(1, top + plotH - by) + '" rx="2" fill="' + (item.color || colors[seriesIndex % colors.length]) + '"><title>' + this._escape(item.label) + ' · ' + stamp + ': ' + this._format(value, 3) + ' ' + unit + '</title></rect>';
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
          markers += '<circle cx="' + px + '" cy="' + py + '" r="4" fill="' + (item.color || colors[seriesIndex % colors.length]) + '" stroke="var(--card-background-color,var(--primary-background-color))" stroke-width="1.5"><title>' + this._escape(item.label) + ' · ' + stamp + ': ' + this._format(value, 2) + ' ' + unit + '</title></circle>';
        });
        svg += '<polyline points="' + coords.trim() + '" fill="none" stroke="' + (item.color || colors[seriesIndex % colors.length]) + '" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round"/>' + markers;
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
      return '<div class="legend-item"><i class="legend-dot" style="background:' + (item.color || colors[index % colors.length]) + '"></i><span><strong>' + this._escape(item.label) + '</strong><small>' + this._escape(item.entity) + ' · Zeitraum: ' + this._escape(rangeLabel) + ' · ' + label + ': ' + this._format(shown, 2) + ' ' + unit + '</small></span></div>';
    }).join("");
    return '<section class="chart-panel">' + heading + '<div class="chart-meta"><span>Zeitraum: ' + this._escape(rangeLabel) + '</span><span>' + points.length + ' Messpunkte · lokale Zeit</span></div><div class="chart-wrap"><svg class="energy-chart" viewBox="0 0 ' + width + ' ' + height + '" role="img" aria-label="' + this._escape(title) + '">' + svg + '</svg></div><div class="chart-legend">' + legend + '</div><p class="chart-hint">Mauszeiger über einen Balken oder Messpunkt bewegen, um den exakten Wert mit Datum und Uhrzeit zu sehen.</p></section>';
  }

  _donutMarkup(series, rangeLabel) {
    const valid = series.filter((item) => Number.isFinite(item.value) && item.value > 0);
    const total = valid.reduce((sum, item) => sum + item.value, 0);
    const heading = '<div class="chart-heading"><div><h3>Energieflüsse im Überblick</h3><p>Verteilung der erfassten Energiezähler im ausgewählten Zeitraum.</p></div><span class="chart-unit">kWh</span></div>';
    if (!total) return '<section class="chart-panel">' + heading + '<div class="chart-meta">' + this._escape(rangeLabel) + '</div><div class="chart-empty">Für diesen Zeitraum liegen keine positiven Energiezähleränderungen vor.</div></section>';
    const colors = ["var(--em-solar)", "var(--em-grid)", "var(--em-export)"];
    const radius = 72, circumference = 2 * Math.PI * radius;
    let offset = 0;
    const arcs = valid.map((item, index) => {
      const length = item.value / total * circumference;
      const arc = '<circle cx="100" cy="100" r="' + radius + '" fill="none" stroke="' + (item.color || colors[index % colors.length]) + '" stroke-width="24" stroke-dasharray="' + length + ' ' + (circumference - length) + '" stroke-dashoffset="' + (-offset) + '" transform="rotate(-90 100 100)"><title>' + this._escape(item.label) + ': ' + this._format(item.value, 2) + ' kWh (' + this._format(item.value / total * 100, 1) + ' %)</title></circle>';
      offset += length;
      return arc;
    }).join("");
    const legend = valid.map((item, index) => '<div class="legend-item"><i class="legend-dot" style="background:' + (item.color || colors[index % colors.length]) + '"></i><span><strong>' + this._escape(item.label) + '</strong><small>' + this._format(item.value, 2) + ' kWh · ' + this._format(item.value / total * 100, 1) + ' %</small></span></div>').join("");
    return '<section class="chart-panel">' + heading + '<div class="chart-meta">Zeitraum: ' + this._escape(rangeLabel) + '</div><div class="donut-layout"><svg viewBox="0 0 200 200" class="donut-chart" role="img" aria-label="Energieflüsse">' + arcs + '<text x="100" y="96" text-anchor="middle" class="donut-total">' + this._format(total, 1) + '</text><text x="100" y="116" text-anchor="middle" class="donut-unit">kWh gesamt</text></svg><div class="chart-legend">' + legend + '</div></div><p class="chart-hint">Die Grafik zeigt die Summe der erfassten Zähleränderungen, nicht den Hausverbrauch.</p></section>';
  }

  _statisticsChartsMarkup() {
    if (this._statisticsLoading) return '<div class="chart-empty">Home-Assistant-Statistiken werden geladen …</div>';
    const data = this._statisticsPayload;
    if (!data) return '<div class="chart-empty">Statistiken werden beim Öffnen der Historie geladen.</div>';
    if (data.error) return '<p class="chart-error">' + this._escape(data.error) + '</p>';
    const energy = [
      ...this._config.plants.filter((p) => p.energy_entity).map((p) => ({ entity: p.energy_entity, label: p.name, color:"var(--em-solar)" })),
      ...(this._config.grid.import_energy_entity ? [{ entity: this._config.grid.import_energy_entity, label: "Netzbezug", color:"var(--em-grid)" }] : []),
      ...(this._config.grid.export_energy_entity ? [{ entity: this._config.grid.export_energy_entity, label: "Netzeinspeisung", color:"var(--em-export)" }] : [])
    ];
    const power = [
      ...this._config.plants.filter((p) => p.power_entity).map((p) => ({ entity: p.power_entity, label: p.name + " · PV-Leistung", color:"var(--em-solar)" })),
      ...(this._config.grid.power_entity ? [{ entity: this._config.grid.power_entity, label: "Netzleistung", color:"var(--em-grid)" }] : []),
      ...(this._config.battery.power_entity ? [{ entity: this._config.battery.power_entity, label: "Speicherleistung", color:"var(--em-battery)" }] : [])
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
    const donut = this._donutMarkup([{ label: "PV-Erzeugung", value: pv, color:"var(--em-solar)" }, { label: "Netzbezug", value: imported, color:"var(--em-grid)" }, { label: "Netzeinspeisung", value: exported, color:"var(--em-export)" }], range);
    return summary + energyChart + powerChart + donut;
  }

  _showSaveStatus(message) {
    this._saveMessage=message;
    const status=this.shadowRoot.querySelector("#save-status") || this.shadowRoot.querySelector("#global-status");
    if(status) status.textContent=message;
  }

  _draftKey(){return this._hass?.user?.id?"ha-energy-manager-draft:"+this._hass.user.id:null;}
  _clearDraft(){try{const key=this._draftKey();if(key)sessionStorage.removeItem(key);}catch(_){}}
  _restoreDraft(){
    try{const key=this._draftKey();const saved=key&&JSON.parse(sessionStorage.getItem(key)||"null");
      if(saved&&saved.base===JSON.stringify(this._config)&&window.confirm("Ungespeicherte Einstellungen wiederherstellen?")){this._draft=saved.draft;this._dirty=true;this._saveMessage="Ungespeicherter Entwurf wiederhergestellt.";}
      else if(saved)this._clearDraft();
    }catch(_){}
  }
  _markDirty(){this._dirty=true;try{const key=this._draftKey();if(key)sessionStorage.setItem(key,JSON.stringify({base:JSON.stringify(this._config),draft:this._draft}));}catch(_){}this._showSaveStatus("Ungespeicherte Änderungen");const discard=this.shadowRoot.querySelector("#discard-config");if(discard)discard.disabled=false;}

  _setField(path, value) {
    const parts=path.split(".");
    const target=parts.slice(0,-1).reduce((obj,key)=>obj[key],this._draft);
    target[parts.at(-1)]=value;
    this._markDirty();
  }

  async _saveConfig() {
    if(this._busy || !this._draft) return;
    const invalid=[...this.shadowRoot.querySelectorAll("input,select")].find(el=>!el.checkValidity());
    const p=this._draft.price;
    if(invalid || [p.import_price,p.feedin_price,...p.tariff_profiles.map(t=>t.price_eur_kwh)].some(v=>v===""||!Number.isFinite(Number(v))||v<0||v>100)){
      invalid?.reportValidity();this._showSaveStatus("Bitte gültige Preise und Eingaben prüfen.");return;
    }
    this._busy=true;this._showSaveStatus("Speichere …");this._render();
    try {
      const payload=structuredClone(this._draft);
      payload.period=this._config.period;
      delete payload.price.tariff_profiles_json;
      const response=await this._api("/api/ha_energy_manager/config",{method:"POST",body:JSON.stringify(payload)});
      const result=await response.json();
      if(result.saved===false||!result.config)throw new Error("Keine Speicherbestätigung erhalten.");
      this._config=this._normalizeConfig(result.config);
      this._draft=structuredClone(this._config);this._dirty=false;
      this._clearDraft();
      this._saveMessage=result.warning||"Einstellungen gespeichert.";
      this._forecast=null;this._forecastError="";++this._forecastRequest;this._forecastLoading=false;
      this._storedPayload=null;this._statisticsPayload=null;
      ++this._statisticsRequestId;this._statisticsLoading=false;
    } catch(error){this._saveMessage="Nicht gespeichert: "+(error.message||"Unbekannter Fehler")+". Entwurf bleibt erhalten.";}
    finally{this._busy=false;this._render();}
  }

  async _loadStoredData() {
    if(this._storedLoading)return;
    this._storedLoading=true;
    try {
      const response=await this._api("/api/ha_energy_manager/data");
      this._storedPayload=await response.json();this._storedError="";
    } catch(error){this._storedError=error.message;this._storedPayload=null;}
    finally{this._storedLoading=false;if(["analysis","costs"].includes(this._page))this._render();}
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
