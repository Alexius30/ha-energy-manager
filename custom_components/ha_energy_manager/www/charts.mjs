/** Reusable chart scaling and energy primitives. Data values are never invented. */
import {escape} from "./ui.mjs?v=0.9.8b14";
export function nicePriceAxis(values){
  const valid=values.filter(Number.isFinite);
  if(!valid.length)return {min:0,max:.3,step:.05};
  const low=Math.min(...valid),high=Math.max(...valid);
  const span=Math.max(.05,(high-Math.min(low,.15))/5);
  const magnitude=10**Math.floor(Math.log10(span));
  const step=Math.max(.01,([1,2,5,10].find(n=>n*magnitude>=span-1e-10)||10)*magnitude);
  const min=low>=.15&&high<=.5?.15:Math.floor(low/step)*step;
  const max=Math.max(min+step*3,Math.ceil(high/step)*step);
  return {min,max,step};
}
export function quarterTicks(from,to,maxLabels=7){
  const interval=15*60*1000;
  const count=Math.ceil((to-from)/interval);
  const stride=[1,2,4,8,12,16,24,48,96].find(n=>count/n<=maxLabels)||96*Math.ceil(count/(96*maxLabels));
  const step=interval*stride, first=Math.ceil(from/step)*step;
  const ticks=[];
  for(let t=first;t<=to;t+=step)ticks.push(t);
  return ticks;
}
const fmt=(v,u)=>Number.isFinite(v)?v.toLocaleString("de-AT",{maximumFractionDigits:u==="W"?0:2})+" "+u:"–";
export function flowMarkup({title,unit,values,entities={}}){
  const show=v=>unit==="W"&&Math.abs(v)>=1000?fmt(v/1000,"kW"):fmt(v,unit);
  const ev=Number.isFinite(values.ev)&&values.ev>=0&&Number.isFinite(values.home)&&values.home>=values.ev;
  const nodes=[
    ["PV","solar-power","solar",240,51,[show(values.pv)]],
    ["Netz","transmission-tower","grid",73,169,["→ "+show(values.import),"← "+show(values.export)]],
    [ev?"Haus ohne Auto":"Verbrauch","home-lightning-bolt","home",407,169,[show(ev?values.home-values.ev:values.home)]],
    ["Speicher","battery","battery",240,288,["↓ "+show(values.charge),"↑ "+show(values.discharge)]],
  ];
  if(ev)nodes.push(["Wallbox","ev-station","ev",407,288,[show(values.ev)]]);
  const paths=[
    [values.pv,"solar","M240 94 V169"],
    [values.import,"grid","M139 162 H240"],
    [values.export,"export","M240 176 H139"],
    [ev?values.home-values.ev:values.home,"home","M240 169 H341"],
    [values.discharge,"battery","M233 245 V169"],
    [values.charge,"battery","M247 169 V245"],
    [ev?values.ev:null,"ev","M240 169 H285 Q306 169 306 190 V268 Q306 288 326 288 H341"]
  ];
  const edges=paths.map(([value,tone,d])=>{
    if(!Number.isFinite(value)||value<=0)return "";
    const duration=Math.max(1.2,3.8-Math.log10(1+value/(unit==="W"?100:1)));
    return '<path class="flow-edge '+tone+'" d="'+d+'" stroke-width="2" fill="none"/><circle class="flow-pulse '+tone+'" r="4"><animateMotion dur="'+duration+'s" repeatCount="indefinite" path="'+d+'"/></circle>';
  }).join("");
  const cards=nodes.map(([label,glyph,tone,x,y,lines])=>'<g class="flow-node '+tone+'" '+(entities[tone]?'role="button" tabindex="0" aria-label="'+escape(label)+' öffnen" data-flow-entity="'+escape(entities[tone])+'"':"")+'><rect x="'+(x-66)+'" y="'+(y-43)+'" width="132" height="86" rx="17"/><foreignObject x="'+(x-12)+'" y="'+(y-39)+'" width="24" height="24"><ha-icon icon="mdi:'+glyph+'"></ha-icon></foreignObject><text text-anchor="middle" x="'+x+'" y="'+(y-3)+'" class="flow-label">'+label+'</text>'+lines.map((v,i)=>'<text class="flow-value" text-anchor="middle" x="'+x+'" y="'+(y+(lines.length===1?22:14)+i*17)+'">'+escape(v)+'</text>').join("")+'</g>').join("");
  return '<section class="panel flow-panel"><h3>'+escape(title)+'</h3><svg viewBox="0 0 480 340" role="img" aria-label="'+escape(title)+'">'+edges+'<circle cx="240" cy="169" r="8" class="flow-bus"/>'+cards+'</svg></section>';
}
export function sparkline(label,values,unit){
  const known=values.filter(Number.isFinite);
  if(!known.length)return "";
  const max=Math.max(1,...known);
  let d="";
  values.forEach((v,i)=>{if(Number.isFinite(v))d+=(Number.isFinite(values[i-1])?" L":" M")+(i*150/Math.max(1,values.length-1))+" "+(46-42*v/max);});
  return '<article class="mini-chart"><span>'+escape(label)+'</span><strong>'+escape(fmt(known.at(-1),unit))+'</strong><svg viewBox="0 0 150 50"><path fill="none" stroke="var(--em-grid)" stroke-width="2" d="'+d+'"/></svg></article>';
}
export function gaugeMarkup(label,value,tone="home"){
  const valid=Number.isFinite(value)&&value>=0&&value<=100;
  const arc=valid?value/100*157.08:0;
  return '<article class="mini-chart"><span>'+escape(label)+'</span><svg viewBox="0 0 120 78" role="img" aria-label="'+escape(label)+': '+escape(valid?fmt(value,"%"):"nicht verfügbar")+'"><path d="M10 60 A50 50 0 0 1 110 60" fill="none" class="gauge-base" stroke-width="12"/><path d="M10 60 A50 50 0 0 1 110 60" fill="none" class="gauge-value '+tone+'" stroke-width="12" stroke-dasharray="'+arc+' 157.08"/><text x="60" y="57" text-anchor="middle" class="gauge-text">'+escape(valid?fmt(value,"%"):"–")+'</text></svg></article>';
}
export function balanceMarkup(imported,exported,unit="kWh"){
  const known=[imported,exported].every(v=>Number.isFinite(v)&&v>=0);
  const sum=known?imported+exported:0;
  return '<article class="mini-chart"><span>Netzenergiebilanz</span><strong>'+escape(known?fmt(imported-exported,unit):"–")+'</strong><div class="balance-bar"><span style="width:'+(sum?imported/sum*100:0)+'%" class="balance-in"></span><span style="width:'+(sum?exported/sum*100:0)+'%" class="balance-out"></span></div><small>'+escape(fmt(imported,unit))+' Bezug · '+escape(fmt(exported,unit))+' Einspeisung</small></article>';
}

export function sourceBar(data){
 const rows=[["PV",data?.pv,"solar"],["Netz",data?.grid,"grid"],["Speicher",data?.battery,"battery"]];
 const total=rows.reduce((n,[,v])=>n+v,0);
 if(!Number.isFinite(total)||total<=0)return "";
 return '<div style="display:flex;height:8px;border-radius:6px;overflow:hidden">'+rows.map(([,v,c])=>'<span style="background:var(--em-'+c+');width:'+100*v/total+'%"></span>').join("")+'</div><small>Zuordnung (ca.) · '+rows.map(([k,v])=>k+' '+Math.round(100*v/total)+' %').join(' · ')+'</small>';
}
export function metricGrid(rows){
 return '<div class="charge-metrics">'+rows.map(([icon,k,v])=>'<div><ha-icon icon="mdi:'+escape(icon)+'"></ha-icon><small>'+escape(k)+'</small><strong>'+escape(v)+'</strong></div>').join("")+'</div>';
}

// Illustrative signal, with a continuous excursion across the selected delay.
export function toleranceChart(set,low,high,seconds,pct){
 const fmt=n=>n.toLocaleString("de-AT",{maximumFractionDigits:4});
 const scale=53/Math.max(.5,low,high),top=85-high*scale,bottom=85+low*scale;
 const lines=[top,bottom,85].map((y,i)=>`<path d="M12 ${y}H348" stroke="${i===2?"currentColor":"var(--error-color,#dc5555)"}" stroke-dasharray="4 3"/>`).join("");
 return `<p>Bereich ${fmt(set-low)} – ${fmt(set+high)} A · Soll ${fmt(set)} A</p>
 <svg role="img" aria-label="Beispiel einer Überschreitung für ${seconds} Sekunden" viewBox="0 0 360 180" width="100%">
 <rect x="12" y="12" width="336" height="140" fill="var(--error-color,#dc5555)" opacity=".08"/>
 <rect x="12" y="${top}" width="336" height="${bottom-top}" fill="var(--success-color,green)" opacity=".25"/>${lines}
 <path d="M12 85 L35 90 55 78 80 88 100 ${top} 116 ${top-13} 155 ${top-8} 200 ${top-17} 234 ${top-10} 260 ${top} 284 92 315 80 348 85" fill="none" stroke="var(--primary-color,#489ded)" stroke-width="2.5"/>
 <path d="M100 153v6H260v-6" fill="none" stroke="currentColor"/><text x="180" y="175" text-anchor="middle" fill="currentColor" font-size="12">${seconds} s</text></svg>
 <p>Protokoll unter ${fmt(set-low*pct/100)} A oder über ${fmt(set+high*pct/100)} A</p>
 <small>Simulierte Messwerte · Nur anhaltender Überstrom löst hier einen Stopp aus.</small>`;
}
