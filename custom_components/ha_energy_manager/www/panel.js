
import {requestAPI} from "./api-client.mjs?v=0.9.8b14";
import {pages,settingsPages} from "./routes.mjs";
import * as model from "./charging.mjs";
const tag="ha-energy-manager-panel";
if(!customElements.get(tag)){
  let Panel;
  try {
    const [{energyPanel},{deviceMatches}]=await Promise.all([
      import("/ha-ui-core-alexius30/energy.mjs"),import("./ev-discovery.mjs?v=0.9.8b14")
    ]);
    Panel=energyPanel({pages,settingsPages,deviceMatches,model,
      statistics(hass,start,end,ids,period,type){
        if(!ids.length)return {};
        return hass.callWS({type:"recorder/statistics_during_period",
          start_time:start.toISOString(),end_time:end.toISOString(),
          statistic_ids:[...new Set(ids)],period,types:[type]});
      },
      readSnapshot:hass=>hass.callWS({type:"ha_energy_manager/ev_state"}),
      requestAPI:(getHass,action,options)=>requestAPI(getHass,"/api/ha_energy_manager/"+action,options)});
  } catch(error) {
    console.error("Energy Manager",error);
    Panel=class extends HTMLElement {
      connectedCallback(){this.textContent="UI Core mit Energy-Modul erforderlich. Bitte aktualisieren und neu laden."}
    };
  }
  if(!customElements.get(tag))customElements.define(tag,Panel);
}
