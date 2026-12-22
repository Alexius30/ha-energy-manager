/* HA Energy Manager — panel shell, version 0.7.0 */
class HaEnergyManagerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._panel = null;
    this._config = null;
    this._entities = [];
    this._storedPayload = null;
    this._settingsOpen = false;
    this._dataVisible = false;
    this._busy = false;
    this._loading = false;
    const today = new Date();
    this._historyDate = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
    this._customStart = this._historyDate;
    this._customEnd = this._historyDate;
    this._saveMessage = "";
  }

  set hass(value) {
    this._hass = value;
    if (!this._loading && !this._config) this._loadInitial();
    else if (!this.shadowRoot.activeElement || !["INPUT", "SELECT", "TEXTAREA"].includes(this.shadowRoot.activeElement.tagName)) this._render();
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
      const [configResponse, entitiesResponse] = await Promise.all([
        this._api("/api/ha_energy_manager/config"),
        this._api("/api/ha_energy_manager/entities")
      ]);
      const configPayload = await configResponse.json();
      const entitiesPayload = await entitiesResponse.json();
      this._entities = entitiesPayload.entities || [];
      this._config = this._normalizeConfig(configPayload.config || {});
      this._render();
    } catch (error) {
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
      theme: config.theme || "ha",
      period: config.period || "day"
    };
  }

  _sensor(entityId, label, unit) {
    if (!entityId) return { label, value: "Nicht konfiguriert", unit, missing: true };
    const state = this._hass?.states?.[entityId];
    if (!state || ["unknown", "unavailable"].includes(state.state)) {
      return { label, value: "Nicht verfügbar", unit, entity: entityId, missing: true };
    }
    const actualUnit = state.attributes?.unit_of_measurement || "";
    if (actualUnit !== unit) return { label, value: `Falsche Einheit (erwartet ${unit})`, unit: actualUnit, entity: entityId, missing: true };
    const number = Number(state.state);
    if (!Number.isFinite(number)) return { label, value: "Ungültiger Wert", unit, entity: entityId, missing: true };
    return { label, value: number, unit, entity: entityId, missing: false };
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

  _entityOptions(unit, selected, label = "Nicht ausgewählt") {
    const options = this._entities.filter((item) => item.unit === unit);
    return `<option value="">${label}</option>` + options.map((item) =>
      `<option value="${this._escape(item.entity_id)}" ${item.entity_id === selected ? "selected" : ""}>${this._escape(item.name)} · ${this._escape(item.entity_id)}</option>`
    ).join("");
  }

  _field(label, field, unit, selected, extra = "") {
    return `<label class="field"><span>${label}</span><select data-field="${field}" ${extra}>${this._entityOptions(unit, selected)}</select></label>`;
  }

  _plantEditor(plant, index) {
    return `<article class="plant-edit">
      <div class="plant-head"><strong>PV-Anlage ${index + 1}</strong><button type="button" class="danger small" data-remove-plant="${index}">Entfernen</button></div>
      <label class="field"><span>Name der Anlage</span><input data-field="plants.${index}.name" maxlength="64" value="${this._escape(plant.name)}"></label>
      ${this._field("Leistungssensor (W)", `plants.${index}.power_entity`, "W", plant.power_entity)}
      ${this._field("Energiezähler (kWh)", `plants.${index}.energy_entity`, "kWh", plant.energy_entity)}
    </article>`;
  }

  _settingsMarkup() {
    if (!this._settingsOpen) return "";
    const c = this._config;
    return `<section class="settings panel">
      <div class="section-head"><div><div class="eyebrow">Konfiguration</div><h2>Sensoren & Anlagen verwalten</h2></div><button id="close-settings" class="quiet" type="button">Schließen</button></div>
      <p class="hint">Die Sensorzuordnung wird hier im Energy Manager gespeichert. Es ist kein Wechsel in die Home-Assistant-Integrationsverwaltung nötig.</p>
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
      <div class="subsection"><h3>Dashboard-Design</h3>
        <label class="field"><span>Farbschema</span><select data-field="theme">
          <option value="ha" ${c.theme === "ha" ? "selected" : ""}>Home Assistant (automatisch)</option>
          <option value="dark" ${c.theme === "dark" ? "selected" : ""}>Dunkel</option>
          <option value="light" ${c.theme === "light" ? "selected" : ""}>Hell</option>
          <option value="blue" ${c.theme === "blue" ? "selected" : ""}>Blau</option>
          <option value="green" ${c.theme === "green" ? "selected" : ""}>Grün</option>
        </select></label>
      </div>
      <div class="actions"><span id="save-status" role="status">${this._escape(this._saveMessage)}</span><button id="save-config" type="button">Einstellungen speichern</button></div>
    </section>`;
  }

  _historyMarkup() {
    if (!this._dataVisible) return "";
    const daily = this._storedPayload?.data?.daily_totals || {};
    const period = this._config.period;
    const date = this._historyDate;
    const [year, month] = date.split("-").map(Number);
    const entries = Object.entries(daily).filter(([key]) => {
      if (period === "day") return key === date;
      if (period === "month") return key.startsWith(`${year}-${String(month).padStart(2, "0")}`);
      if (period === "year") return key.startsWith(`${year}-`);
      return key >= this._customStart && key <= this._customEnd;
    }).sort(([a], [b]) => a.localeCompare(b));
    const totals = entries.reduce((acc, [, value]) => {
      acc.pv += Number(value.pv_production_kwh || 0);
      acc.import += Number(value.grid_import_kwh || 0);
      acc.export += Number(value.grid_export_kwh || 0);
      return acc;
    }, { pv: 0, import: 0, export: 0 });
    const label = period === "day" ? "Tageswerte" : period === "month" ? "Monatssumme" : period === "year" ? "Jahressumme" : "Zeitraumsumme";
    const rows = entries.map(([key, value]) => `<tr><td>${key}</td><td>${this._format(Number(value.pv_production_kwh || 0))}</td><td>${this._format(Number(value.grid_import_kwh || 0))}</td><td>${this._format(Number(value.grid_export_kwh || 0))}</td></tr>`).join("");
    return `<section class="panel history">
      <div class="section-head"><div><div class="eyebrow">Historie</div><h2>Energieverlauf</h2></div></div>
      <div class="filters">
        <label class="field"><span>Ansicht</span><select id="period-select">
          <option value="day" ${period === "day" ? "selected" : ""}>Täglich</option>
          <option value="month" ${period === "month" ? "selected" : ""}>Monatlich</option>
          <option value="year" ${period === "year" ? "selected" : ""}>Jährlich</option>
          <option value="custom" ${period === "custom" ? "selected" : ""}>Benutzerdefiniert</option>
        </select></label>
        ${period !== "custom" ? `<label class="field"><span>${period === "day" ? "Tag auswählen" : period === "month" ? "Monat auswählen" : "Jahr auswählen"}</span><input id="history-date" type="date" value="${date}"></label>` : `
          <label class="field"><span>Von</span><input id="custom-start" type="date" value="${this._customStart}"></label>
          <label class="field"><span>Bis</span><input id="custom-end" type="date" value="${this._customEnd}"></label>`}
      </div>
      <div class="history-summary"><article><span>PV-Erzeugung</span><strong>${this._format(totals.pv)} kWh</strong></article><article><span>Netzbezug</span><strong>${this._format(totals.import)} kWh</strong></article><article><span>Einspeisung</span><strong>${this._format(totals.export)} kWh</strong></article></div>
      <div class="table-wrap"><table><thead><tr><th>Datum</th><th>PV (kWh)</th><th>Bezug (kWh)</th><th>Einspeisung (kWh)</th></tr></thead><tbody>${rows || '<tr><td colspan="4">Für diesen Zeitraum sind noch keine lokalen Tageswerte vorhanden.</td></tr>'}</tbody></table></div>
      <p class="hint">Diese Ansicht nutzt aktuell die lokal gespeicherten Tagesaggregate. Die InfluxDB-Historie wird bewusst erst in einer späteren Entwicklungsphase ergänzt.</p>
    </section>`;
  }

  _render() {
    if (!this.shadowRoot || !this._hass || !this._panel) return;
    if (!this._config) {
      this.shadowRoot.innerHTML = `<main class="page"><section class="panel"><h2>HA Energy Manager</h2><p>${this._escape(this._loadError || "Konfiguration wird geladen …")}</p><button id="retry-load" type="button">Erneut versuchen</button></section></main>`;
      this.shadowRoot.querySelector("#retry-load")?.addEventListener("click", () => { this._loadError = ""; this._loadInitial(); });
      return;
    }
    const m = this._powerMetrics();
    const available = [m.pv, m.grid, m.battery, m.home, m.soc, m.pvEnergy].filter((x) => !x.missing).length;
    const theme = this._config.theme;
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
        .metric,.panel,.plant-card{border:1px solid var(--divider-color);border-radius:16px;background:var(--card-background-color,var(--secondary-background-color));box-shadow:var(--ha-card-box-shadow,none)}
        .metric{padding:17px;min-width:0}.metric-top{display:flex;gap:8px;align-items:center;color:var(--secondary-text-color);font-size:13px}.icon{color:var(--primary-color);font-size:18px}
        .value{font-size:clamp(21px,2.2vw,29px);font-weight:650;margin-top:16px;overflow-wrap:anywhere}.value small{font-size:12px;color:var(--secondary-text-color);font-weight:500}.entity{font-size:11px;color:var(--secondary-text-color);margin-top:7px;overflow-wrap:anywhere}.muted .value{font-size:14px;color:var(--secondary-text-color);font-weight:500}
        .panel{padding:19px;margin-top:18px}.plants{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-top:12px}.plant-card{padding:15px}.plant-title{font-weight:650}.plant-values{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:14px}.plant-values span,.history-summary span{display:block;color:var(--secondary-text-color);font-size:12px}.plant-values strong{display:block;margin-top:5px;font-size:17px;overflow-wrap:anywhere}
        button{border:0;border-radius:10px;padding:10px 14px;background:var(--primary-color);color:var(--text-primary-color,#fff);font:inherit;font-weight:600;cursor:pointer}button.secondary{background:var(--secondary-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color)}button.quiet{background:transparent;color:var(--primary-text-color);border:1px solid var(--divider-color)}button.danger{background:transparent;color:var(--error-color,#c62828);border:1px solid var(--divider-color)}button.small{font-size:12px;padding:7px 10px}
        .toolbar{display:flex;gap:10px;flex-wrap:wrap;margin-top:17px}.settings .hint{line-height:1.5}.compact{margin:20px 0 10px}.plant-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px}.plant-edit{border:1px solid var(--divider-color);border-radius:12px;padding:14px;background:var(--secondary-background-color)}.plant-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}.subsection{border-top:1px solid var(--divider-color);margin-top:20px;padding-top:18px;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}.subsection h3{grid-column:1/-1}
        .field{display:flex;flex-direction:column;gap:6px;min-width:0;font-size:13px;color:var(--secondary-text-color)}input,select{width:100%;min-height:40px;border:1px solid var(--divider-color);border-radius:9px;padding:8px 10px;background:var(--input-fill-color,var(--primary-background-color));color:var(--primary-text-color);font:inherit}
        .actions{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-top:20px}#save-status{font-size:13px;color:var(--secondary-text-color)}.empty{color:var(--secondary-text-color);font-size:13px}
        .filters{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}.filters .field{min-width:190px}.history-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-bottom:14px}.history-summary article{padding:13px;border-radius:11px;background:var(--secondary-background-color)}.history-summary strong{display:block;font-size:20px;margin-top:5px}
        .table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:right;padding:10px;border-bottom:1px solid var(--divider-color);white-space:nowrap}th:first-child,td:first-child{text-align:left}th{color:var(--secondary-text-color);font-weight:600}
        .theme-dark{--primary-background-color:#111827;--card-background-color:#1f2937;--secondary-background-color:#172033;--primary-text-color:#f3f4f6;--secondary-text-color:#aab4c4;--divider-color:#374151}
        .theme-light{--primary-background-color:#f5f7fa;--card-background-color:#fff;--secondary-background-color:#edf1f5;--primary-text-color:#1f2937;--secondary-text-color:#64748b;--divider-color:#dbe2ea}
        .theme-blue{--primary-background-color:#101d31;--card-background-color:#192c46;--secondary-background-color:#14243a;--primary-text-color:#edf5ff;--secondary-text-color:#a9bfd8;--divider-color:#304762;--primary-color:#4b9be8}
        .theme-green{--primary-background-color:#12221d;--card-background-color:#1b332a;--secondary-background-color:#172a23;--primary-text-color:#edf8f1;--secondary-text-color:#b1c9ba;--divider-color:#345344;--primary-color:#52ad78}
        .theme-dark{--primary-color:#60a5fa}.theme-light{--primary-color:#2879c7}
        @media(max-width:850px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:540px){.grid{grid-template-columns:1fr}.page{padding:14px}.history-summary{grid-template-columns:1fr}.plant-values{grid-template-columns:1fr 1fr}}
      </style>
      <main class="page theme-${theme}">
        <header class="hero"><div><div class="eyebrow">Dein Energie-Dashboard</div><h1>${this._escape(this._config.display_name)}</h1></div><div class="status"><span class="dot"></span> Integration geladen · ${available}/6 Messwerte verfügbar</div></header>
        <section><h2 class="section-title">Energie in Echtzeit</h2><div class="grid">
          ${this._card(m.pv,"☀")}${this._card(m.grid,"↔")}${this._card(m.battery,"▣")}${this._card(m.home,"⌂")}
          ${this._card(m.soc,"%")}${this._card(m.pvEnergy,"▤")}
          ${this._card(this._sensor(this._config.grid.import_energy_entity,"Netzbezug","kWh"),"↓")}
          ${this._card(this._sensor(this._config.grid.export_energy_entity,"Netzeinspeisung","kWh"),"↑")}
        </div></section>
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
      const update = () => this._setField(field.dataset.field, field.value);
      field.addEventListener(field.tagName === "INPUT" ? "input" : "change", update);
    });
    this.shadowRoot.querySelector("#save-config")?.addEventListener("click", () => this._saveConfig());
    this.shadowRoot.querySelector("#history-button")?.addEventListener("click", async () => {
      this._dataVisible = !this._dataVisible;
      if (this._dataVisible && !this._storedPayload) await this._loadStoredData();
      this._render();
    });
    this.shadowRoot.querySelector("#period-select")?.addEventListener("change", (event) => {
      this._config.period = event.target.value; this._saveConfig(true);
    });
    this.shadowRoot.querySelector("#history-date")?.addEventListener("change", (event) => {
      this._historyDate = event.target.value; this._render();
    });
    this.shadowRoot.querySelector("#custom-start")?.addEventListener("change", (event) => {
      this._customStart = event.target.value; this._render();
    });
    this.shadowRoot.querySelector("#custom-end")?.addEventListener("change", (event) => {
      this._customEnd = event.target.value; this._render();
    });
    this.shadowRoot.querySelector("#backup-button")?.addEventListener("click", () => this._downloadBackup());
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
      const response = await this._api("/api/ha_energy_manager/config", {
        method: "POST", body: JSON.stringify(this._config)
      });
      const result = await response.json();
      this._config = this._normalizeConfig(result.config);
      this._saveMessage = silent ? "" : "Einstellungen gespeichert.";
      this._loadError = "";
      if (!silent) this._settingsOpen = true;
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
