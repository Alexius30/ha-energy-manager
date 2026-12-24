/** Generic time-axis visualization: numeric series and optional interval tracks.
 * Domain consumers supply immutable {start,end,tariff} segments via adaptTariffs,
 * or their own series: {label,color,segments:[{start,end,value,label}]}.
 * Optional tracks are suitable for later load/charging schedules, not commands.
 */
import {escape, dateTime, formatPrice, metric, section} from "./ui.mjs?v=0.9.8b7";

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
export function timelineMarkup({start,end,timeZone,series,tracks = [],highlights = [],unit = "",format = String}) {
  const from = Date.parse(start), to = Date.parse(end), duration = to-from;
  if (!(duration > 0)) return '<p class="empty">Keine gültige Zeitachse vorhanden.</p>';
  const all = series.flatMap(s=>s.segments).filter(s=>Number.isFinite(s.value));
  const min = Math.min(0,...all.map(s=>s.value)), max = Math.max(.0001,...all.map(s=>s.value));
  const W=800,H=224,L=70,R=22,T=14,B=42,P=W-L-R,Q=H-T-B;
  const x = t=>L+Math.max(0,Math.min(1,(Date.parse(t)-from)/duration))*P;
  const y = v=>T+(max-v)/(max-min||1)*Q;
  let svg = "";
  for(let i=0;i<5&&series.length;i++){
    const v=max-(max-min)*i/4, yy=y(v);
    svg += '<line x1="'+L+'" x2="'+(W-R)+'" y1="'+yy+'" y2="'+yy+'" class="timeline-grid"/><text x="'+(L-8)+'" y="'+(yy+4)+'" text-anchor="end">'+escape(format(v))+'</text>';
  }
  for(let i=0;i<=4;i++){
    const stamp=new Date(from+duration*i/4).toISOString(), xx=x(stamp);
    const t=dateTime(stamp,timeZone);
    svg += '<line x1="'+xx+'" x2="'+xx+'" y1="'+T+'" y2="'+(H-B)+'" class="timeline-grid"/><text x="'+xx+'" y="'+(H-20)+'" text-anchor="'+(i===0?"start":i===4?"end":"middle")+'">'+escape(i===0?"Jetzt":t)+'</text>';
  }
  const descriptions=[];
  const controls=series.map((s,si)=>{
    let previous=null;
    const buttons=s.segments.map((seg,i)=>{
      const a=x(seg.start),b=x(seg.end),v=seg.value,color=seg.color||s.color;
      const title=s.label+" · "+seg.label+" · "+(Number.isFinite(v)?format(v)+" "+unit:"Preis unbekannt")+" · "+dateTime(seg.start,timeZone)+" – "+dateTime(seg.end,timeZone);
      const n=descriptions.push(title)-1;
      if(Number.isFinite(v)){
        if(previous && Number.isFinite(previous.value) && previous.end===seg.start) svg+='<path d="M'+a+' '+y(previous.value)+' V'+y(v)+'" stroke="'+color+'" class="timeline-step"/>';
        svg+='<path d="M'+a+' '+y(v)+' H'+b+'" stroke="'+color+'" class="timeline-step" '+(si?'stroke-dasharray="7 4"':'')+'><title>'+escape(title)+'</title></path>';
      } else {
        svg+='<rect x="'+a+'" y="'+T+'" width="'+Math.max(0,b-a)+'" height="'+Q+'" class="timeline-unknown"><title>'+escape(title)+'</title></rect>';
      }
      previous=seg;
      return '<button type="button" class="timeline-interval'+(Number.isFinite(v)?"":" unknown")+'" style="--segment-color:'+color+';flex-basis:'+Math.max(0,(b-a)/P*100)+'%" data-timeline-description="'+n+'" aria-label="'+escape(title)+'" title="'+escape(title)+'"><span>'+escape(Number.isFinite(v)?format(v):"?")+'</span></button>';
    }).join("");
    return '<div class="timeline-row"><strong>'+escape(s.label)+'</strong><div class="interval-track">'+buttons+'</div></div>';
  }).join("");
  const extra=tracks.map(track=>'<div class="timeline-row"><strong>'+escape(track.label)+'</strong><div class="extra-track'+(track.conditional?" conditional":"")+'">'+track.segments.map(s=>'<span style="left:'+((x(s.start)-L)/P*100)+'%;width:'+((x(s.end)-x(s.start))/P*100)+'%" title="'+escape(s.label)+'"></span>').join("")+'</div></div>').join("");
  return '<div class="timeline'+(series.length?'':' no-price')+'" data-timeline><div class="timeline-legend">'+[...series,...highlights].map(s=>'<span><i style="background:'+s.color+'"></i>'+escape(s.label)+'</span>').join("")+'<span><i class="unknown-key"></i>Unbekannt</span></div><div class="timeline-chart"><svg viewBox="0 0 '+W+' '+H+'" role="img" aria-label="Zeitlicher Verlauf ('+escape(unit)+')">'+svg+'</svg></div>'+controls+extra+'<p class="timeline-detail" role="status">Zeitabschnitt antippen oder mit der Tastatur auswählen.</p><div hidden>'+descriptions.map(d=>'<span data-timeline-text>'+escape(d)+'</span>').join("")+'</div></div>';
}
export function wireTimelines(root) {
  root.querySelectorAll("[data-timeline]").forEach(timeline=>{
    const details=timeline.querySelector(".timeline-detail");
    const texts=timeline.querySelectorAll("[data-timeline-text]");
    for(const button of timeline.querySelectorAll("[data-timeline-description]")){
      const show=()=>{details.textContent=texts[Number(button.dataset.timelineDescription)]?.textContent || "";};
      for(const event of ["pointerenter","focus","click"]) button.addEventListener(event,show);
    }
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
