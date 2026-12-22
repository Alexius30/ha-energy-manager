/* HA Energy Manager — panel shell, version 0.6.0 */
class HaEnergyManagerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._panel = null;
    this._narrow = false;
    this._backupBusy = false;
    this._dataVisible = false;
    this._storedPayload = null;
    this._dataBusy = false;
  }

  set hass(value) {
    this._hass = value;
    this._render();
  }

  set panel(value) {
    this._panel = value;
    this._render();
  }

  set narrow(value) {
    this._narrow = value;
    this._render();
  }

  _escape(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
  }

  _sensor(entityId, label, unitFallback = "") {
    if (!entityId) {
      return { label, value: "Noch nicht konfiguriert", unit: "", missing: true };
    }
    const state = this._hass?.states?.[entityId];
    if (!state) {
      return { label, value: "Sensor nicht verfügbar", unit: "", missing: true };
    }
    if (state.state === "unknown" || state.state === "unavailable") {
      return { label, value: "Nicht verfügbar", unit: state.attributes?.unit_of_measurement || unitFallback, entity: entityId, missing: true };
    }
    const value = state.state;
    const unit = state.attributes?.unit_of_measurement || "";
    if (unitFallback && unit !== unitFallback) {
      return { label, value: "Falsche Einheit (erwartet " + unitFallback + ")", unit, entity: entityId, missing: true };
    }
    return { label, value, unit: unit || unitFallback, entity: entityId, missing: false };
  }

  _sensorMany(entityIds, label, unit) {
    if (!Array.isArray(entityIds) || entityIds.length === 0) {
      return { label, value: "Noch nicht konfiguriert", unit: "", missing: true };
    }
    const items = entityIds.map((entityId) => this._sensor(entityId, label, unit));
    if (items.some((item) => item.missing || !Number.isFinite(Number(item.value)))) {
      return { label, value: "Mindestens ein Sensor nicht verfügbar", unit, missing: true };
    }
    return {
      label,
      value: items.reduce((total, item) => total + Number(item.value), 0).toFixed(0),
      unit,
      entity: entityIds.join(", "),
      missing: false
    };
  }

  _calculatedHomePower(pv, grid, battery, entities) {
    const batteryConfigured = Boolean(entities.battery_power_entity);
    if (pv.missing || grid.missing || (batteryConfigured && battery.missing)) {
      return { label: "Hausverbrauch (berechnet)", value: "Quellsensor fehlt", unit: "", missing: true };
    }
    let gridValue = Number(grid.value);
    let batteryValue = batteryConfigured ? Number(battery.value) : 0;
    if (entities.grid_power_sign === "export_positive") gridValue *= -1;
    if (batteryConfigured && entities.battery_power_sign === "charge_positive") batteryValue *= -1;
    return {
      label: "Hausverbrauch (berechnet)",
      value: Math.max(0, Number(pv.value) + gridValue + batteryValue).toFixed(0),
      unit: "W",
      missing: false
    };
  }

  _card(item, icon) {
    return `
      <article class="metric ${item.missing ? "muted" : ""}">
        <div class="metric-top"><span class="icon">${icon}</span><span>${this._escape(item.label)}</span></div>
        <div class="value">${this._escape(item.value)} <small>${this._escape(item.unit)}</small></div>
        ${item.entity ? `<div class="entity">${this._escape(item.entity)}</div>` : ""}
      </article>`;
  }

  async _downloadBackup() {
    if (this._backupBusy) return;
    this._backupBusy = true;
    const button = this.shadowRoot?.querySelector("#backup-button");
    const status = this.shadowRoot?.querySelector("#backup-status");
    if (button) button.disabled = true;
    if (status) status.textContent = "Excel-Backup wird erstellt …";
    try {
      const token = this._hass?.auth?.data?.access_token;
      if (!token) throw new Error("Home-Assistant-Anmeldung konnte nicht gelesen werden.");
      const response = await fetch("/api/ha_energy_manager/export", {
        headers: { Authorization: `Bearer ${token}` }
      });
      if (!response.ok) throw new Error(`Export fehlgeschlagen (HTTP ${response.status}).`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "ha-energy-manager-backup.xlsx";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      if (status) status.textContent = "Excel-Backup wurde erstellt.";
    } catch (error) {
      if (status) status.textContent = error.message || "Export fehlgeschlagen.";
    } finally {
      this._backupBusy = false;
      if (button) button.disabled = false;
    }
  }

  async _loadStoredData() {
    if (this._dataBusy) return;
    this._dataBusy = true;
    const status = this.shadowRoot?.querySelector("#data-status");
    if (status) status.textContent = "Gespeicherte Daten werden geladen …";
    try {
      const token = this._hass?.auth?.data?.access_token;
      if (!token) throw new Error("Home-Assistant-Anmeldung konnte nicht gelesen werden.");
      const response = await fetch("/api/ha_energy_manager/data", {
        headers: { Authorization: `Bearer ${token}` }
      });
      if (!response.ok) throw new Error(`Daten konnten nicht geladen werden (HTTP ${response.status}).`);
      this._storedPayload = await response.json();
      this._renderStoredData();
    } catch (error) {
      if (status) status.textContent = error.message || "Daten konnten nicht geladen werden.";
    } finally {
      this._dataBusy = false;
    }
  }

  _renderStoredData() {
    const target = this.shadowRoot?.querySelector("#stored-data-content");
    if (!target || !this._storedPayload) return;
    const { summary, data } = this._storedPayload;
    const rows = [
      ["Tageswerte", summary.daily_count, data.daily_totals],
      ["Messpunkt-Baselines", summary.baseline_count, data.meter_baselines],
      ["Tarifverlauf", summary.tariff_count, data.tariff_history],
      ["Einspeisevergütung", summary.feed_in_count, data.feed_in_history],
      ["Rechnungen", summary.invoice_count, data.invoices]
    ];
    const pretty = (value) => this._escape(JSON.stringify(value, null, 2));
    target.innerHTML = `
      <div class="data-summary">
        <article class="metric"><div class="metric-top">Datenumfang (JSON)</div><div class="value">${summary.storage_kib} <small>KiB</small></div></article>
        <article class="metric"><div class="metric-top">Gespeicherte Tage</div><div class="value">${summary.daily_count}</div></article>
        <article class="metric"><div class="metric-top">Baselines</div><div class="value">${summary.baseline_count}</div></article>
        <article class="metric"><div class="metric-top">Tarife / Vergütung / Rechnungen</div><div class="value">${summary.tariff_count} / ${summary.feed_in_count} / ${summary.invoice_count}</div></article>
      </div>
      ${rows.map(([label, count, value], index) => `
        <details class="data-group" ${index === 0 ? "open" : ""}>
          <summary>${label} <span>${count} Einträge</span></summary>
          <pre>${pretty(value)}</pre>
        </details>`).join("")}
      <p class="data-footnote">Die Anzeige enthält ausschließlich Daten des HA Energy Managers. Quelle: eigener Home-Assistant-Store.</p>`;
  }

  _render() {
    if (!this.shadowRoot || !this._hass || !this._panel) return;
    const config = this._panel.config || {};
    const entities = config.entities || {};
    const pvPower = this._sensorMany(entities.pv_power_entities, "PV-Gesamtleistung", "W");
    const gridPower = this._sensor(entities.grid_power_entity, "Netzleistung", "W");
    const batteryPower = this._sensor(entities.battery_power_entity, "Speicherleistung", "W");
    const homePower = this._calculatedHomePower(pvPower, gridPower, batteryPower, entities);
    const cards = [
      pvPower,
      gridPower,
      batteryPower,
      homePower,
      this._sensor(entities.battery_soc_entity, "Speicher-Ladezustand", "%"),
      this._sensorMany(entities.pv_energy_entities, "PV-Energie", "kWh"),
      this._sensor(entities.grid_import_energy_entity, "Netzbezug", "kWh"),
      this._sensor(entities.grid_export_energy_entity, "Netzeinspeisung", "kWh")
    ];
    const configured = cards.filter((item) => !item.missing).length;
    const title = this._escape(config.display_name || "HA Energy Manager");

    this.shadowRoot.innerHTML = `
      <style>
        :host { display:block; min-height:100%; color:var(--primary-text-color); background:var(--primary-background-color); }
        * { box-sizing:border-box; }
        .page { max-width:1440px; margin:0 auto; padding:clamp(18px,3vw,34px); }
        .hero { display:flex; align-items:center; justify-content:space-between; gap:18px; flex-wrap:wrap; margin-bottom:26px; }
        .eyebrow { color:var(--secondary-text-color); font-size:12px; font-weight:700; letter-spacing:.12em; text-transform:uppercase; }
        h1 { margin:5px 0 0; font-size:clamp(26px,3vw,36px); font-weight:650; letter-spacing:-.03em; }
        .status { display:flex; align-items:center; gap:9px; border:1px solid var(--divider-color); border-radius:999px; padding:9px 14px; color:var(--secondary-text-color); font-size:13px; }
        .dot { width:8px; height:8px; border-radius:50%; background:var(--success-color,#43a047); }
        .section-title { margin:0 0 13px; font-size:17px; font-weight:600; }
        .grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:14px; }
        .metric { min-width:0; border:1px solid var(--divider-color); border-radius:16px; padding:18px; background:var(--card-background-color,var(--secondary-background-color)); box-shadow:var(--ha-card-box-shadow,none); }
        .metric-top { display:flex; align-items:center; gap:9px; color:var(--secondary-text-color); font-size:13px; }
        .icon { color:var(--primary-color); font-size:18px; }
        .value { margin-top:17px; font-size:clamp(21px,2.4vw,30px); font-weight:650; letter-spacing:-.03em; overflow-wrap:anywhere; }
        .value small { color:var(--secondary-text-color); font-size:13px; font-weight:500; letter-spacing:0; }
        .entity { margin-top:9px; color:var(--secondary-text-color); font-size:11px; overflow-wrap:anywhere; }
        .muted .value { color:var(--secondary-text-color); font-size:15px; font-weight:500; letter-spacing:0; }
        .notice { margin-top:24px; padding:18px 20px; border:1px solid var(--divider-color); border-radius:16px; background:var(--secondary-background-color); }
        .notice h2 { margin:0 0 7px; font-size:15px; }
        .notice p { margin:0; color:var(--secondary-text-color); font-size:13px; line-height:1.55; }
        .backup { margin-top:18px; display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
        .backup button { border:0; border-radius:10px; padding:11px 16px; background:var(--primary-color); color:var(--text-primary-color,#fff); font:inherit; font-weight:600; cursor:pointer; }
        .backup button:disabled { opacity:.6; cursor:wait; }
        #backup-status { color:var(--secondary-text-color); font-size:13px; }
        .data-toggle { margin-top:18px; border:1px solid var(--divider-color); border-radius:10px; padding:10px 14px; background:var(--card-background-color); color:var(--primary-text-color); font:inherit; cursor:pointer; }
        .data-panel { margin-top:14px; }
        .data-summary { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; }
        .data-group { margin-top:12px; border:1px solid var(--divider-color); border-radius:12px; padding:14px 16px; background:var(--card-background-color); }
        .data-group summary { cursor:pointer; font-weight:600; }
        .data-group summary span { float:right; color:var(--secondary-text-color); font-size:12px; font-weight:400; }
        .data-group pre { white-space:pre-wrap; overflow-wrap:anywhere; max-height:420px; overflow:auto; font-size:12px; line-height:1.5; color:var(--secondary-text-color); }
        .data-footnote { color:var(--secondary-text-color); font-size:12px; }
        .footer { margin-top:22px; color:var(--secondary-text-color); font-size:12px; }
        @media(max-width:850px) { .grid { grid-template-columns:repeat(2,minmax(0,1fr)); } }
        @media(max-width:520px) { .page { padding:16px; } .grid { grid-template-columns:1fr; } .metric { padding:16px; } }
      </style>
      <main class="page">
        <header class="hero">
          <div><div class="eyebrow">Dein Energie-Dashboard</div><h1>${title}</h1></div>
          <div class="status"><span class="dot"></span> Integration geladen · ${configured}/8 Messwerte verfügbar</div>
        </header>
        <section>
          <h2 class="section-title">Energie in Echtzeit</h2>
          <div class="grid">
            ${this._card(cards[0], "☀")}
            ${this._card(cards[1], "↔")}
            ${this._card(cards[2], "▣")}
            ${this._card(cards[3], "⌂")}
            ${this._card(cards[4], "%")}
            ${this._card(cards[5], "▤")}
            ${this._card(cards[6], "↓")}
            ${this._card(cards[7], "↑")}
          </div>
        </section>
        <section class="backup">
          <button id="configure-button" type="button">Sensoren verwalten / ergänzen</button>
          <span>Weitere PV-Anlagen, Speicher und Zähler können jederzeit ergänzt werden.</span>
        </section>
        <section class="backup">
          <button id="backup-button" type="button">Excel-Backup herunterladen</button>
          <span id="backup-status" role="status">Sichert den aktuell gespeicherten Datenstand als .xlsx.</span>
        </section>
        <section>
          <button class="data-toggle" id="data-toggle" type="button">${this._dataVisible ? "Gespeicherte Daten ausblenden" : "Gespeicherte Daten anzeigen"}</button>
          <div class="data-panel" id="stored-data-content" ${this._dataVisible ? "" : "hidden"}></div>
          <p id="data-status" role="status" class="footer">${this._dataVisible ? "Datenübersicht wird geladen." : ""}</p>
        </section>
        <section class="notice">
          <h2>Grundversion ist aktiv</h2>
          <p>PV-Leistungen mehrerer Anlagen werden addiert. Der Hausverbrauch wird aus PV-Leistung, Netzleistung und Speicherleistung berechnet. Vorzeichen: Netz positiv = Bezug, Speicher positiv = Entladen (beides in den Einstellungen umkehrbar). Es werden keine Geräte geschaltet und keine Ladevorgänge gestartet.</p>
        </section>
        <div class="footer">HA Energy Manager · Datenquelle: Home Assistant</div>
      </main>`;
    this.shadowRoot.querySelector("#backup-button")?.addEventListener("click", () => this._downloadBackup());
    this.shadowRoot.querySelector("#configure-button")?.addEventListener("click", () => {
      window.location.assign("/config/integrations/integration/ha_energy_manager");
    });
    this.shadowRoot.querySelector("#data-toggle")?.addEventListener("click", () => {
      this._dataVisible = !this._dataVisible;
      this._render();
      if (this._dataVisible) {
        if (this._storedPayload) this._renderStoredData();
        else this._loadStoredData();
      }
    });
    if (this._dataVisible && this._storedPayload) this._renderStoredData();
  }
}

if (!customElements.get("ha-energy-manager-panel")) {
  customElements.define("ha-energy-manager-panel", HaEnergyManagerPanel);
}
