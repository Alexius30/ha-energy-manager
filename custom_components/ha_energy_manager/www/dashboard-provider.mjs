// The shipped snapshot is generated from UI Core and checked byte for byte in CI.
import * as fallback from "./dashboard-v1.mjs?v=0.9.8b14";
async function resolve(){
  if(typeof window==="undefined")return fallback;
  let timer;
  try{
    const api=await Promise.race([import("/ha-ui-core-alexius30/dashboard-v1.mjs"),
      new Promise(resolve=>{timer=setTimeout(()=>resolve(null),1200)})]);
    if(api?.apiVersion===1 && Object.keys(fallback).every(k=>typeof api[k]===typeof fallback[k]))return api;
  }catch{}finally{clearTimeout(timer)}
  return fallback;
}
const api=await resolve();
export const {icon,navigation,heading,section,metric,axisLayout,chartFilters}=api;
