import test from "node:test";
import assert from "node:assert/strict";
import {loadSharedUI} from "../../custom_components/ha_energy_manager/www/ui-core-adapter.mjs";

test("optional provider rejects unavailable or incompatible API", async () => {
  const fn = () => {};
  const api = {apiVersion:1, mount:fn, metric:fn, card:fn, chart:fn, notice:fn};
  assert.equal(await loadSharedUI(() => api), api);
  assert.equal(await loadSharedUI(() => ({...api, apiVersion:2})), null);
  assert.equal(await loadSharedUI(() => ({})), null);
  assert.equal(await loadSharedUI(() => Promise.reject(Error("offline"))), null);
});
