import {sourceBar,toleranceChart} from "./charts.mjs?v=0.9.8b12";
import {escape as e,icon} from "./ui.mjs?v=0.9.8b12";
import {timelineMarkup,wireTimelines} from "./timeline.mjs?v=0.9.8b12";
const fmt=(v,d=2)=>Number.isFinite(v)?v.toLocaleString("de-AT",{maximumFractionDigits:d}):"–";
const date=t=>new Date(t*1000).toLocaleString("de-AT");
const colors={Erfolgreich:"var(--success-color,green)",Fehler:"var(--error-color)",Abgebrochen:"var(--warning-color)",Gestoppt:"var(--secondary-text-color)"};
const labels={release:"Wallboxfreigabe",stable:"Stabile Leistung",watts:"Ladebestätigung",milliamps:"Phasenerkennung",drop:"Unterbrechungstoleranz",cloud:"Fahrzeugmeldung prüfen nach",start:"Ladebeginn",phase:"Phasenumschaltung",interval:"Abstand Phasenwechsel",missing:"Messwertausfall",command:"Steuerbefehl",days:"Protokolle aufbewahren"};
export async function journal(root,api,mode,zone){
 if(!root)return;
 const call=async payload=>(await api("/api/ha_energy_manager/commission",{method:"POST",body:JSON.stringify(payload)})).json();
 let offset=0;
 const error=x=>root.textContent="Daten nicht verfügbar · "+x.message;
 try{
 if(["data","ev"].includes(mode)){
  const opts=await call({op:"preferences"});
  root.innerHTML='<section class="panel"><h3>'+ (mode==="data"?"Systemprotokoll":"Steuerung und Überwachung")+'</h3><div class="form-grid">'+Object.keys(labels).filter(k=>(k==="days")===(mode==="data")).map(k=>'<label class="field">'+labels[k]+(k==="watts"?" (W)":k==="milliamps"?" (mA)":k==="days"?" (Tage)":" (Sekunden)")+'<input type="number" data-time="'+k+'" value="'+opts[k]+'"></label>').join("")+'</div><button type="button">Einstellungen speichern</button> <output></output></section>';
  if(mode==="ev"){
   const fields=[["low_ma","Untere Toleranz (A)",0,2,.1],["high_ma","Obere Toleranz (A)",0,2,.1],["hold","Dauer (s)",5,180,1],["log_pct","Protokollgrenze (%)",0,100,1]];
   const box=document.createElement("fieldset");
   box.className="rule-card";
   box.style.cssText="display:block;min-width:0";
   box.innerHTML='<legend>Phasenstromüberwachung</legend><div class="form-grid">'+fields.map(([k,label,min,max,step])=>
    `<label class="field">${label}<input required type="number" min="${min}" max="${max}" step="${step}" data-time="${k}" value="${opts[k]/(k.endsWith("_ma")?1000:1)}"></label>`).join("")+
    '<label class="field">Beispiel-Sollstrom<select><option>6</option><option>10</option><option>16</option></select></label></div><div data-chart></div>';
   root.querySelector("h3").after(box);
   box.oninput=()=>box.querySelector("[data-chart]").innerHTML=toleranceChart(+box.querySelector("select").value,...Array.from(box.querySelectorAll("input"),x=>+x.value));
   box.oninput();
  }
  root.querySelector("button").onclick=async()=>{if([...root.querySelectorAll("input")].some(x=>!x.reportValidity()))return;const out=root.querySelector("output");try{await call({op:"preferences",values:Object.fromEntries([...root.querySelectorAll("[data-time]")].map(x=>[x.dataset.time,x.dataset.time.endsWith("_ma")?Math.round(x.value*1000):+x.value]))});out.textContent="Gespeichert";}catch(x){out.textContent=x.message;}};
  return;
 }
 root.style.overflowWrap="anywhere";
 const logs=mode==="logs",mini=mode==="overview";
 root.innerHTML='<section class="panel">'+(logs?'<h3>Systemprotokoll</h3><div class="rule-actions"><input style="max-width:100%;min-width:0" placeholder="Vorgang oder Meldung suchen"><select><option value="">Alle</option><option>INFO</option><option>WARNING</option><option>ERROR</option><option>FATAL</option></select><button type="button" data-search>Suchen</button><button type="button" data-export>JSON</button><button type="button" data-text>TXT</button></div>':mini?'<h3>Letzte Ladevorgänge</h3>':'<details class="plain-details"><summary>Ladehistorie</summary>')+'<div data-rows></div>'+(mini?'<button data-page="charging" data-history>Zur Ladehistorie</button>':'<div class="rule-actions"><button type="button" data-prev>Zurück</button><button type="button" data-next>Weiter</button></div>')+(!logs&&!mini?'</details>':'')+'</section>';
 const size=logs?100:20;
 const load=async()=>{
 const rows=await call({op:logs?"logs":"history",level:root.querySelector("select")?.value,search:root.querySelector("input")?.value,offset});
 const body=root.querySelector("[data-rows]");
 body.innerHTML=(mini?rows.slice(0,3):rows).map(r=>{
 if(logs){
 const parent=rows.find(x=>x[1]===r[4]);
 const color=({INFO:"var(--primary-color)",WARNING:"var(--warning-color)",ERROR:"var(--error-color)",FATAL:"var(--error-color)"})[r[2]];
 return '<details class="plain-details"><summary>'+date(r[0])+' · <b style="color:'+color+'">'+e(r[2])+'</b> '+e(r[5])+(r[4]?' · Folgefehler von '+e(parent?.[5]||r[4]):rows.some(x=>x[4]===r[1])?' · Ursache':'')+'</summary><small>ID '+e(r[1])+' · Vorgang '+e(r[3])+'</small></details>';
 }
 const line='<div class="rule-card"><div><strong>'+icon('mdi:car-electric')+e(r.car)+'</strong><small>'+date(r.start)+' – '+(r.end?date(r.end):'…')+' · '+e(r.name)+'</small></div><strong style="color:'+(colors[r.status]||"var(--primary-color)")+'">'+icon(r.status==="Erfolgreich"?"mdi:check-circle":r.status==="Fehler"?"mdi:alert-circle":"mdi:clock-outline")+e(r.status)+'</strong><b>'+e(r.kwh??"–")+' kWh</b><b>'+(!r.incomplete&&!r.unpriced&&r.cost!=null?fmt(r.cost)+' €':'–')+'</b><span>'+e(r.samples?.[0]?.[2]??'–')+' → '+e(r.samples?.at(-1)?.[2]??'–')+' %</span></div>'+sourceBar(r.energy);
 if(mini)return line;
 const stats=[["Geladene Energie",(r.kwh??"–")+" kWh"],["Kosten ohne Speicher",r.incomplete||r.unpriced||r.cost==null?"–":r.cost.toFixed(2)+" €"],["Aktive Ladezeit",r.active_seconds!=null?Math.round(r.active_seconds/60)+" min":"–"],["Stromstärke",r.current+" A"]];
 const metrics='<div class="charge-metrics">'+stats.map(([k,v])=>'<div><small>'+k+'</small><strong>'+e(v)+'</strong></div>').join("")+'</div>';
 const origin=r.energy?'<h4>Energieherkunft · Näherung'+(r.incomplete?" (unvollständig)":"")+'</h4>'+[["Netz",r.energy.grid],["PV",r.energy.pv],["Speicher",r.energy.battery]].map(([k,v])=>'<p>'+k+' · '+v.toFixed(2)+' kWh</p>').join(""):"";
 const note=r.end?'<label class="field">Notiz<textarea>'+e(r.note||"")+'</textarea></label><button data-note>Speichern</button>':"";
 const samples=r.samples||[],first=Number(samples[0]?.[2]),last=Number(samples.at(-1)?.[2]);
 const validSoc=samples[0]?.[2]!=null&&samples.at(-1)?.[2]!=null&&Number.isFinite(first)&&Number.isFinite(last);
 const soc=validSoc?'<h4>Batterieladestand</h4><div class="charge-soc"><span>'+fmt(first,0)+' %</span><span>'+fmt(last,0)+' %</span></div><progress max="100" value="'+Math.max(0,Math.min(100,last))+'"></progress>':"";
 return '<details class="charge-detail"><summary>'+line+'</summary>'+metrics+'<p>'+e(r.point)+' · '+e(r.source)+' · '+e(r.current)+' A · Ziel '+e(r.target??"–")+' %</p><p>Ladebeginn '+(r.began?date(r.began):"–")+' · Ende '+(r.end?date(r.end):"–")+'</p>'+soc+'<div data-chart></div>'+origin+'<h4>Verlauf</h4><ol class="charge-timeline">'+r.events.map(([t,msg])=>'<li>'+date(t)+' · '+e(msg)+'</li>').join("")+'</ol>'+note+'</details>';
 }).join("")||"<p>Noch keine Einträge</p>";
 if(mini)return;
 if(!logs)root.querySelector("[data-summary]")?.remove();
 if(!logs&&rows.length){
 const summary=document.createElement("div");
 summary.className="charge-metrics";
 summary.innerHTML=[["Kosten (ohne Speicher)",rows.every(r=>!r.incomplete&&!r.unpriced&&r.cost!=null)?fmt(rows.reduce((v,r)=>v+r.cost,0))+" €":"–"],["Energie",fmt(rows.reduce((v,r)=>v+(r.kwh||0),0))+" kWh"],["Vorgänge",rows.length],["Erfolgreich",rows.filter(r=>r.status==="Erfolgreich").length],["Fehler",rows.filter(r=>r.status==="Fehler").length]].map(([k,v])=>'<div><small>'+k+' · diese Seite</small><strong>'+v+'</strong></div>').join("");
 body.before(summary);root.querySelector("[data-summary]")?.remove();summary.dataset.summary="1";
 }
 root.querySelector("[data-prev]").disabled=!offset;
 root.querySelector("[data-next]").disabled=rows.length<size;
 if(logs){
 for(const type of ["export","text"])root.querySelector("[data-"+type+"]").onclick=()=>{
 const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([type==="export"?JSON.stringify(rows):rows.map(r=>r.join(" · ")).join("\n")]));a.download="Protokoll."+(type==="export"?"json":"txt");a.click();URL.revokeObjectURL(a.href);};
 }else [...body.children].forEach((el,i)=>el.ontoggle=()=>{
 const save=el.querySelector("[data-note]");
 if(save)save.onclick=async()=>{try{await call({op:"note",id:rows[i].id,note:el.querySelector("textarea").value});save.textContent="Gespeichert";}catch(x){save.textContent=x.message;}};
 const target=el.querySelector("[data-chart]"),s=rows[i].samples;
 if(!el.open||target.childNodes.length||s.length<2)return;
 const iso=t=>new Date(t*1000).toISOString();
 target.innerHTML=timelineMarkup({start:iso(s[0][0]),end:iso(s.at(-1)[0]),timeZone:zone,unit:"W",kind:"line",series:[{label:"Ladeleistung",color:"var(--em-grid)",segments:s.slice(0,-1).map(([t,value],j)=>({start:iso(t),end:iso(s[j+1][0]),value}))}]});wireTimelines(target);
 });
 };
 for(const [k,d] of [["prev",-size],["next",size],["search",0]]){const b=root.querySelector("[data-"+k+"]");if(b)b.onclick=()=>{offset=d?Math.max(0,offset+d):0;load().catch(error);};}
 await load();
 }catch(x){error(x);}
}
