import {test} from "node:test";
import assert from "node:assert/strict";
import {requestAPI} from "../../custom_components/ha_energy_manager/www/api-client.mjs";
import {nicePriceAxis,quarterTicks,flowMarkup,gaugeMarkup} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/charts.mjs";
test("HA WebSocket rejects denied writes once and keeps reads available",async()=>{
  const calls=[];
  const hass=()=>({callWS:async msg=>{
    calls.push(msg);
    if(msg.method==="POST")throw {code:"unauthorized"};
    return {ok:true};
  }});
  const route="/api/ha_energy_manager/config";
  await assert.rejects(requestAPI(hass,route,{method:"POST",body:"{}"}),/HA-Rechte/);
  assert.deepEqual(await (await requestAPI(hass,route)).json(),{ok:true});
  assert.equal(calls.length,2);
  assert.equal(calls[0].type,"ha_energy_manager/panel");
  assert.ok(!("headers" in calls[0]));
});
test("chart axes are rounded and include data; missing flow stays unknown",()=>{
  const a=nicePriceAxis([.28,.2914]);
  assert.equal(a.min,.15);assert.ok(a.max>=.2914);
  const b=nicePriceAxis([-.25,.71]);assert.ok(b.min<=-.25&&b.max>=.71);
  assert.ok(quarterTicks(123456,123456+48*3600000).every(t=>t%900000===0));
  assert.match(flowMarkup({title:"Power",unit:"W",values:{pv:200,home:null}}),/–/);
  assert.match(gaugeMarkup("PV",null),/nicht verfügbar/);
});
