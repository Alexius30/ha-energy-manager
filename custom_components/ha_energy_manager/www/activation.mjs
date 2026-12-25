import {escape, icon, editorSection, choiceList} from "./ui.mjs?v=0.9.8b13";
const sequence=data=>data.sequence.map(c=>step(c.label,c.detail,"chevron-right")).join("");
const route="/api/ha_energy_manager/commission";
const step=(name,value,glyph="check-circle-outline")=>'<li>'+icon("mdi:"+glyph)+'<div><strong>'+escape(name)+'</strong><small>'+escape(value)+'</small></div></li>';
export async function wizard(root,json,rule,done){
  const dialog=document.createElement("dialog");
  dialog.className="commission";
  root.append(dialog);
  let conflict,token,stage="check",pending=false,aborted=false;
  dialog.innerHTML='<h2>Hardwareprüfung – '+escape(rule.name)+'</h2><p class="hint">Überwachter Test · '+escape(rule.current_a)+' A · Ziel '+escape(rule.conditions.soc??"–")+' %</p><div data-report></div><div class="actions"><button type="button" class="secondary" data-abort>Abbrechen</button><button type="button" data-next hidden></button></div>';
  const report=dialog.querySelector("[data-report]"),next=dialog.querySelector("[data-next]");
  const close=async()=>{
    aborted=true;
    if(pending||token){
      try{await json(route,{op:"cancel",id:rule.id,token});}
      catch(e){report.textContent=e.message;return;}
    }
    dialog.close();dialog.remove();done();
  };
  dialog.oncancel=e=>{e.preventDefault();close();};
  dialog.querySelector("[data-abort]").onclick=close;
  next.onclick=async()=>{
    if(pending)return;
    const choice=report.querySelector("[name=decision]:checked")?.value;
    if(choice==="cancel"){pending=false;await close();return;}
    const exclusive=!!report.querySelector("input:checked");
    if(stage==="test"&&!exclusive)return;
    pending=true;next.hidden=true;
    report.textContent=stage==="test"?"Sperre und Stellgrößen werden geprüft …":"Regel und aktuelle Messwerte werden geprüft …";
    try{
      const data=await json(route,{op:stage,id:rule.id,token,conflict,choice,exclusive,confirm:stage!=="check"});
      if(aborted)return;
      if(data.stopped){dialog.close();dialog.remove();done();return;}
      if(data.conflict){
        conflict=data.conflict;
        const choices=[["resume","Ladevorgang unterbrechen, Hardware prüfen und anschließend fortsetzen","Nach erfolgreicher Prüfung werden die ursprünglichen Ladebedingungen erneut ausgewertet."],
          ["stop","Ladevorgang nur abbrechen","Die Automatik bleibt pausiert, bis sie manuell entsperrt wird."],
          ["cancel","Keine Hardwareprüfung durchführen","Der bestehende Vorgang bleibt unverändert."]];
        report.innerHTML=editorSection("Ladekonflikt erkannt",icon("mdi:alert-outline")+" Ein Ladevorgang läuft oder ist innerhalb der nächsten 5 Minuten geplant."+
          '<div class="affected"><small>Betroffene Regel</small><strong>'+escape(conflict.name)+'</strong><small>Priorität '+escape(conflict.priority)+' · '+escape(conflict.point)+'</small></div>'+choiceList(choices)+'<small data-note></small>');
        report.onchange=()=>{report.querySelector("[data-note]").textContent=choices.find(c=>c[0]===report.querySelector("input:checked").value)[2];};
        report.onchange();next.textContent="Auswahl bestätigen";next.hidden=false;return;
      }
      report.onchange=null;
      conflict=null;
      token=data.token;
      if(stage==="release"){dialog.close();dialog.remove();done();return;}
      if(stage==="check"){
        stage="test";
        report.innerHTML='<ol>'+data.checks.map(c=>step(c.label,c.detail)).join("")+step("Aktuelle Bedingung",data.live.reason,"clock-outline")+'</ol><h3>Geplanter Ablauf</h3><ol>'+sequence(data)+'</ol><label><input type="checkbox"> EVCC und andere Steuerungen sind deaktiviert. Ich überwache den Test. Während der Prüfung bleibt die Wallbox gesperrt.</label>';
        next.textContent="Jetzt produktiven Test starten";next.disabled=true;
        report.querySelector("input").onchange=e=>next.disabled=!e.target.checked;
      }else{
        stage="release";
        report.innerHTML='<h3>Wallbox-Sperrtest bestanden · Laden gesperrt</h3><ol>'+data.log.map(v=>step("Rückmeldung",v)).join("")+'</ol><h3>Vorgesehener Ablauf</h3><ol>'+sequence(data)+'</ol><p>Nur unter Aufsicht. Bei HA- oder Netzausfall kann die Wallbox weiterladen.</p>';
        next.textContent="Hardwarefreigabe bestätigen";
      }
      next.hidden=false;
    }catch(e){report.textContent=e.message+" · Wallbox und Zuordnung prüfen. Keine Freigabe bestätigt.";}
    finally{pending=false;}
  };
  dialog.showModal();next.onclick();
}
export function monitor(root,json){
  let last="";
  async function update(){
    if(!root.isConnected)return;
    try{
      const s=await json(route,{op:"status"});
      for(const badge of root.parentNode?.querySelectorAll("[data-approval]")||[]){
        const id=badge.dataset.approval;
        const test=badge.closest("article")?.querySelector("[data-test-rule]");
        if(test){
          const valid=!!s.approved?.includes(id);
          test.dataset.valid=String(valid);
          test.textContent=valid?"✓ Hardware prüfen · gültig":"! Hardware prüfen · erforderlich";
        }
        badge.dataset.initial??=badge.textContent;
        const text=s.owner===id?(s.running?"Ladefreigabe erteilt":"Regel wartet"):badge.dataset.initial==="Inaktiv"?"Inaktiv":s.approved?.includes(id)?(badge.dataset.auto==="true"?"Automatisch · bereit":"Manueller Start"):badge.dataset.initial;
        if(badge.textContent!==text)badge.textContent=text;
      }
      const waiting=s.running&&!s.confirmed;
      const progress=waiting?'<div class="charge-start"><h3>Ladevorgang wird gestartet'+(s.attempt?' · Versuch '+s.attempt+'/2':'')+'</h3><div class="charge-metrics"><div><small>Ladestrom</small><strong>'+escape(s.current)+' A</strong></div><div><small>Phasenmodus</small><strong>'+escape(({automatic:"Auto",single_phase:"1",three_phase:"3"})[s.phase]||"–")+'</strong></div><div><small>Sollleistung</small><strong>'+escape(s.phase==="automatic"?"–":(s.current*230*(s.phase==="three_phase"?3:1)/1000).toFixed(2))+' kW</strong></div></div><ol class="charge-timeline">'+["Konfiguration geprüft","Stromvorgabe bestätigt","Phasenmodus geprüft","Ladefreigabe übertragen"].map(label=>step(label,"")).join("")+step("Fahrzeug und Wallbox initialisieren",s.elapsed+" von "+s.timeout+" Sekunden","clock-outline")+step("Tatsächlichen Ladebeginn bestätigen","Wartet","circle-outline")+'</ol><progress style="width:100%" value="'+s.elapsed+'" max="'+s.timeout+'"></progress></div>':"";
      const html=s.owner?'<section class="panel"><div class="section-head"><h3>'+escape(s.name)+' · '+(waiting?"Initialisierung":s.running?"Lädt":"Wartet")+'</h3><button class="danger" data-stop>Laden beenden</button></div>'+progress+(s.remaining?'<p>Restzeit '+escape(s.remaining)+'</p>':'')+'<p>'+escape(s.message)+'</p><p>'+escape(s.power??"–")+' W · '+escape(s.amps.join(" / "))+' A · L1 / L2 / L3</p><p>'+escape(s.soc??"–")+' % → '+escape(s.target??"–")+' %</p><button class="secondary" data-adjust>Für diesen Vorgang ändern</button></section>' :escape(s.message)+(s.pause?'<p>Automatik pausiert · '+escape(({plug:"bis zum nächsten Anstecken",unplugged:"Fahrzeug getrennt",window:"bis zum nächsten Zeitfenster",disabled:"dauerhaft"})[s.pause])+'</p><button data-unpause>Automatik wieder zulassen</button>':"");
      if(last!==html){root.innerHTML=html;last=html;}
      const resume=root.querySelector("[data-unpause]");
      if(resume)resume.onclick=async()=>{try{await json(route,{op:"unpause"});}catch(err){window.alert(err.message);}};
      const stop=root.querySelector("[data-stop]");
      if(stop)stop.onclick=()=>{
        const d=document.createElement("dialog");d.className="commission";
        d.innerHTML='<h3>Laden beenden</h3><div class="stack"><button value="plug">Bis zum nächsten Anstecken stoppen</button><button value="window">Bis zum nächsten Zeitfenster pausieren</button><button value="disabled">Automatik dauerhaft sperren</button><button value="">Abbrechen</button></div>';
        root.parentNode.append(d);d.showModal();
        d.onclick=async e=>{if(!e.target.matches("button"))return;d.close();d.remove();if(e.target.value)try{await json(route,{op:"stop",pause:e.target.value});}catch(err){window.alert(err.message);}};
      };
      const edit=root.querySelector("[data-adjust]");
      if(edit)edit.onclick=()=>{
        const d=document.createElement("dialog");d.className="commission";
        d.innerHTML='<h3>Nur dieser Ladevorgang</h3><form method="dialog"><label class="field">Strom (A)<select name="amp">'+s.currents.map(a=>'<option '+(a===s.current?"selected":"")+'>'+a+'</option>').join("")+'</select></label><label class="field">Ziel (%)<input type="number" min="1" max="100" name="target" value="'+escape(s.target??"")+'"></label><button value="cancel" class="secondary" formnovalidate>Abbrechen</button> <button value="apply">Übernehmen</button></form>';
        if(s.phase){
          const field=document.createElement("label");field.className="field";field.textContent="Phasenmodus · Änderung unterbricht das Laden";
          const select=document.createElement("select");select.name="phase";
          for(const [key,amps] of Object.entries(s.phase_options)){
            select.add(new Option({automatic:"Auto",single_phase:"Einphasig",three_phase:"Dreiphasig"}[key],key,false,key===s.phase));
          }
          select.onchange=()=>{
            const amps=d.querySelector("[name=amp]"),old=amps.value;
            amps.replaceChildren(...s.phase_options[select.value].map(a=>new Option(a,a,false,String(a)===old)));
          };
          field.append(select);d.querySelector("form").insertBefore(field,d.querySelector("button"));
        }
        root.parentNode.append(d);d.showModal();
        d.onclose=async()=>{try{if(d.returnValue==="apply")await json(route,{op:"adjust",id:s.owner,phase:d.querySelector("[name=phase]")?.value||s.phase,current:+d.querySelector("[name=amp]").value,target:+d.querySelector("input").value||null});}catch(e){window.alert(e.message);}finally{d.remove();}};
      };
    }catch(e){root.textContent="Steuerstatus unbekannt · "+e.message;last="";if(e.message.includes("HA-Rechte"))return;}
    if(root.isConnected)setTimeout(update,3000);
  }
  update();
}
