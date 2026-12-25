"""Read-only readiness checks shared by settings and future charging programs."""
try:
    from .ev_state import point_state
    from .entity_bindings import FIELDS, field, read_binding, validate_binding, state_options, unit_matches
except ImportError:
    from ev_state import point_state
    from entity_bindings import FIELDS, field, read_binding, validate_binding, state_options, unit_matches

RANK = {"ready": 0, "offline": 1, "missing": 2, "invalid": 3}


def configuration_checks(config, get_state, has_service=None):
    def item(label, status, detail="", solution=""):
        return {"label": label, "status": status, "detail": detail,
                "solution": solution or ({"missing":"Passende vorhandene HA-Entität oder technischen Wert zuordnen.",
                  "offline":"Entität in HA prüfen, Gerät verbinden und Werte aktualisieren.",
                  "invalid":"Zuordnung und gemeldeten Wert in den Einstellungen überprüfen."}.get(status,""))}

    def ref(label, entity, spec, mapping=None):
        if not entity:
            return item(label, "missing", "Entität fehlt", "Im ausgewählten HA-Gerät "+"/".join(spec["domains"])+(" mit Einheit "+"/".join(spec.get("accepted_units",[spec["unit"]])) if spec["unit"] else "")+" wählen. Falls ausgeblendet, in HA aktivieren.")
        if entity.split(".")[0] not in spec["domains"]:
            return item(label, "invalid", "Falscher Entitätstyp: "+entity,"Erlaubt: "+", ".join(spec["domains"]))
        state = get_state(entity)
        if state is None:
            return item(label, "offline", "Entität nicht verfügbar: " + entity)
        if spec["unit"] and not unit_matches(state,spec,entity):
            return item(label, "invalid", f"{entity}: {state.attributes.get('unit_of_measurement','keine Einheit')} statt {spec['unit']}","Einheit in HA auf "+spec["unit"]+" einstellen oder passende Entität auswählen.")
        if spec["modes"] and not mapping and not ({"yes", "no"}.issubset(spec["modes"]) and entity.split(".")[0] in ("switch", "binary_sensor")):
            return item(label, "missing", "Statuswerte fehlen · aktuell: "+state.state,"In der Entitätszuordnung die HA-Optionen den Zuständen zuordnen: "+", ".join(map(str,state_options(state,entity.split(".")[0]))) )
        if spec["modes"] and {"yes", "no"}.issubset(spec["modes"]) and mapping and not {"yes", "no"}.issubset(mapping) and not (spec.get("fault_enum") and mapping.get("no")):
            return item(label, "missing", "Ja- und Nein-Zustand zuordnen")
        try:
            validate_binding({"entity_id":entity,"mapping":mapping or {}},spec,get_state,allow_incomplete=True)
        except (ValueError,TypeError):
            return item(label,"invalid",f"{entity}: Statuszuordnung oder Wertebereich ungültig","Vorhandene Optionen prüfen: "+", ".join(map(str,state_options(state,entity.split(".")[0]))))
        if spec["control"] and has_service:
            domain = entity.split(".")[0]
            services = {"switch":("turn_on","turn_off"),"select":("select_option",),"number":("set_value",),"button":("press",)}.get(domain,())
            if not services or not all(has_service(domain, service) for service in services):
                return item(label,"invalid",entity+": HA-Aktion nicht verfügbar","Unter Entwicklerwerkzeuge → Aktionen prüfen: "+", ".join(domain+"."+service for service in services))
        r = read_binding({"entity_id":entity,"mapping":mapping or {}},spec,get_state)
        if r["quality"] == "valid":
            return item(label, "ready", entity+" · "+str(r["value"])+( (" "+spec["unit"]) if spec["unit"] else ""))
        if r["quality"] in ("unavailable","unknown"):
            return item(label, "offline", f"{entity}: "+("HA meldet "+state.state),"Gerät und HA-Integration prüfen; auf einen aktuellen Messwert warten.")
        return item(label, "invalid", f"{entity}: HA-Wert {state.state!r} ({r['quality']})","Statuszuordnung für diesen Originalwert ergänzen oder passenden Messsensor wählen.")

    def combine(label, checks, page):
        return {"label":label,"status":max((i["status"] for i in checks),key=RANK.get,default="missing"),
                "checks":checks,"page":page}

    def technical(d, key, label):
        return item(label, "missing" if d.get(key) in (None,"") else "ready",str(d.get(key) or "Nicht angegeben"),"Herstellerangabe unter Technische Eigenschaften eintragen." if d.get(key) in (None,"") else "")

    def ev_ref(d, kind, role):
        b = d.get("bindings", {}).get(role, {})
        spec = FIELDS[kind][role]
        result = ref(spec["label"], b.get("entity_id"), spec, b.get("mapping"))
        return {**result,"entity_id":b.get("entity_id"),"role":role,"device_id":d.get("id"),"page":"ev"}

    def meter(obj, key, label, unit):
        return ref(label, obj.get(key), field(label,unit=unit))

    grid = config.get("grid", {})
    battery = config.get("battery", {})
    plants = config.get("plants", [])
    ev = config.get("ev", {})
    pv_power = [meter(p,"power_entity",p["name"]+" · Leistung","W") for p in plants] or [item("PV-Anlage","missing")]
    grid_power = meter(grid,"power_entity","Netzleistung","W")
    battery_power = meter(battery,"power_entity","Speicherleistung","W")
    battery_soc = meter(battery,"soc_entity","Speicher-SoC","%")
    groups = [combine("Stromnetz",[grid_power,meter(grid,"import_energy_entity","Netzbezug","kWh"),meter(grid,"export_energy_entity","Netzeinspeisung","kWh")],"sensors")]
    groups += [combine(p["name"],[meter(p,"power_entity","Erzeugungsleistung","W"),meter(p,"energy_entity","Erzeugungszähler","kWh")],"pv") for p in plants]
    if not plants:
        groups.append(combine("PV",[item("Keine PV-Anlage eingerichtet","missing")],"pv"))
    if battery.get("power_entity") or battery.get("soc_entity") or battery.get("ha_device_ids"):
        groups.append(combine("Hausspeicher",[battery_power,battery_soc],"sensors"))
    else:
        groups.append({"label":"Hausspeicher","status":"not_required","checks":[],"page":"sensors"})
    price = config.get("price", {})
    tariff = meter(price,"price_entity","Aktueller Preissensor","€/kWh") if price.get("source")=="ha_entity" else item("Preisquelle","ready" if price.get("source")=="manual" else "missing")
    groups.append(combine("Stromtarife",[tariff],"price"))
    vehicles = {v["id"]:v for v in ev.get("vehicles",[]) if v.get("enabled",True)}
    points = [p for p in ev.get("charge_points",[]) if p.get("enabled",True)]
    for v in ev.get("vehicles",[]):
        capacity = technical(v,"capacity_kwh","Nutzbare Batteriekapazität (kWh)")
        checks=[ev_ref(v,"vehicles","soc"),capacity]
        if "renault" in v.get("manufacturer","").lower():
            eid=v.get("bindings",{}).get("start_charge",{}).get("entity_id","")
            if not eid.startswith("button.") or getattr(get_state(eid),"state","unavailable")=="unavailable":
                checks.append(item("Renault-Startbutton","missing","Startaktion fehlt","Ladevorgang starten zuordnen"))
        if (v.get("efficiency") or 90)<50:
            checks.append(item("Ladewirkungsgrad","invalid","Unplausibel niedrig","Prozentwert prüfen"))
        groups.append(combine(v["name"],checks,"ev"))
    # A physical actuator may not be shared by independent charge points.
    ownership = {}
    for p in points:
        for role, binding in p.get("bindings", {}).items():
            if role in ("enable","set_current","set_phase","set_power") and binding.get("entity_id"):
                ownership.setdefault(binding["entity_id"],set()).add(p["id"])
    programs = []
    for p in ev.get("charge_points",[]):
        power = ev_ref(p,"charge_points","power")
        enable = ev_ref(p,"charge_points","enable")
        current = ev_ref(p,"charge_points","set_current")
        derived=point_state(p,get_state)
        bounds=derived["limits"]
        limits=[item("Ladestrom · Gerätegrenzen","ready",f"{bounds['min']}–{bounds['max']} A, Schritt {bounds['step']} A") if bounds else
                item("Ladestrom · Gerätegrenzen","missing","Keine gültigen HA-Grenzen oder manueller Bereich widerspricht HA.","number-Entität mit min/max/step oder select mit eindeutigen A-Optionen wählen; manuelle Werte ggf. leeren.")]
        phase=ev_ref(p,"charge_points","set_phase")
        phase_raw=phase
        mapping=p.get("bindings",{}).get("set_phase",{}).get("mapping",{})
        expected=set(mapping)
        phase_measurements=[ev_ref(p,"charge_points",f"current_l{i}") for i in range(1,4)]
        if derived["active_phases"] is None and all(c["status"]=="ready" for c in phase_measurements):
            phase_measurements.append(item("Phasenerkennung","invalid","L1, L2, L3 müssen getrennte Stromquellen sein."))
        if phase["status"]=="ready" and any(c["status"]!="ready" for c in phase_measurements):
            missing_phase=next(c for c in phase_measurements if c["status"]!="ready")
            phase_raw=item("Phasenprüfung",missing_phase["status"],missing_phase["label"]+": "+missing_phase["detail"],"Drei separate tatsächliche Phasenstrommessungen (A) zuordnen.")
        if not ("automatic" in mapping or {"single_phase","three_phase"}.issubset(mapping)):
            phase=item("Phasenumschaltung","missing","Automatik oder beide umschaltbaren Modi fehlen","Vorhandene HA-Optionen für Automatik bzw. einzelne Phasen zuordnen.")
        if p not in points:
            groups.append(combine(p["name"],[power,enable,current,*limits],"ev"))
            continue
        v=vehicles.get(p.get("selected_vehicle_id") or p.get("default_vehicle_id"))
        soc=ev_ref(v,"vehicles","soc") if v else item("Fahrzeug-SoC","missing","Fahrzeug zuordnen")
        cap=technical(v,"capacity_kwh","Nutzbare Batteriekapazität (kWh)") if v else item("Batteriekapazität","missing")
        status_binding=p.get("bindings",{}).get("status",{})
        status_entity=status_binding.get("entity_id","")
        status_state=get_state(status_entity) if status_entity else None
        status_map=status_binding.get("mapping",{})
        options = state_options(status_state,"sensor") if status_state else []
        # Native go-e states: Idle = no car; WaitCar = waiting for connected vehicle.
        goe_enum = {"Idle","WaitCar","Charging"}.issubset(options) or ("go_echarger" in status_entity and status_state and status_state.state in ("Idle","WaitCar","Charging","Complete","Error"))
        def mapped(mode, raw):
            value=status_map.get(mode)
            return raw in (value if isinstance(value,list) else [value])
        wrong_goe = goe_enum and (not mapped("disconnected","Idle") or not mapped("waiting","WaitCar"))
        connection=ev_ref(p,"charge_points","status" if status_entity else "connected")
        if derived["connected"] is not None and not wrong_goe and connection["status"]=="ready":
            connection=item("Fahrzeug verbunden","ready","Verbunden" if derived["connected"] else "Nicht verbunden (Laden nur nach Anstecken)")
        elif connection["status"]=="ready":
            connection=item("Fahrzeug verbunden","invalid","Zustand nicht eindeutig ableitbar","Originalwerte des Ladestatus vollständig zuordnen.")
        if wrong_goe:
            connection=item("go-e Fahrzeugstatus","invalid","Idle und WaitCar sind falsch/noch nicht zugeordnet","Idle → Nicht verbunden; WaitCar → Wartet; Charging → Lädt; Complete → Abgeschlossen; Error → Fehler.")
        history=[power,connection]
        conflicts = [item("Steuerentität","invalid","Mehrere Ladepunkte verwenden "+entity) for entity, owners in ownership.items() if p["id"] in owners and len(owners)>1]
        safety=[]
        if derived["fault"]:
            safety.append(item("Fehlerstatus","invalid","Wallbox meldet Störung"))
        if derived["conflict"]:
            safety.append(item("Wallbox-Status","invalid","Verbindung und Leistungs-/Statusmessung widersprechen einander."))
        if derived["available"] is False and not derived["fault"]:
            safety.append(item("Wallbox-Status","invalid","Wallbox nicht betriebsbereit"))
        # Optional unknown diagnostics are not equivalent to a known fault.
        # They are shown in settings/live readings, not required for basic readiness.
        if p.get("bindings",{}).get("available",{}).get("entity_id") and derived["readings"]["available"]["quality"]!="valid":
            safety.append(ev_ref(p,"charge_points","available"))
        if p.get("bindings",{}).get("allowed",{}).get("entity_id"):
            safety.append(ev_ref(p,"charge_points","allowed"))
        enable_binding=p.get("bindings",{}).get("enable",{})
        if enable_binding.get("entity_id","").startswith("select.") and not {"yes","no"}.issubset(enable_binding.get("mapping",{})):
            safety.append(item("Ladefreigabe","missing","Ein- und Ausschaltoption fehlen","On/Off bzw. ForceOn/ForceOff zuordnen; Neutral ist keine Freigabe."))
        base=[power,connection,enable,current,*limits,*conflicts,*safety]
        groups.append(combine(p["name"],base,"ev"))
        protection=ev.get("storage_protection",{}).get("mode","buffer")
        storage=[]
        if battery.get("power_entity") or battery.get("soc_entity") or battery.get("ha_device_ids"):
            storage=[battery_power]+([battery_soc] if protection in ("buffer","use") else [])
        rules=[("Ladehistorie",history),("Schnellladen",base),("Laden bis Ziel-SoC",base+[soc]),
               ("PV-Überschussladen",base+[grid_power,*pv_power,*storage]),
               ("Tarifoptimiertes Laden",base+[tariff]),("Laden bis Abfahrtszeit",base+[soc,cap]),
               ("Automatische Phasenumschaltung",base+[phase,*phase_measurements])]
        programs.append({"id":p["id"],"name":p["name"],"phase_modes":{mode:phase_raw for mode in expected},"functions":[combine(name,checks,"ev") for name,checks in rules]})
    return {"groups":groups,"programs":programs,"implemented":False}
