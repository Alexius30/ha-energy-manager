"""Read-only readiness checks shared by settings and future charging programs."""
try:
    from .entity_bindings import FIELDS, field, read_binding, validate_binding
except ImportError:
    from entity_bindings import FIELDS, field, read_binding, validate_binding

RANK = {"ready": 0, "offline": 1, "missing": 2, "invalid": 3}


def configuration_checks(config, get_state, has_service=None):
    def item(label, status, detail=""):
        return {"label": label, "status": status, "detail": detail}

    def ref(label, entity, spec, mapping=None):
        if not entity:
            return item(label, "missing", "Entität fehlt")
        if entity.split(".")[0] not in spec["domains"]:
            return item(label, "invalid", "Falscher Entitätstyp")
        state = get_state(entity)
        if state is None:
            return item(label, "offline", "Entität nicht verfügbar: " + entity)
        if spec["unit"] and state.attributes.get("unit_of_measurement") != spec["unit"]:
            return item(label, "invalid", "Erwartet: " + spec["unit"])
        if spec["modes"] and not mapping and not (set(spec["modes"]) == {"yes", "no"} and entity.split(".")[0] in ("switch", "binary_sensor")):
            return item(label, "missing", "Statuswerte zuordnen")
        if spec["modes"] and set(spec["modes"]) == {"yes", "no"} and mapping and set(mapping) != {"yes", "no"}:
            return item(label, "missing", "Ja- und Nein-Zustand zuordnen")
        try:
            validate_binding({"entity_id":entity,"mapping":mapping or {}},spec,get_state,allow_incomplete=True)
        except (ValueError,TypeError):
            return item(label,"invalid","Statuszuordnung oder Wertebereich ungültig")
        if spec["control"] and has_service:
            domain = entity.split(".")[0]
            services = {"switch":("turn_on","turn_off"),"select":("select_option",),"number":("set_value",),"button":("press",)}.get(domain,())
            if not services or not all(has_service(domain, service) for service in services):
                return item(label,"invalid","HA-Aktion nicht verfügbar")
        r = read_binding({"entity_id":entity,"mapping":mapping or {}},spec,get_state)
        if r["quality"] == "valid" and spec["max_age"] and not r["updated_at"]:
            return item(label, "offline", "Zeitstempel fehlt")
        if r["quality"] == "valid":
            return item(label, "ready", entity+" · "+str(r["value"])+( (" "+spec["unit"]) if spec["unit"] else ""))
        if r["quality"] in ("unavailable","stale"):
            return item(label, "offline", r["quality"])
        return item(label, "invalid", "Messwert oder Status nicht plausibel")

    def combine(label, checks, page):
        return {"label":label,"status":max((i["status"] for i in checks),key=RANK.get,default="missing"),
                "checks":checks,"page":page}

    def technical(d, key, label):
        return item(label, "missing" if d.get(key) in (None,"") else "ready")

    def ev_ref(d, kind, role):
        b = d.get("bindings", {}).get(role, {})
        spec = FIELDS[kind][role]
        return ref(spec["label"], b.get("entity_id"), spec, b.get("mapping"))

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
        capacity = item("Batteriekapazität","ready") if v.get("capacity_kwh") else ev_ref(v,"vehicles","capacity")
        groups.append(combine(v["name"],[ev_ref(v,"vehicles","soc"),capacity,technical(v,"max_power_kw","AC-Leistung"),technical(v,"phases","AC-Phasen")],"ev"))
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
        limits = [technical(p,k,l) for k,l in (("min_current_a","Minimalstrom"),("max_current_a","Maximalstrom"),("max_power_kw","Maximalleistung"),("phases","AC-Phasen"),("current_step_a","Stromschrittweite"))]
        phase = ev_ref(p,"charge_points","set_phase")
        mapping = p.get("bindings",{}).get("set_phase",{}).get("mapping",{})
        expected = ({"single_phase"} if "1" in p.get("phases","") else set()) | ({"three_phase"} if "3" in p.get("phases","") else set()) | ({"automatic"} if p.get("auto_phase") else set())
        if set(mapping) - expected:
            phase = item("Phasenmodus","invalid","Phasenzuordnung und technische Eigenschaften abgleichen")
        elif not expected or not expected.issubset(mapping):
            phase = item("Phasenmodus","missing","Unterstützte Modi vollständig zuordnen")
        if p not in points:
            groups.append(combine(p["name"],[power,enable,current,*limits],"ev"))
            continue
        v=vehicles.get(p.get("selected_vehicle_id") or p.get("default_vehicle_id"))
        soc=ev_ref(v,"vehicles","soc") if v else item("Fahrzeug-SoC","missing","Fahrzeug zuordnen")
        cap=(item("Batteriekapazität","ready") if v.get("capacity_kwh") else ev_ref(v,"vehicles","capacity")) if v else item("Batteriekapazität","missing")
        connection=ev_ref(p,"charge_points","connected")
        if connection["status"]!="ready":
            status=ev_ref(p,"charge_points","status")
            if status["status"]=="ready" and {"disconnected","charging"}.issubset(p.get("bindings",{}).get("status",{}).get("mapping",{})):
                connection=status
        history=[power,connection] # power integration is a future alternative to an energy meter
        conflicts = [item("Steuerentität","invalid","Mehrere Ladepunkte verwenden "+entity) for entity, owners in ownership.items() if p["id"] in owners and len(owners)>1]
        safety = []
        for role in ("available","allowed","error","status"):
            if not p.get("bindings",{}).get(role,{}).get("entity_id"):
                continue
            check = ev_ref(p,"charge_points",role)
            r = read_binding(p["bindings"][role],FIELDS["charge_points"][role],get_state)
            if role == "available" and r["value"] == "no" or role == "status" and r["value"] in ("error","unavailable"):
                check = item(FIELDS["charge_points"][role]["label"],"invalid","Wallbox nicht betriebsbereit")
            if role == "error" and r["value"] == "yes":
                check = item("Fehlerstatus","invalid","Wallbox meldet Störung")
            safety.append(check)
        base=[power,connection,enable,current,*limits,*conflicts,*safety]
        groups.append(combine(p["name"],base,"ev"))
        protection=ev.get("storage_protection",{}).get("mode","buffer")
        storage=[]
        if battery.get("power_entity") or battery.get("soc_entity") or battery.get("ha_device_ids"):
            storage=[battery_power]+([battery_soc] if protection=="buffer" else [])
        rules=[("Ladehistorie",history),("Schnellladen",base),("Laden bis Ziel-SoC",base+[soc]),
               ("PV-Überschussladen",base+[grid_power,*pv_power,*storage]),
               ("Tarifoptimiertes Laden",base+[tariff]),("Laden bis Abfahrtszeit",base+[soc,cap]),
               ("Automatische Phasenumschaltung",base+[phase])]
        programs.append({"id":p["id"],"name":p["name"],"functions":[combine(name,checks,"ev") for name,checks in rules]})
    return {"groups":groups,"programs":programs,"implemented":False}
