// Dormant seam. No top-level request, registration or UI mutation.
export async function loadSharedUI(load = () => import("/ha-ui-core-alexius30/v1.js")) {
  try {
    const api = await load();
    if (api.apiVersion === 1 && ["mount", "metric", "card", "chart", "notice"]
        .every(key => typeof api[key] === "function")) return api;
  } catch {
    // Optional UI provider. Keep the existing renderer.
  }
  return null;
}
