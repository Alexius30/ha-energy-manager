import {axisLayout,chartFilters} from "./dashboard-provider.mjs?v=0.9.8b14";
/** Generic time-axis visualization: numeric series and optional interval tracks.
 * Domain consumers supply immutable {start,end,tariff} segments via adaptTariffs,
 * or their own series: {label,color,segments:[{start,end,value,label}]}.
 * Optional tracks are suitable for later load/charging schedules, not commands.
 */
import {nicePriceAxis} from "./charts.mjs?v=0.9.8b14";
import {escape, dateTime, formatPrice, metric, section} from "./ui.mjs?v=0.9.8b14";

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
export function timelineMarkup({start,end,timeZone,series,tracks=[],unit="",decisions=[],kind="step"}){
  if(!(Date.parse(end)>Date.parse(start)))return '<p>Ungültiger Zeitraum</p>';
  const model=escape(JSON.stringify({start,end,timeZone,series,unit,decisions,kind}));
  const missing=series.some(s=>s.segments.some(v=>!Number.isFinite(v.value)));
  const pct=t=>Math.max(0,Math.min(100,(Date.parse(t)-Date.parse(start))/(Date.parse(end)-Date.parse(start))*100));
  const rows=tracks.map(t=>'<div class="timeline-row"><strong>'+escape(t.label)+'</strong><div class="extra-track">'+t.segments.map(v=>'<span class="decision-'+escape(v.status||'eligible')+'" style="left:'+pct(v.start)+'%;width:'+(pct(v.end)-pct(v.start))+'%" title="'+escape(v.label)+'"></span>').join("")+'</div></div>').join("");
  return '<div class="timeline" data-timeline="'+model+'"><div class="timeline-legend">'+(missing?'<span class="timeline-unknown">'+(unit==='€/kWh'?'Preis unbekannt':'Messwert fehlt')+'</span>':'')+(decisions.length?'<span style="color:var(--em-battery)">● Laden</span><span style="color:var(--error-color)">● Kein Laden</span><span>◐ Bedingt</span>':'')+'</div><div class="energy-chart" tabindex="0" style="height:'+(series.length?305:88)+'px"></div>'+rows+'</div>';
}

let library;
const mounted=new Map();
function cleanup(){
  for(const [el,item] of mounted)if(!el.isConnected){
    item.observer.disconnect();item.chart.dispose();mounted.delete(el);
  }
}
export function wireTimelines(root){
  cleanup();
  for(const node of root.querySelectorAll("[data-timeline]")){
    if(node.dataset.wired)continue;
    node.dataset.wired="1";
    library??=import("./vendor/echarts.min.js").then(()=>globalThis.echarts);
    library.then(ec=>{
      if(!node.isConnected)return;
      const model=JSON.parse(node.dataset.timeline);
      const el=node.querySelector(".energy-chart");
      const chart=ec.init(el,null,{renderer:"canvas"});
      const options=chartOptions(model,node);
      const bounds=model.series.flatMap(s=>s.segments.map(v=>v.value));
      if(options.yAxis.min!=null)bounds.push(options.yAxis.min,options.yAxis.max);
      const a=Date.parse(model.start),b=Date.parse(model.end);
      let visibleStart=a,visibleEnd=b;
      const layout=()=>{
        const axes=axisLayout(el.clientWidth,visibleStart,visibleEnd,model.timeZone,model.unit,bounds);
        for(const track of node.querySelectorAll(".extra-track"))
          track.style.marginInline=axes.grid.left+"px "+axes.grid.right+"px";
        axes.xAxis.minInterval=Math.min(900000,(visibleEnd-visibleStart)/12);
        return axes;
      };
      options.legend={show:false};
      chart.setOption(options);
      chart.setOption(layout());
      const observer=new ResizeObserver(()=>{
        cleanup();
        if(el.isConnected&&el.clientWidth){chart.resize();chart.setOption(layout());}
      });
      mounted.set(el,{observer,chart});observer.observe(el);
      if(model.series.length)el.before(chartFilters(options.series,model.unit,(name,visible)=>
        chart.dispatchAction({type:visible?"legendSelect":"legendUnSelect",name})));
      if(model.series.length){
        const bar=document.createElement("div");
        bar.className="rule-actions";
        bar.style.cssText="display:flex;flex-wrap:wrap;gap:6px;min-width:0";
        bar.setAttribute("role","group");bar.setAttribute("aria-label","Zeitraum");
        const range=document.createElement("output");
        range.style.cssText="flex-basis:100%;font-size:13px;color:var(--em-muted)";
        const refreshRange=()=>{
          const {start,end}=chart.getOption().dataZoom[0];
          const lo=a+(b-a)*start/100,hi=a+(b-a)*end/100;
          if(hi>lo&&(lo!==visibleStart||hi!==visibleEnd)){
            visibleStart=lo;visibleEnd=hi;
            queueMicrotask(()=>{if(!chart.isDisposed())chart.setOption(layout());});
          }
          const stamp=p=>dateTime(a+(b-a)*p/100,model.timeZone);
          range.textContent=stamp(start)+" – "+stamp(end)+" · "+model.timeZone;
          for(const btn of bar.querySelectorAll("[data-hours]")){
            const h=Number(btn.dataset.hours);
            const selected=Math.abs(end-100)<.001&&Math.abs(start-(h?100-h*360000000/(b-a):0))<.001;
            btn.setAttribute("aria-pressed",String(selected));
            btn.style.borderColor=selected?"var(--em-primary)":"";
          }
        };
        chart.on("datazoom",refreshRange);

        const zoom=(lo,hi)=>chart.dispatchAction({type:"dataZoom",start:100*(lo-a)/(b-a),end:100*(hi-a)/(b-a)});
        for(const [label,h] of [["Gesamt",0],["1 h",1],["6 h",6],["24 h",24],["7 Tage",168]]){
          if(h*3600000>=b-a)continue;
          const btn=document.createElement("button");
          btn.type="button";btn.className="secondary";btn.textContent=label;btn.dataset.hours=h;
          btn.onclick=()=>zoom(h?b-h*3600000:a,b);bar.append(btn);
        }
        for(const dir of [-1,1]){
          const btn=document.createElement("button");
          btn.type="button";btn.className="secondary";btn.textContent=dir<0?"‹":"›";
          btn.ariaLabel=dir<0?"Zurück":"Weiter";
          btn.onclick=()=>{
            const {start,end}=chart.getOption().dataZoom[0],w=end-start;
            const x=Math.max(0,Math.min(100-w,start+dir*w));
            chart.dispatchAction({type:"dataZoom",start:x,end:x+w});
          };bar.append(btn);
        }
        const custom=document.createElement("details");
        custom.innerHTML='<summary>Eigener Zeitraum</summary><input aria-label="Von (Ortszeit)" type="datetime-local"><input aria-label="Bis (Ortszeit)" type="datetime-local"><button type="button">Anzeigen</button><output></output>';
        custom.querySelector("button").onclick=()=>{
          const [l,r]=[...custom.querySelectorAll("input")].map(x=>Date.parse(x.value));
          const valid=l>=a&&l<r&&r<=b;
          custom.querySelector("output").textContent=valid?"":"Zeitraum innerhalb der Grafik wählen";
          if(valid)zoom(l,r);
        };
        custom.style.cssText="max-width:100%;min-width:0;overflow-wrap:anywhere";
        for(const input of custom.querySelectorAll("input"))input.style.maxWidth="100%";
        custom.querySelector("summary").textContent="Eigener Zeitraum · "+Intl.DateTimeFormat().resolvedOptions().timeZone;
        bar.append(custom,range);el.before(bar);refreshRange();
      }
      const spans=[...node.querySelectorAll(".extra-track span")].map(span=>[span,parseFloat(span.style.left),parseFloat(span.style.width)]);
      if(spans.length)chart.on("datazoom",()=>{
        const {start,end}=chart.getOption().dataZoom[0];
        if(!(end>start))return;
        for(const [span,x,w] of spans){
          const left=Math.max(start,x),right=Math.min(end,x+w);
          span.hidden=right<=left;
          if(!span.hidden){
            span.style.left=(left-start)*100/(end-start)+"%";
            span.style.width=(right-left)*100/(end-start)+"%";
          }
        }
      });
      el.dataset.engine="echarts";
      let cursor=0;
      el.onkeydown=e=>{
        if(e.key==="Escape")chart.dispatchAction({type:"hideTip"});
        if(!["ArrowLeft","ArrowRight"].includes(e.key))return;
        e.preventDefault();
        cursor=Math.max(0,Math.min(chart.getWidth()-75,cursor+(e.key==="ArrowLeft"?-12:12)));
        chart.dispatchAction({type:"showTip",x:60+cursor,y:110});
      };
    }).catch(e=>{node.querySelector(".energy-chart").textContent="Diagramm nicht verfügbar · "+e.message;});
  }
}

export function chartOptions({start,end,timeZone,series,unit,decisions,kind},node){
  const from=Date.parse(start),to=Date.parse(end),step=kind==="step";
  const css=getComputedStyle(node),color=c=>c?.startsWith("var(")?css.getPropertyValue(c.slice(4,-1)).trim()||"#64a8df":c;
  const muted=color("var(--em-muted)"),grid=color("var(--em-border)");
  const time=new Intl.DateTimeFormat("de-AT",{timeZone,...(to-from<=172800000?{hour:"2-digit",minute:"2-digit",hourCycle:"h23"}:{day:"2-digit",month:"2-digit"})});
  const axis=unit==="€/kWh"?nicePriceAxis(series.flatMap(s=>s.segments.map(v=>v.value))):null;
  const number=v=>v.toLocaleString("de-AT",{maximumFractionDigits:axis?4:2});
  const lines=series.map((s,i)=>{
    const data=[];
    for(const seg of s.segments){
      const x=Date.parse(seg.start),v=Number.isFinite(seg.value)?seg.value:null;
      if(step){
        const end=Date.parse(seg.end);
        data.push([x,v]);
        for(const d of decisions){
          const change=Date.parse(d.start);
          if(x<change&&change<end)data.push([change-1,v],[change,v]);
        }
        data.push([end-1,v]);continue;
      }
      if(kind==="line"&&data.length&&data.at(-1)[2]<x)data.push([x-1,null,x]);
      data.push([kind==="bar"?(x+Date.parse(seg.end))/2:x,v,Date.parse(seg.end)]);
    }
    const areas=[];
    if(!i&&axis)for(const d of decisions)for(const seg of s.segments){
      const a=Math.max(Date.parse(seg.start),Date.parse(d.start)),b=Math.min(Date.parse(seg.end),Date.parse(d.end));
      if(a<b&&Number.isFinite(seg.value))areas.push([{xAxis:a,yAxis:axis.min,itemStyle:{color:d.status==="eligible"?"#30ad7970":d.status==="outside"?"#d651573b":"#dba43840"}},{xAxis:b,yAxis:seg.value}]);
    }
    return {name:s.label,type:kind==="bar"?"bar":"line",stack:kind==="bar"?"energy":undefined,showSymbol:false,step:step?"end":false,data,color:color(s.color),lineStyle:{width:2.5},markArea:{silent:true,data:areas},encode:{x:0,y:1}};
  });
  const locate=(segments,t)=>segments.find(v=>Date.parse(v.start)<=t&&t<Date.parse(v.end));
  return {animation:false,grid:{left:"8.75%",right:"2.75%",top:series.length?54:8,bottom:35},
    legend:{type:"scroll",textStyle:{color:muted},pageTextStyle:{color:muted}},
    xAxis:{type:"time",min:from,max:to,splitNumber:node.clientWidth<520?5:12,minInterval:Math.min(900000,(to-from)/12),axisLabel:{color:muted,hideOverlap:true,formatter:t=>time.format(t)},splitLine:{show:true,lineStyle:{color:grid,type:"dashed"}}},
    yAxis:{type:"value",show:!!series.length,name:unit,...(unit==="W"&&series.every(s=>s.segments.every(v=>!v.value))?{min:0,max:1000}:{}),nameTextStyle:{color:muted,align:"left"},axisLabel:{color:muted,formatter:number},splitLine:{lineStyle:{color:grid}},...(axis?{min:axis.min,max:axis.max,interval:axis.step}:{})},
    dataZoom:series.length?[{type:"inside",filterMode:"none",zoomOnMouseWheel:"ctrl"}]:[],
    tooltip:{trigger:"axis",confine:true,transitionDuration:0,backgroundColor:"#242930",borderColor:"#505961",textStyle:{color:"#f1f5f9",fontSize:12},className:"timeline-detail",extraCssText:"max-width:95%;white-space:normal;overflow-wrap:anywhere;",axisPointer:{type:"line",snap:!step,lineStyle:{type:"dashed",color:"#80c9f3"}},
      formatter:params=>{
        const t=+params[0]?.axisValue;
        if(!Number.isFinite(t))return "";
        const rows=params.map(p=>{
          const v=locate(series[p.seriesIndex].segments,t);
          return [v,p];
        });
        const d=locate(decisions,t);
        const intervals=[...rows.map(r=>r[0]),d].filter(Boolean);
        if(!intervals.length)return "";
        const left=Math.max(...intervals.map(v=>Date.parse(v.start))),right=Math.min(...intervals.map(v=>Date.parse(v.end)));
        return "<strong>"+escape(dateTime(new Date(left).toISOString(),timeZone)+" – "+dateTime(new Date(right).toISOString(),timeZone))+"</strong>"+rows.map(([v,p])=>"<br>"+p.marker+escape([p.seriesName,v?.label,Number.isFinite(v?.value)?number(v.value)+" "+unit:"Unbekannt"].filter(Boolean).join(" · "))).join("")+(d?"<br>"+escape(d.reason):"");
      }},series:lines};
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
