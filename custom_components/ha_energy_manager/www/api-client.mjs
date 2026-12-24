/** All integration REST calls use a shared, serialized transport.
 * First authentication failure latches the transport (also across tabs).
 * Never retry writes, and never retry failed authentication automatically.
 */
const LOCK="ha-energy-manager:auth-blocked";
let blocked=false, queue=Promise.resolve();
const pending=new Map();
const authError=()=>Object.assign(new Error("HA-Zugriff gesperrt (401/403). HA-Anmeldung prüfen und erst danach erneut verbinden."),{authBlocked:true});
function locked(){
  try{return blocked||localStorage.getItem(LOCK)==="1";}catch(_){return blocked;}
}
function latch(){
  blocked=true;
  try{localStorage.setItem(LOCK,"1");}catch(_){}
}
export function clearAuthBlock(){
  blocked=false;
  try{localStorage.removeItem(LOCK);}catch(_){}
}
export function authBlocked(){return locked();}
export function requestAPI(getHass,path,options={},fetcher=globalThis.fetch){
  const method=(options.method||"GET").toUpperCase();
  if(!path.startsWith("/api/ha_energy_manager/"))return Promise.reject(new Error("Ungültiger API-Pfad."));
  if(locked())return Promise.reject(authError());
  const key=method==="GET"&&!options.signal?path:null;
  if(key&&pending.has(key))return pending.get(key).then(r=>r.clone());
  const run=async()=>{
    if(locked())throw authError();
    if(options.signal?.aborted)throw new DOMException("Abgebrochen","AbortError");
    const auth=getHass()?.auth;
    if(!auth?.data?.access_token)throw new Error("HA-Anmeldung fehlt.");
    // Refuse a known expired token, leave renewal to HA's authenticated frontend.
    const expiry=auth.data.expires;
    if(Number.isFinite(expiry)&&expiry>1000000000000&&expiry<Date.now()){latch();throw authError();}
    const headers=new Headers(options.headers||{});
    headers.set("Authorization","Bearer "+auth.data.access_token);
    if(options.body)headers.set("Content-Type","application/json");
    const response=await fetcher(path,{...options,headers});
    if(response.status===401||response.status===403){latch();throw authError();}
    if(!response.ok){
      let message="Anfrage fehlgeschlagen (HTTP "+response.status+").";
      try{message=(await response.text())||message;}catch(_){}
      throw Object.assign(new Error(message),{status:response.status});
    }
    return response;
  };
  const task=queue.then(run,run);
  queue=task.catch(()=>{});
  if(key){pending.set(key,task);task.finally(()=>{if(pending.get(key)===task)pending.delete(key);}).catch(()=>{});return task.then(r=>r.clone());}
  return task;
}
