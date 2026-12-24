/** Generic time-axis visualization: numeric series and optional interval tracks.
 * Domain consumers supply immutable {start,end,tariff} segments via adaptTariffs,
 * or their own series: {label,color,segments:[{start,end,value,label}]}.
 * Optional tracks are suitable for later load/charging schedules, not commands.
 */
import {nicePriceAxis,quarterTicks} from "./charts.mjs?v=0.9.8b9";
import {escape, dateTime, formatPrice, metric, section} from "./ui.mjs?v=0.9.8b9";

export const directions = {import: "Netzbezug", feed_in: "Einspeisung"};
export function adaptTariffs(lanes = {}) {
  const known = (lanes.import || []).map(s=>s.tariff.price_eur_kwh).filter(Number.isFinite);
  const low = known.length ? Math.min(...known) : null, high = known.length ? Math.max(...known) : null;
  return Object.keys(directions).map(key => ({
    label: directions[key], color: key === "import" ? "var(--em-grid)" : "var(--em-export)",
    segments: (lanes[key] || []).map(s => ({start:s.start,end:s.end,value:s.tariff.price_eur_kwh,label:s.tariff.name,
      ...(key==="import" && low!==high && s.tariff.price_eur_kwh===low ? {color:"var(--em-battery)"} : {})}))
  }));
}
export function summarizeForecast(data) {
  const items = data.lanes.import || [];
  const first = items[0];
  const next = items.slice(1).find(s => s.tariff.id !== first?.tariff.id ||
    s.tariff.price_eur_kwh !== first?.tariff.price_eur_kwh || s.tariff.source !== first?.tariff.source);
  const known = items.map(s => s.tariff.price_eur_kwh).filter(v => Number.isFinite(v));
  return {next, min:known.length ? Math.min(...known) : null, max:known.length ? Math.max(...known) : null,
    incomplete:items.some(s => s.tariff.price_eur_kwh == null)};
}
export function tariffMetrics(data, full = true) {
  const {next, min, max, incomplete} = summarizeForecast(data);
  const fmt = t => dateTime(t, data.time_zone);
  const remaining = next ? Math.max(0,Math.ceil((Date.parse(next.start)-Date.parse(data.start))/60000)) : 0;
  const current = Object.entries(directions).map(([key,label]) => metric({
    label:"Aktuell · " + label, value:formatPrice(data.current[key].price_eur_kwh),unit:"€/kWh",
    detail:data.current[key].name,tone:key === "import" ? "grid-tone" : "export-tone",
    glyph:key === "import" ? "mdi:arrow-bottom-left" : "mdi:arrow-top-right"
  }));
  if (full) current.push(metric({label:"Nächster Bezugstarif",value:next ? formatPrice(next.tariff.price_eur_kwh) : "Kein Wechsel",
    unit:next?.tariff.price_eur_kwh != null ? "€/kWh" : "",detail:next ? next.tariff.name + " · " + fmt(next.start) : "Keine geplante Änderung in 48 h",glyph:"mdi:calendar-clock",missing:!next}),
    metric({label:"Nächster Tarifwechsel",value:next?fmt(next.start):"Kein Wechsel",
      detail:next?"In "+Math.floor(remaining/60)+" h "+(remaining%60)+" min":"Innerhalb der nächsten 48 Stunden",glyph:"mdi:clock-outline",missing:!next}),
    metric({label:"Günstigster bekannter Bezug",value:formatPrice(min),unit:min == null ? "" : "€/kWh",
      detail:(max == null ? "Keine bekannten Preise" : "Höchster: " + formatPrice(max) + " €/kWh") + (incomplete ? " · Teilweise unbekannt" : ""),tone:"battery-tone",glyph:"mdi:chart-timeline-variant"}));
  return '<div class="metric-grid">' + current.join("") + '</div>';
}

// Equal elapsed-time x coordinates across every series/track, even on DST days.
export function timelineMarkup({start,end,timeZone,series,tracks = [],highlights = [],unit = "",format = String, decisions=[],kind="step"}) {
  const from = Date.parse(start), to = Date.parse(end), duration = to-from;
  if (!(duration > 0)) return '<p class="empty">Keine gültige Zeitachse vorhanden.</p>';
  const all = series.flatMap(s=>s.segments).filter(s=>Number.isFinite(s.value));
  const stacks=new Map();
  if(kind==="bar")for(const seg of all){
    const key=seg.start+(seg.value<0?"-":"+");
    seg.base=stacks.get(key)||0;
    stacks.set(key,seg.base+seg.value);
  }
  const axis=unit==="€/kWh"?nicePriceAxis(all.map(s=>s.value)):null;
  const min=axis?.min??Math.min(0,...stacks.values(),...all.map(s=>s.value)), max=axis?.max??Math.max(.0001,...stacks.values(),...all.map(s=>s.value));
  const W=800,H=224,L=70,R=22,T=14,B=42,P=W-L-R,Q=H-T-B;
  const x = t=>L+Math.max(0,Math.min(1,(Date.parse(t)-from)/duration))*P;
  const y = v=>T+(max-v)/(max-min||1)*Q;
  let svg = "";
  for(const d of decisions){
    for(const seg of series[0]?.segments||[]){
      const l=Math.max(x(d.start),x(seg.start)),r=Math.min(x(d.end),x(seg.end));
      if(r<=l||!Number.isFinite(seg.value))continue;
      const top=y(seg.value);
      svg+='<rect class="decision-zone '+(d.status==="eligible"?"allowed":d.status==="outside"?"denied":"conditional")+'" x="'+l+'" y="'+top+'" width="'+(r-l)+'" height="'+(T+Q-top)+'"/>';
    }
  }
  const ticks=axis?Array.from({length:Math.min(12,Math.floor((max-min)/axis.step+1e-6)+1)},(_,i)=>min+i*axis.step):Array.from({length:5},(_,i)=>max-(max-min)*i/4);
  for(const v of series.length?ticks:[]){
    const yy=y(v),label=axis?v.toLocaleString("de-AT",{minimumFractionDigits:2,maximumFractionDigits:3}):format(v);
    svg+='<line x1="'+L+'" x2="'+(W-R)+'" y1="'+yy+'" y2="'+yy+'" class="timeline-grid"/><text x="'+(L-8)+'" y="'+(yy+4)+'" text-anchor="end">'+escape(label)+'</text>';
  }
  for(const ms of quarterTicks(from,to,12)){
    const stamp=new Date(ms).toISOString(),xx=x(stamp);
    const t=new Intl.DateTimeFormat("de-AT",to-from<=48*3600000?{timeZone,hour:"2-digit",minute:"2-digit",hourCycle:"h23"}:{timeZone,day:"2-digit",month:"2-digit"}).format(ms);
    svg+='<line x1="'+xx+'" x2="'+xx+'" y1="'+T+'" y2="'+(H-B)+'" class="timeline-grid"/><text x="'+xx+'" y="'+(H-20)+'" text-anchor="middle">'+escape(t)+'</text>';
  }
  const descriptions=[];
  series.forEach((s,si)=>{
    let previous=null;
    s.segments.forEach(seg=>{
      const a=x(seg.start),b=x(seg.end),v=seg.value,color=seg.color||s.color;
      if(Number.isFinite(v)){
        if(kind==="bar"){
          svg+='<rect data-line="'+si+'" x="'+(a+(b-a)*.09)+'" y="'+Math.min(y(seg.base),y(seg.base+v))+'" width="'+((b-a)*.82)+'" height="'+Math.abs(y(seg.base)-y(seg.base+v))+'" fill="'+color+'" opacity=".82" rx="1"/>';
        }else if(kind==="line"){
          const prior=previous&&Number.isFinite(previous.value)&&previous.end===seg.start;
          svg+='<path data-line="'+si+'" d="M'+(prior?x(previous.start):a)+' '+y(prior?previous.value:v)+' L'+a+' '+y(v)+'" stroke="'+color+'" class="timeline-step"/><circle data-line="'+si+'" cx="'+a+'" cy="'+y(v)+'" r="1.7" fill="'+color+'"/>';
        }else{
        if(previous && Number.isFinite(previous.value) && previous.end===seg.start) svg+='<path d="M'+a+' '+y(previous.value)+' V'+y(v)+'" stroke="'+color+'" class="timeline-step"/>';
        svg+='<path d="M'+a+' '+y(v)+' H'+b+'" stroke="'+color+'" class="timeline-step" '+(si?'stroke-dasharray="7 4"':'')+'/>';
        }
      } else {
        svg+='<rect x="'+a+'" y="'+T+'" width="'+Math.max(0,b-a)+'" height="'+Q+'" class="timeline-unknown"/>';
      }
      previous=seg;
    });
  });
  const boundaries=[...new Set([from,to,...series.flatMap(s=>s.segments.flatMap(seg=>[Date.parse(seg.start),Date.parse(seg.end)])),...decisions.flatMap(d=>[Date.parse(d.start),Date.parse(d.end)])])].filter(t=>t>=from&&t<=to).sort((a,b)=>a-b);
  for(let i=0;i<boundaries.length-1;i++){
    const a=boundaries[i],b=boundaries[i+1],m=(a+b)/2;
    const items=series.map(s=>{
      const v=s.segments.find(seg=>Date.parse(seg.start)<=m&&m<Date.parse(seg.end));
      return v?s.label+(v.label?" · "+v.label:"")+" · "+(Number.isFinite(v.value)?format(v.value)+" "+unit:"Preis unbekannt"):null;
    }).filter(Boolean);
    const d=decisions.find(v=>Date.parse(v.start)<=m&&m<Date.parse(v.end));
    if(d)items.push(d.reason||d.status);
    if(!items.length)continue;
    const title=dateTime(new Date(a).toISOString(),timeZone)+" – "+dateTime(new Date(b).toISOString(),timeZone)+" · "+items.join(" | ");
    const n=descriptions.push(title)-1;
    svg+='<rect class="timeline-hit" x="'+x(new Date(a).toISOString())+'" y="'+T+'" width="'+(x(new Date(b).toISOString())-x(new Date(a).toISOString()))+'" height="'+Q+'" fill="transparent" tabindex="0" data-timeline-description="'+n+'" aria-label="'+escape(title)+'"/>';
  }
  const extra=tracks.map(track=>'<div class="timeline-row"><strong>'+escape(track.label)+'</strong><div class="extra-track'+(track.conditional?" conditional":"")+'">'+track.segments.map(s=>'<span class="decision-'+escape(s.status||'eligible')+'" style="left:'+((x(s.start)-L)/P*100)+'%;width:'+((x(s.end)-x(s.start))/P*100)+'%" title="'+escape(s.label)+'"></span>').join("")+'</div></div>').join("");
  const zoom='<div class="chart-tools"><button type="button" class="secondary small" data-zoom="out" aria-label="Verkleinern">−</button><button type="button" class="secondary small" data-zoom="reset">100 %</button><button type="button" class="secondary small" data-zoom="in" aria-label="Vergrößern">+</button></div>';
  return '<div class="timeline'+(series.length?'':' no-price')+'" data-timeline><div class="timeline-legend">'+[...series,...highlights].map(s=>'<span><i style="background:'+s.color+'"></i>'+escape(s.label)+'</span>').join("")+'<span><i class="unknown-key"></i>Unbekannt</span></div>'+zoom+'<div class="chart-scroll"><div class="chart-window"><div class="timeline-chart"><svg class="energy-chart" viewBox="0 0 '+W+' '+H+'" role="img" aria-label="Zeitlicher Verlauf ('+escape(unit)+')">'+svg+'</svg><i class="guide" hidden></i><div class="timeline-detail" hidden role="status"></div></div>'+extra+'</div></div><div hidden>'+descriptions.map(d=>'<span data-timeline-text>'+escape(d)+'</span>').join("")+'</div></div>';
}
export function wireTimelines(root) {
  root.querySelectorAll("[data-timeline]").forEach(timeline=>{
    const details=timeline.querySelector(".timeline-detail");
    const texts=timeline.querySelectorAll("[data-timeline-text]");
    if(timeline.dataset.wired)return;
    timeline.dataset.wired="1";
    const area=timeline.querySelector(".timeline-chart"),guide=area.querySelector(".guide");
    const hide=()=>{details.hidden=guide.hidden=true;};
    const scroll=timeline.querySelector(".chart-scroll"),content=timeline.querySelector(".chart-window");
    let scale=1;
    for(const control of timeline.querySelectorAll("[data-zoom]")){
      control.onclick=()=>{
        hide();
        const center=(scroll.scrollLeft+scroll.clientWidth/2)/scale;
        scale=control.dataset.zoom==="reset"?1:Math.max(1,Math.min(4,scale*(control.dataset.zoom==="in"?2:.5)));
        content.style.width=scale*100+"%";
        scroll.scrollLeft=center*scale-scroll.clientWidth/2;
        timeline.querySelector("[data-zoom=reset]").textContent=scale*100+" %";
      };
    }
    area.addEventListener("pointerleave",hide);
    area.addEventListener("keydown",e=>{if(e.key==="Escape")hide();});
    for(const button of timeline.querySelectorAll("[data-timeline-description]")){
      const show=e=>{
        const rect=area.getBoundingClientRect(),hit=button.getBoundingClientRect();
        const pos=(e.clientX||hit.left+hit.width/2)-rect.left;
        guide.style.left=pos+"px";
        if(details.dataset.index!==button.dataset.timelineDescription){
          details.dataset.index=button.dataset.timelineDescription;
          const [time,...rows]=texts[Number(details.dataset.index)].textContent.split(" · ");
          details.replaceChildren();
          const title=document.createElement("strong");title.textContent=time;details.append(title);
          for(const [i,row] of rows.join(" · ").split(" | ").entries()){
            const line=document.createElement("div"),dot=document.createElement("i");
            dot.style.background=timeline.querySelectorAll(".timeline-legend i")[i]?.style.background||"currentColor";
            line.append(dot,document.createTextNode(row));details.append(line);
          }
        }
        guide.hidden=details.hidden=false;
        const w=details.offsetWidth;
        const left=scroll.scrollLeft,right=left+scroll.clientWidth;
        details.style.maxWidth=Math.max(100,scroll.clientWidth-8)+"px";
        details.style.left=Math.max(left,Math.min(right-w,pos+w+16>right?pos-w-10:pos+10))+"px";
      };
      for(const event of ["pointerenter","pointermove","focus","click"]) button.addEventListener(event,show);
      button.addEventListener("blur",hide);
    }
    timeline.querySelectorAll(".timeline-legend span").forEach((el,i)=>{
      const marks=timeline.querySelectorAll('[data-line="'+i+'"]');
      if(!marks.length)return;
      el.tabIndex=0;el.role="button";el.style.cursor="pointer";
      el.onclick=()=>{const off=el.classList.toggle("muted");for(const m of marks)m.style.visibility=off?"hidden":"";};
      el.onkeydown=e=>{if(e.key==="Enter")el.click();};
    });
  });
}
export function tariffForecastMarkup(data) {
  const series=adaptTariffs(data.lanes);
  const range=dateTime(data.start,data.time_zone)+" – "+dateTime(data.end,data.time_zone);
  const entries=series.map(s=>'<details class="plain-details"><summary>'+escape(s.label)+' · Zeitabschnitte ('+s.segments.length+')</summary><div class="forecast-entries">'+s.segments.map(seg=>'<article><small>'+escape(dateTime(seg.start,data.time_zone)+" – "+dateTime(seg.end,data.time_zone))+'</small><strong>'+escape(seg.label)+'</strong><span>'+escape(seg.value==null?"Preis unbekannt":formatPrice(seg.value)+" €/kWh")+'</span></article>').join("")+'</div></details>').join("");
  return section("Tarifvorausblick · 48 Stunden",'<p class="hint">'+escape(range+" · "+data.time_zone)+'</p>'+
    timelineMarkup({start:data.start,end:data.end,timeZone:data.time_zone,series,highlights:series[0].segments.some(s=>s.color)?[{label:"Günstigster bekannter Bezug",color:"var(--em-battery)"}]:[],unit:"€/kWh",format:formatPrice})+entries+
    '<p class="hint">Geplante Tarifzonen ersetzen den Grundtarif. Zukünftige Werte eines dynamischen Preissensors sind unbekannt, sofern keine Tarifzone gilt.</p>');
}

export function historyChart(title,source,items,key,unit,kind,timeZone,period){
  const series=items.map(item=>({...item,segments:(source[item.entity]||[]).filter(r=>r[key]!=null&&Number.isFinite(+r[key])).map(r=>{
    const start=new Date(r.start),end=new Date(start);
    if(period==="month")end.setMonth(end.getMonth()+1);
    else if(period==="day")end.setDate(end.getDate()+1);
    else end.setMinutes(end.getMinutes()+(period==="5minute"?5:60));
    return {start:start.toISOString(),end:new Date(r.end??end).toISOString(),value:(item.label==="Netzeinspeisung"?-1:1)*Number(r[key])};
  }).sort((a,b)=>a.start.localeCompare(b.start))}));
  const times=series.flatMap(s=>s.segments.flatMap(v=>[Date.parse(v.start),Date.parse(v.end)]));
  if(!times.length)return '<p class="chart-empty">'+escape(title)+' · Keine Messwerte</p>';
  return '<section class="panel"><h3>'+escape(title)+' · '+unit+'</h3>'+timelineMarkup({start:new Date(Math.min(...times)).toISOString(),end:new Date(Math.max(...times)).toISOString(),timeZone,series,kind,unit,format:v=>v.toLocaleString("de-AT",{maximumFractionDigits:2})})+'</section>';
}
