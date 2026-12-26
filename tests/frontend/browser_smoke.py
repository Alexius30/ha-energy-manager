from playwright.sync_api import sync_playwright
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from threading import Thread
import json, sys, os, datetime
import tempfile
root=Path(__file__).resolve().parents[2]
os.chdir(root)
sys.path.insert(0,str(root/"custom_components/ha_energy_manager"))
from journal import DEFAULTS
from tariff_forecast import build_tariff_forecast
from entity_bindings import FIELDS
from device_profiles import PROFILES
from ev_model import validate_ev_config
from configuration_checks import configuration_checks
from charging_rules import update_rules, validate_rule, preview_rule, preview_all
from ev_state import ev_snapshot
from charging_limits import all_capabilities
rule_records={"revision":0,"rules":[]}
from types import SimpleNamespace
today=datetime.date.today().isoformat()
price={"source":"manual","import_price":.28,"feedin_price":.072,"tariff_profiles":[{"id":"night","name":"Reduzierter Stromtarif – Nacht und Wochenende","direction":"import","price_eur_kwh":.184,"weekdays":list(range(7)),"start_time":"20:00","end_time":"05:59","enabled":True}]}
config={"display_name":"HA Energy Manager","plants":[{"id":"pv1","name":"Photovoltaikanlage Dach Ost und West","power_entity":"sensor.long_power_name_for_home_assistant_solar_inverter","energy_entity":"sensor.pv_energy"}],"grid":{"power_entity":"sensor.grid_power","import_energy_entity":"sensor.grid_import","export_energy_entity":"sensor.grid_export"},"battery":{"power_entity":"sensor.battery","soc_entity":"sensor.soc"},"price":price,"period":"day","theme":"default"}
config["ev"]={"vehicles":[{"id":"car","name":"Renault R4","enabled":True,"capacity_kwh":52,"max_power_kw":11,"min_current_a":6,"max_current_a":16,"phases":"1,3","standard_target":80,"bindings":{"soc":{"entity_id":"sensor.soc","mapping":{}}}}],
              "charge_points":[{"id":"point","name":"go-e","enabled":True,"max_power_kw":11,"min_current_a":6,"max_current_a":16,"current_step_a":1,"phases":"1,3","auto_phase":True,"default_vehicle_id":"car","bindings":{"set_current":{"entity_id":"number.current","mapping":{}},"power":{"entity_id":"sensor.wallbox_power","mapping":{}},"set_phase":{"entity_id":"select.phase","mapping":{"automatic":"Auto","single_phase":"Force_1","three_phase":"Force_3"}}}}]}
forecast=build_tariff_forecast(price,datetime.datetime.now(datetime.timezone.utc),"Europe/Vienna")
payload={"data":{"daily_energy":{today:{"observed_flows":["pv_generation","home_consumption","grid_import","grid_export"],"pv_generation_kwh":15,"home_consumption_kwh":20,"grid_import_kwh":8,"grid_export_kwh":3}},"daily_financials":{today:{"observed_valuations":["cost","revenue"],"grid_import_cost_eur":2.24,"feed_in_revenue_eur":.21}},"invoices":[]}}
registry={"devices":[{"id":"wallbox","name":"go-e Gemini","manufacturer":"go-e","model":"Gemini Flex"},{"id":"car2","name":"R4 Test","manufacturer":"Renault","model":"R4"},{"id":"solar","name":"Solar Test"}],
          "entries":[{"device_id":"wallbox","entity_id":"sensor.wallbox_energy","name":"Total energy"},{"device_id":"wallbox","entity_id":"sensor.wallbox_power","name":"Charging power"},{"device_id":"wallbox","entity_id":"select.phase","name":"Phase switch mode"},{"device_id":"car2","entity_id":"sensor.car_soc","name":"Battery level"},{"device_id":"car2","entity_id":"sensor.car_range","name":"Battery autonomy"},{"device_id":"solar","entity_id":"sensor.pv_extra","name":"Solar power"}]}
fake_states={e:SimpleNamespace(state=v,attributes={"unit_of_measurement":u},last_updated=datetime.datetime.now(datetime.timezone.utc)) for e,v,u in [("sensor.soc","64","%"),("sensor.car_soc","74","%"),("sensor.car_range","250","km"),("sensor.wallbox_power","1800","W"),("sensor.wallbox_energy","7","kWh"),("sensor.pv_extra","900","W")]}
fake_states["select.phase"]=SimpleNamespace(state="Auto",attributes={"options":["Auto","Force_1","Force_3"]},last_updated=datetime.datetime.now(datetime.timezone.utc))
fake_states["number.current"]=SimpleNamespace(state="6",attributes={"min":6,"max":16,"step":1,"unit_of_measurement":"A"})
fixture="""<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><style>body{margin:0}ha-icon{display:inline-block;width:20px;height:20px;background:currentColor;opacity:.5;border-radius:4px}</style>
<ha-energy-manager-panel></ha-energy-manager-panel><script type=module>
import "/custom_components/ha_energy_manager/www/panel.js";
class MockPicker extends HTMLElement {set hass(h){this._h=h} set value(v){this._v=v;this.textContent=v||"Entität auswählen"}get value(){return this._v}}
customElements.define("ha-entity-picker",MockPicker);
const states={}; for(const [id,value,unit] of [["long_power_name_for_home_assistant_solar_inverter",1240,"W"],["pv_energy",220,"kWh"],["grid_power",680,"W"],["grid_import",252,"kWh"],["grid_export",140,"kWh"],["battery",-300,"W"],["soc",64,"%"]]) states["sensor."+id]={state:String(value),attributes:{unit_of_measurement:unit}};
states["sensor.car_soc"]={state:"74",attributes:{unit_of_measurement:"%"}};states["sensor.car_range"]={state:"250",attributes:{unit_of_measurement:"km"}};states["sensor.pv_extra"]={state:"900",attributes:{unit_of_measurement:"W"}};
states["sensor.wallbox_power"]={state:"1800",attributes:{unit_of_measurement:"W"}};
states["sensor.wallbox_energy"]={state:"7",attributes:{unit_of_measurement:"kWh",state_class:"total_increasing",friendly_name:"Total energy"}};
states["number.current"]={state:"6",attributes:{min:6,max:16,step:1,unit_of_measurement:"A"}};
states["select.phase"]={state:"Auto",attributes:{options:["Auto","Force_1","Force_3"]}};
const EV_SNAPSHOT=__EV_SNAPSHOT__;
const panel=document.querySelector("ha-energy-manager-panel");panel.panel={};panel.hass={states,user:{id:"test-user"},auth:{data:{access_token:"test"}},config:{time_zone:"Europe/Vienna"},themes:{darkMode:true,themes:{"Test Dark":{"primary-background-color":"#101d35","card-background-color":"#1d2e49","primary-text-color":"#fff","secondary-text-color":"#aab4c4","divider-color":"#314461","primary-color":"#589ded"}}},callWS:async(data)=>data.type==="ha_energy_manager/panel"?fetch(data.route,{method:data.method,body:JSON.stringify(data.payload)}).then(async r=>{if(!r.ok)throw Error(await r.text());return r.json()}):data.type==="ha_energy_manager/ev_state"?EV_SNAPSHOT:data.type==="config/device_registry/list"?[{id:"wallbox",name:"go-e Gemini"}]:data.type==="config/entity_registry/list"?[{device_id:"wallbox",entity_id:"sensor.wallbox_energy",name:"Total energy"},{device_id:"wallbox",entity_id:"sensor.wallbox_power",name:"Charging power"},{device_id:"wallbox",entity_id:"select.phase",name:"Phase switch mode"}]:Object.fromEntries(data.statistic_ids.map(id=>[id,Array.from({length:12},(_,i)=>({start:Date.now()-i*3600000,change:i*.1,mean:i*100}))]))};window.panel=panel;
</script>""".replace("__EV_SNAPSHOT__",json.dumps(ev_snapshot(config["ev"],fake_states.get)))
class Handler(SimpleHTTPRequestHandler):
 def do_GET(self):
  if self.path.startswith("/ha-ui-core-alexius30/"):
   self.path=self.path.replace("/ha-ui-core-alexius30/","/.ui-core-contract/custom_components/ha_ui_core_alexius30/www/",1)
  if self.path=="/": self.send_response(200);self.send_header("Content-Type","text/html");self.end_headers();self.wfile.write(fixture.encode());return
  data={"/api/ha_energy_manager/charging_rules":{**rule_records,"capabilities":all_capabilities(config,fake_states.get)},"/api/ha_energy_manager/config":{"config":config,"ev_fields":FIELDS,"device_profiles":PROFILES,"excluded_entities":[]},"/api/ha_energy_manager/device_registry":registry,"/api/ha_energy_manager/tariff_forecast":forecast,"/api/ha_energy_manager/data":payload,"/api/ha_energy_manager/price_history":{"history":[{**price["tariff_profiles"][0],"effective_at":today+"T00:00:00+00:00"}]}}.get(self.path)
  if data is not None: self.send_response(200);self.send_header("Content-Type","application/json");self.end_headers();self.wfile.write(json.dumps(data).encode());return
  return super().do_GET()
 def do_POST(self):
  global config, rule_records
  value=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
  if self.path=="/api/ha_energy_manager/commission":
   op=value.get("op")
   if op=="history":
    result=[dict(id=str(i),name="Testladung "+str(i),status=status,car="R4",point="Gemini",current=10,start=1766611200,end=1766611260,source="Test",events=[],samples=[[1766611200,0,70],[1766611260,1000,71]]) for i,status in enumerate(["Fehler","Gestoppt","Erfolgreich","Abgebrochen"])]
   elif op=="logs":result=[[1766611200,"a","ERROR","1","","Startfehler"],[1766611210,"b","WARNING","1","a","Folgefehler"]]
   elif op=="preferences":result=DEFAULTS.copy()
   else:result={"owner":None,"message":""}
  elif self.path=="/api/ha_energy_manager/charging_rules":
   if value.get("action")=="plan": result=preview_all(rule_records["rules"],config,fake_states.get,"Europe/Vienna")
   elif value.get("action")=="set_preview_enabled":
    result={**rule_records,"capabilities":all_capabilities(config,fake_states.get)} # Incomplete fixture must not be activated.
   else:
    rule_records=update_rules(rule_records,value)
    result={**rule_records,"capabilities":all_capabilities(config,fake_states.get)}
  elif self.path=="/api/ha_energy_manager/charging_preview":
   result=preview_rule(validate_rule(value),config,fake_states.get,"Europe/Vienna")
  elif self.path=="/api/ha_energy_manager/configuration_checks":
   result=configuration_checks(value,fake_states.get)
  else:
   value["ev"]=validate_ev_config(value["ev"],fake_states.get,previous=config["ev"])
   config=value
   result={"saved":True,"config":value}
  self.send_response(200);self.send_header("Content-Type","application/json");self.end_headers();self.wfile.write(json.dumps(result).encode())
server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
Thread(target=server.serve_forever,daemon=True).start()
errors=[]
with sync_playwright() as pw:
 browser=pw.chromium.launch(headless=True,args=["--no-sandbox"],executable_path=os.environ.get("CHROMIUM_EXECUTABLE") or None)
 page=browser.new_page(viewport={"width":1280,"height":900})
 page.on("pageerror",lambda e: errors.append(str(e)))
 page.on("request",lambda r: errors.append("Unexpected legacy EV REST request") if "/api/ha_energy_manager/ev_state" in r.url else None)
 page.goto(f"http://127.0.0.1:{server.server_port}/")
 page.locator("ha-energy-manager-panel .metric").first.wait_for()
 page.locator("main.page > #main-navigation [aria-current=page]").wait_for()
 page.locator("main.page > #view .metric.card").first.wait_for()
 page.locator("#forecast-content .metric").first.wait_for()
 page.locator("[data-history]").wait_for()
 page.locator("[data-rows] .rule-card").first.wait_for()
 assert page.locator("[data-rows] .rule-card").count()==3
 page.locator("[data-history]").click()
 page.locator("#history details[open] [data-rows] summary").first.click()
 page.locator("#history [data-engine=echarts]").first.wait_for()
 for width in [1280,768,390,320]:
  page.set_viewport_size({"width":width,"height":900})
  for name in ["overview","tariffs","analysis","costs","charging","settings"]:
   page.locator(f'#main-navigation [data-page="{name}"]').click()
   if name=="tariffs": page.locator(".energy-chart[data-engine=echarts]").first.wait_for(state="attached")
   if name in ["analysis","costs"]: page.locator("#period-select").wait_for()
   if name=="analysis": page.locator(".energy-chart").first.wait_for()
   page.wait_for_timeout(150)
   if name=="tariffs":
    filters=page.locator("#forecast-content .series-filters").first
    series=filters.locator("button").first
    series.click()
    assert series.get_attribute("aria-pressed")=="false"
    assert filters.evaluate("""row=>{
      const chart=window.echarts.getInstanceByDom(row.parentNode.querySelector('.energy-chart'));
      return chart.getOption().legend[0].selected[row.querySelector('button').textContent]===false;
    }""")
    series.click()
    assert series.get_attribute("aria-pressed")=="true"
    assert filters.evaluate("""row=>{
      const plot=row.parentNode.querySelector('.energy-chart').getBoundingClientRect();
      return [...row.children].every(c=>c.getBoundingClientRect().bottom<=plot.top+1);
    }""")
    page.locator("#forecast-content [data-hours='6']").first.click()
    assert page.locator("#forecast-content [data-hours='6']").first.get_attribute("aria-pressed")=="true"
    page.locator("#forecast-content [data-hours='0']").first.click()
   if name=="settings":
    for sub in ["general","sensors","pv","price","ev","checks","design","data","logs"]:
     page.locator(f'.settings-nav [data-settings-page="{sub}"]').click()
     if sub=="price": page.locator(".tariff-summary").first.click()
     if sub=="ev": page.locator(".plant-edit details").first.wait_for()
     assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(width,name,sub)
     assert page.evaluate("Array.from(panel.shadowRoot.querySelectorAll('input:not([type=checkbox]),select,ha-entity-picker')).every(e=>e.getBoundingClientRect().right<=innerWidth+1)"),(width,sub)
     if width in [1280,390] and sub in ["sensors","price"]: page.screenshot(path=f"{tempfile.gettempdir()}/em-{width}-{sub}.png",full_page=True)
   else:
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"),(width,name)
    if width in [1280,390] and name in ["overview","tariffs","analysis"]: page.screenshot(path=f"{tempfile.gettempdir()}/em-{width}-{name}.png",full_page=True)
  print("layout",width,"OK")
 page.locator('[data-page="charging"]').click()
 page.get_by_text("Zugeordnet: Renault R4",exact=True).wait_for()
 page.locator("[data-rule-new]").click()
 page.locator(".rule-editor input[name=name]").fill("Test Nacht")
 page.locator(".rule-editor select[name=charge_point_id]").select_option("point")
 page.locator(".rule-editor input[name=tariff_enabled]").check()
 page.locator(".rule-editor select[name=tariff_scope]").select_option("all")
 page.locator(".rule-editor input[name=price]").fill("0.2")
 # ScopedCustomElementRegistry in actual HA throws for form.elements.
 page.evaluate("""Object.defineProperty(HTMLFormElement.prototype,'elements',{configurable:true,get(){throw new Error('Method not implemented')}})""")
 # A failed save must unlock every editor action and preserve draft.
 page.route("**/api/ha_energy_manager/charging_rules",lambda route:route.fulfill(status=503,body="Test Speicherfehler") if route.request.method=="POST" else route.continue_(),times=1)
 page.locator(".rule-editor button[type=submit]").click()
 page.get_by_text("Test Speicherfehler",exact=True).wait_for()
 assert page.locator(".rule-editor input[name=name]").input_value()=="Test Nacht"
 page.locator("[data-rule-preview]").click()
 page.locator(".rule-preview .timeline").wait_for()
 page.once("dialog",lambda dialog:dialog.accept())
 page.locator("[data-rule-cancel]").click()
 assert page.locator(".rule-editor").count()==0
 page.locator("[data-rule-new]").click()
 page.locator(".rule-editor input[name=name]").fill("Test Nacht")
 page.locator(".rule-editor select[name=charge_point_id]").select_option("point")
 page.locator(".rule-editor input[name=tariff_enabled]").check()
 page.locator(".rule-editor select[name=tariff_scope]").select_option("all")
 page.locator(".rule-editor input[name=price]").fill("0.2")
 page.locator(".rule-editor select[name=tariff_scope]").select_option("selected")
 page.locator(".rule-editor input[name=tariff_zone][value=night]").check()
 page.locator(".rule-editor input[name=start_time]").fill("22:00")
 page.locator(".rule-editor select[name=ha_control]").select_option("both")
 page.locator(".rule-editor button[type=submit]").click()
 page.get_by_text("Regel dauerhaft inaktiv gespeichert.",exact=True).wait_for()
 page.locator(".rule-preview .timeline").wait_for()
 assert rule_records["rules"][0]["enabled"] is False
 assert rule_records["rules"][0]["tariff"]["zone_ids"]==["night"]
 assert rule_records["rules"][0]["ha_control"]=="both"
 page.locator("[data-rule-plan] .timeline").wait_for()
 page.reload()
 page.locator('#main-navigation [data-page="charging"]').click()
 page.locator(".rule-card").get_by_text("Test Nacht",exact=True).wait_for()
 page.once("dialog",lambda dialog:dialog.dismiss())
 page.locator("[data-rule-arm]").click()
 page.get_by_text("Aktivierung abgebrochen.",exact=True).wait_for()
 assert rule_records["rules"][0]["enabled"] is False
 page.locator("[data-rule-new]").click()
 page.locator(".rule-editor input[name=name]").fill("")
 page.locator(".rule-editor input[name=start_time]").fill("22:00")
 assert page.locator('.rule-editor select[name=priority] option[value="1"]').count()==0
 page.locator(".rule-editor button[type=submit]").click()
 page.get_by_text("Regel dauerhaft inaktiv gespeichert.",exact=True).wait_for()
 page.locator(".rule-preview .rule-timebar").wait_for()
 page.locator(".rule-priorities summary").click()
 assert len({r["priority"] for r in rule_records["rules"]})==2
 page.locator("[data-rule-new]").click()
 page.locator(".rule-editor input[name=name]").fill("Sofortladen")
 page.locator(".rule-editor select[name=charge_point_id]").select_option("point")
 page.locator(".rule-editor select[name=current_a]").select_option("6")
 page.locator(".rule-editor button[type=submit]").click()
 page.get_by_text("Sofortladen · ohne Tarif-, Zeit- oder PV-Bedingung",exact=True).wait_for()
 assert page.locator(".rule-preview .timeline").count()==0
 assert page.locator(".rule-preview").get_by_text("PV-Budget jetzt",exact=True).count()==0
 # The charging page has a second settings button; select the main navigation explicitly.
 page.locator('#main-navigation [data-page="settings"]').click()
 page.locator('.settings-nav [data-settings-page="ev"]').click()
 page.locator('[data-device-select="charge_points:ev.charge_points.0"]').click()
 page.locator("[data-discovery-device]").select_option("wallbox")
 page.locator("[data-discovery-role=energy_total]").wait_for()
 assert page.locator("[data-discovery-role=energy_total]").input_value()=="sensor.wallbox_energy"
 page.locator("[data-discovery-apply]").click()
 assert page.evaluate("panel._draft.ev.charge_points[0].bindings.energy_total.entity_id")=="sensor.wallbox_energy"
 assert page.evaluate("panel._draft.ev.charge_points[0].ha_device_id")=="wallbox"
 page.locator('[data-field="ev.storage_protection.mode"]').select_option("exclude")
 assert page.evaluate("panel._draft.ev.storage_protection.mode")=="exclude"
 page.locator('[data-ev-add="vehicles"]').click()
 assert page.locator(".plant-edit").count()==3
 page.locator("[data-discovery-device]").select_option("car2")
 assert page.locator("[data-discovery-role=soc]").input_value()=="sensor.car_soc"
 assert page.locator("[data-discovery-role=range]").input_value()=="sensor.car_range"
 page.locator("[data-discovery-apply]").click()
 assert page.evaluate("panel._draft.ev.vehicles[1].name")=="R4 Test"
 assert page.evaluate("panel._draft.ev.vehicles[1].manufacturer")=="Renault"
 assert page.evaluate("panel._draft.ev.vehicles[1].max_power_kw")==""
 page.locator("#save-config").click()
 page.get_by_text("Einstellungen gespeichert.",exact=True).wait_for()
 page.reload()
 page.locator('#main-navigation [data-page="settings"]').click()
 page.locator('.settings-nav [data-settings-page="ev"]').click()
 assert page.evaluate("panel._draft.ev.vehicles[1].name")=="R4 Test"
 assert page.evaluate("panel._draft.ev.vehicles[1].max_power_kw") is None
 page.locator('.settings-nav [data-settings-page="checks"]').click()
 page.get_by_text("Voraussetzungen für spätere Ladeprogramme").wait_for()
 page.locator('.settings-nav [data-settings-page="ev"]').click()
 page.on("dialog",lambda dialog:dialog.accept())
 page.locator('[data-ev-remove="vehicles:1"]').click()
 assert page.locator(".plant-edit").count()==2
 # draft survives hass updates and settings nav
 page.locator('.settings-nav [data-settings-page="general"]').click()
 page.locator('[data-field="display_name"]').fill("Neuer Name")
 page.evaluate("panel.hass={...panel._hass,states:{...panel._hass.states}}")
 assert page.locator('[data-field="display_name"]').input_value()=="Neuer Name"
 page.locator('.settings-nav [data-settings-page="pv"]').click()
 page.locator("#add-plant").click()
 assert page.locator(".plant-edit").count()==2
 page.locator('[data-device-select="pv:plants.1"]').click()
 page.locator("[data-discovery-device]").select_option("solar")
 assert page.locator("[data-discovery-role=power_entity]").input_value()=="sensor.pv_extra"
 page.locator("[data-discovery-apply]").click()
 assert page.evaluate("panel._draft.plants[1].power_entity")=="sensor.pv_extra"
 assert page.evaluate("panel.shadowRoot.querySelector('[data-field=\"plants.1.power_entity\"]').includeEntities") == ["sensor.pv_extra"]
 page.locator('.settings-nav [data-settings-page="general"]').click()
 assert page.locator('[data-field="display_name"]').input_value()=="Neuer Name"
 page.locator("#save-config").click()
 page.get_by_text("Einstellungen gespeichert.",exact=True).wait_for()
 assert page.locator("#dashboard-title").inner_text()=="Neuer Name"
 page.locator('#main-navigation [data-page="tariffs"]').click()
 page.locator(".energy-chart[data-engine=echarts]").first.wait_for(state="attached")
 page.locator(".energy-chart[data-engine=echarts]").first.hover()
 page.locator(".timeline-detail").first.wait_for()
 assert page.locator(".timeline-detail").first.is_visible()
 page.locator(".energy-chart[data-engine=echarts]").first.click()
 assert "€/kWh" in page.locator(".timeline-detail").inner_text()
 print("interaction OK, errors:",errors)
 assert not errors,errors
 browser.close()
server.shutdown()
