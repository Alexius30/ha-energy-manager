import test from "node:test";
import assert from "node:assert/strict";
import {navigation,metric,formatPrice} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/ui.mjs";
import {timelineMarkup,tariffMetrics,summarizeForecast,adaptTariffs} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/timeline.mjs";
const start="2026-12-23T20:00:00Z", middle="2026-12-24T05:00:00Z",end="2026-12-25T20:00:00Z";
const night={id:"night",name:"Nacht <&>",price_eur_kwh:.184,source:"zone"};
const unknown={id:"base",name:"Preissensor",price_eur_kwh:null,source:"unknown"};
const feed={id:"feed",name:"Grundtarif",price_eur_kwh:.072,source:"base"};
const data={start,end,time_zone:"Europe/Vienna",current:{import:night,feed_in:feed},
 lanes:{import:[{start,end:middle,tariff:night},{start:middle,end,tariff:unknown}],feed_in:[{start,end,tariff:feed}]}};
test("shared nav and metric escape dynamic text",()=>{
 assert.match(navigation(pages,"settings","page","Hauptnavigation"),/active" data-page="settings" aria-current="page"/);
 assert.match(metric({label:"<script>",value:"x"}),/&lt;script&gt;/);
 assert.equal(formatPrice(null),"–");assert.equal(formatPrice(0),"0,0000");
});
test("forecast retains unknown and calculated schedule",()=>{
 const c=summarizeForecast(data);assert.equal(c.next.start,middle);assert.equal(c.min,.184);assert.equal(c.incomplete,true);
 const html=tariffMetrics(data);assert.match(html,/Nächster Tarifwechsel/);assert.match(html,/Teilweise unbekannt/);
});
test("timeline supports independent interval tracks and unknown price gaps",()=>{
 const html=timelineMarkup({start,end,timeZone:data.time_zone,series:adaptTariffs(data.lanes),tracks:[{label:"Ladeprogramm",segments:[{start,end:middle,label:"Ladefenster"}]}],unit:"€/kWh",format:formatPrice});
 assert.match(html,/timeline-unknown/);assert.match(html,/Preis unbekannt/);assert.match(html,/Ladeprogramm/);
 assert.match(html,/Nacht &lt;&amp;&gt;/);assert.match(html,/data-timeline=/);
 assert.doesNotMatch(html,/NaN|Infinity|<script>/);
});

import {pages} from "../../custom_components/ha_energy_manager/www/routes.mjs";
