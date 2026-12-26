/** Shared dashboard v1. Consumer supplies routes, series and the local ECharts runtime. */
export const apiVersion=1;
export const escape = value => String(value ?? "").replace(/[&<>"']/g, char =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[char]);
export const icon = name => '<ha-icon icon="' + escape(name) + '" aria-hidden="true"></ha-icon>';
export function navigation(items, active, attr, label, cssClass = "") {
  return '<nav class="navigation ' + cssClass + '" aria-label="' + escape(label) + '">' +
    items.map(([id, name, glyph]) => '<button type="button" class="nav-button' +
      (id === active ? ' active' : '') + '" data-' + attr + '="' + escape(id) + '"' +
      (id === active ? ' aria-current="page"' : '') + '>' + icon(glyph) + '<span>' +
      escape(name) + '</span></button>').join("") + '</nav>';
}
export function heading(title, description = "", action = "") {
  return '<div class="section-head"><div><h2>' + escape(title) + '</h2>' +
    (description ? '<p class="hint">' + escape(description) + '</p>' : '') + '</div>' + action + '</div>';
}
export function section(title, content, description = "", action = "", extra = "") {
  return '<section class="panel ' + extra + '">' + heading(title, description, action) + content + '</section>';
}
export function metric({label, value, unit = "", detail = "", tone = "", glyph = "", missing = false}) {
  return '<article class="metric ' + (missing ? "muted " : "") + escape(tone) + '"><div class="metric-top">' +
    (glyph ? '<span class="metric-icon">' + icon(glyph) + '</span>' : '') + '<span>' + escape(label) +
    '</span></div><div class="value">' + escape(value) + (unit ? ' <small>' + escape(unit) + '</small>' : '') +
    '</div>' + (detail ? '<div class="metric-detail">' + escape(detail) + '</div>' : '') + '</article>';
}

export function axisLayout(width, start, end, zone, unit, bounds) {
  const narrow=width<500, elapsed=end-start;
  const number=new Intl.NumberFormat("de-AT",{maximumFractionDigits:unit==="€/kWh"?4:3});
  const time=new Intl.DateTimeFormat("de-AT",{timeZone:zone,hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
  const day=new Intl.DateTimeFormat("de-AT",{timeZone:zone,day:"2-digit",month:"2-digit",
    ...(elapsed>31536000000?{year:"2-digit"}:{})});
  const labels=t=>elapsed>172800000?day.format(t):elapsed>43200000?day.format(t)+"\n"+time.format(t):time.format(t);
  const longest=bounds.reduce((n,v)=>Number.isFinite(v)?Math.max(n,Math.abs(v)):n,0);
  const left=Math.max(50,Math.min(110,number.format(-longest).length*8+22));
  const right=elapsed>31536000000?38:29;
  return {
    grid:{left,right,top:14,bottom:elapsed>43200000?56:38,containLabel:false},
    xAxis:{splitNumber:Math.max(2,Math.floor((width-left-right)/(narrow?70:90))),
      axisLabel:{formatter:labels,hideOverlap:true,lineHeight:16,margin:12,fontSize:11}},
    yAxis:{name:"",splitNumber:5,axisLabel:{hideOverlap:true,margin:9,formatter:v=>number.format(v)}}
  };
}

export function chartFilters(series, unit, toggle) {
  const row=document.createElement("div");
  row.className="series-filters";
  row.setAttribute("role","group");
  row.setAttribute("aria-label","Messreihen ein- und ausblenden");
  row.style.cssText="display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:12px 0 6px;min-width:0";
  const names=new Set();
  for(const {name,color} of series){
    if(names.has(name))continue;
    names.add(name);
    const button=document.createElement("button");
    button.type="button";button.className="secondary";
    button.style.cssText="display:flex;align-items:center;gap:7px;max-width:100%;white-space:normal;overflow-wrap:anywhere;min-height:36px;border-radius:20px;padding:6px 12px";
    const dot=document.createElement("i");
    dot.style.cssText="width:10px;height:10px;flex:none;border-radius:50%";
    dot.style.backgroundColor=color;
    button.append(dot,document.createTextNode(name));
    button.setAttribute("aria-pressed","true");
    button.onclick=()=>{
      const active=button.getAttribute("aria-pressed")==="true";
      if(active && row.querySelectorAll('[aria-pressed=true]').length===1)return;
      button.setAttribute("aria-pressed",String(!active));
      button.style.opacity=active?".55":"1";
      button.style.textDecoration=active?"line-through":"none";
      toggle(name,!active);
    };
    row.append(button);
  }
  const label=document.createElement("strong");
  label.textContent=unit;label.style.cssText="margin-inline-start:auto;font-size:13px;overflow-wrap:anywhere";
  row.append(label);
  return row;
}
