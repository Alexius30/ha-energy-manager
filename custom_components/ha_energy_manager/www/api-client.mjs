/** HA owns authentication, reconnection and token renewal. Never replay a write. */
try{localStorage.removeItem("ha-energy-manager:auth-blocked");}catch{}
export async function requestAPI(getHass,route,options={}){
  const hass=getHass();
  if(!route.startsWith("/api/ha_energy_manager/"))throw new Error("Ungültige Aktion.");
  if(!hass?.callWS||hass.connected===false)throw new Error("Verbindung zu Home Assistant unterbrochen.");
  options.signal?.throwIfAborted();
  try{
    const result=await hass.callWS({type:"ha_energy_manager/panel",route,method:options.method||"GET",...(options.body?{payload:JSON.parse(options.body)}:{})});
    options.signal?.throwIfAborted();
    return {json:async()=>result,blob:async()=>new Blob([Uint8Array.from(atob(result.xlsx),c=>c.charCodeAt(0))],{type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"})};
  }catch(e){
    if(e.code==="unauthorized")throw new Error("Für diese Aktion fehlen die erforderlichen HA-Rechte.");
    if(e.name==="AbortError")throw e;
    throw new Error(e.message||"HA-Verbindung unterbrochen. Status vor erneutem Ausführen prüfen.");
  }
}
