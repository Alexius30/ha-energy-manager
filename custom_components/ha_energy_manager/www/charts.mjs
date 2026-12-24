/** Reusable chart scaling and energy primitives. Data values are never invented. */
import {escape} from "./ui.mjs?v=0.9.8b9";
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
export function flowMarkup({title,unit,values}){
  // Connect measured totals to a common bus, not guessed source-to-sink allocations.
  const entries=[
    ["pv","PV",values.pv,"mdi:solar-power","solar",76,52],
    ["import","Netzbezug",values.import,"mdi:transmission-tower","grid",76,154],
    ["export","Einspeisung",values.export,"mdi:transmission-tower","export",324,52],
    ["home","Verbrauch",values.home,"mdi:home-lightning-bolt","home",324,154],
    ["discharge","Speicherabgabe",values.discharge,"mdi:battery-arrow-up","battery",76,256],
    ["charge","Speicherladung",values.charge,"mdi:battery-arrow-down","battery",324,256],
  ];
  const arrows=entries.map(([key,label,value,,tone,x,y])=>{
    if(!Number.isFinite(value)||value<=0)return "";
    const origin=x<200;
    const edge=origin?142:258, bus=origin?181:219;
    const d=origin?'M'+edge+' '+y+' C'+(edge+24)+' '+y+' '+(bus-12)+' 154 '+bus+' 154':'M'+bus+' 154 C'+(bus+12)+' 154 '+(edge-24)+' '+y+' '+edge+' '+y;
    const tip=origin?bus:edge, ty=origin?154:y;
    const duration=Math.max(1.2,4-Math.log10(1+value/(unit==="W"?100:1)));
    return '<circle class="flow-pulse '+tone+'" r="3.5"><animateMotion dur="'+duration+'s" repeatCount="indefinite" path="'+d+'"/></circle><path class="flow-edge '+tone+'" d="'+d+'" fill="none" stroke-width="2.5"/><path class="flow-edge '+tone+'" d="M'+(tip-6)+' '+(ty-4)+' L'+tip+' '+ty+' L'+(tip-6)+' '+(ty+4)+'" fill="none" stroke-width="2"/>';

  }).join("");
  const nodes=entries.map(([key,label,value,glyph,tone,x,y])=>'<g class="flow-node '+tone+'"><rect x="'+(x-66)+'" y="'+(y-33)+'" width="132" height="66" rx="14"/><text x="'+x+'" y="'+(y-8)+'" text-anchor="middle" class="flow-label">'+escape(label)+'</text><text x="'+x+'" y="'+(y+15)+'" text-anchor="middle" class="flow-value">'+escape(fmt(value,unit))+'</text></g>').join("");
  return '<section class="panel flow-panel"><h3>'+escape(title)+'</h3><svg viewBox="0 0 400 308" role="img" aria-label="'+escape(title)+'">'+arrows+'<rect x="181" y="133" width="38" height="42" rx="10" class="flow-bus"/><text x="200" y="158" text-anchor="middle" class="flow-label">∑</text>'+nodes+'</svg><p class="hint">Gemessene bzw. berechnete Summen am gemeinsamen Energieverteiler; keine angenommene Herkunft einzelner Stromanteile.</p></section>';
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
