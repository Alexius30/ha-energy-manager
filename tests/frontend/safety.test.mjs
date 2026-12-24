import {test} from "node:test";
import assert from "node:assert/strict";
import {requestAPI, clearAuthBlock, authBlocked} from "../../custom_components/ha_energy_manager/www/api-client.mjs";
import {nicePriceAxis,quarterTicks,flowMarkup,gaugeMarkup} from "../../custom_components/ha_energy_manager/www/charts.mjs";
test("authentication error stops queued and subsequent requests until explicit reset",async()=>{
  clearAuthBlock();
  let calls=0;
  const hass=()=>({auth:{data:{access_token:"test"}}});
  const fetcher=async()=>{calls++;return new Response("",{status:403});};
  const results=await Promise.allSettled([requestAPI(hass,"/api/ha_energy_manager/config",{},fetcher),requestAPI(hass,"/api/ha_energy_manager/data",{},fetcher)]);
  assert.equal(calls,1);
  assert.ok(results.every(r=>r.status==="rejected"&&r.reason.authBlocked));
  assert.equal(authBlocked(),true);
  await assert.rejects(requestAPI(hass,"/api/ha_energy_manager/data",{},fetcher));
  assert.equal(calls,1);
  clearAuthBlock();
  await assert.rejects(requestAPI(hass,"/api/ha_energy_manager/config",{method:"POST"},async()=>{calls++;return new Response("test",{status:503});}));
  assert.equal(calls,2);
  assert.equal(authBlocked(),false);
});
test("chart axes are rounded and include data; missing flow stays unknown",()=>{
  const a=nicePriceAxis([.28,.2914]);
  assert.equal(a.min,.15);assert.ok(a.max>=.2914);
  const b=nicePriceAxis([-.25,.71]);assert.ok(b.min<=-.25&&b.max>=.71);
  assert.ok(quarterTicks(123456,123456+48*3600000).every(t=>t%900000===0));
  assert.match(flowMarkup({title:"Power",unit:"W",values:{pv:200,home:null}}),/–/);
  assert.match(gaugeMarkup("PV",null),/nicht verfügbar/);
});
