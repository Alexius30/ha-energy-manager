import test from "node:test";
import assert from "node:assert/strict";
import {loadSharedUI} from "../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/ui-core-adapter.mjs";

test("optional provider rejects unavailable or incompatible API", async () => {
  const fn = () => {};
  const api = {apiVersion:1, mount:fn, metric:fn, card:fn, chart:fn, notice:fn};
  assert.equal(await loadSharedUI(() => api), api);
  assert.equal(await loadSharedUI(() => ({...api, apiVersion:2})), null);
  assert.equal(await loadSharedUI(() => ({})), null);
  assert.equal(await loadSharedUI(() => Promise.reject(Error("offline"))), null);
});

test("logcenter requires compatible styles and log component", async () => {
  const {getSharedLogs} = await import("../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/ui-core-adapter.mjs");
  const ui={styles:""}, logs={logView:()=>{}};
  assert.deepEqual(await getSharedLogs(async()=>ui,async()=>logs),{ui,logs});
  assert.equal(await getSharedLogs(async()=>null,async()=>{throw Error("must not load")}),null);
  assert.equal(await getSharedLogs(async()=>ui,async()=>({})),null);
  assert.equal(await getSharedLogs(async()=>ui,async()=>{throw Error("missing")}),null);
});

test("no admin or detached page never invokes shared component", async () => {
  const {mountSharedLogs} = await import("../../.ui-core-contract/custom_components/ha_ui_core_alexius30/www/ui-core-adapter.mjs");
  const original=globalThis.document;
  try {
    globalThis.document={createElement:()=>({})};
    let called=0;
    const root={isConnected:true,replaceChildren(){}};
    assert.equal(await mountSharedLogs(root,()=>({user:{is_admin:false}}),()=>{called++;}),false);
    assert.equal(called,0);
    const getHass=()=>({user:{is_admin:true},callWS(){}});
    assert.equal(await mountSharedLogs(root,getHass,async()=>{root.isConnected=false;return {ui:{},logs:{logView(){called++;}}};}),false);
    assert.equal(called,0);
  } finally {globalThis.document=original;}
});
