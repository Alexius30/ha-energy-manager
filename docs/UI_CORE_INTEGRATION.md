# UI Core integration — rollout and acceptance

Baseline: Energy Manager 0.9.8b13 (main), prepared feature/ui-core-contract;
HA UI Core 0.1.0b5, major API v1. Target beta 0.9.8b14 for the
first compatible integration stage. UI Core remains optional. No database
migration, new HA entities, tariff or charging-rule changes.

## 1. Compatibility and rollback (implemented)
- Keep the existing authenticated Energy Manager WebSocket adapter, read
  cancellation, native picker, draft persistence, local journal, exports and
  rule engine. Do not mount UI Core over the Energy Manager shadow root:
  mount() replaces all children and would destroy form drafts, event wiring
  and chart lifecycles.
- Load only version-compatible UI Core v1 / logs modules on the admin Logs
  page. Cache imports per page session, no auto retry or REST authentication.
  The embedded shadow root isolates styles while inheriting HA theme tokens.
- On missing/incorrect UI Core version, denied access, reconnect or module
  failure, retain the independent local log and charging history; reopen after a WebSocket failure or
  reload the page to retry. Local log export and history remain available.
- Mirror only allowlisted independent incident transitions using the optional
  Python callback. No raw entity names, tokens, exception messages or local
  record IDs cross the boundary. Central resolution uses identical code and
  severity. Local journal stays authoritative.
- Prevent publishing from feature branches, foreign PRs or unvalidated
  manual releases. CI tests the published Core b5 contract and the existing
  standalone layout.
- Rollback: reinstall the previous Energy Manager release and restart HA;
  keep the integration entries and data unchanged. Take a HA backup before
  updating, including Energy Manager storage and its SQLite journal. Do not
  remove data or recreate entities. Do not simultaneously enable EVCC.
  Core may be unloaded without disabling Energy Manager.

## 2. Shared design system (remaining)
Core v1 currently provides demonstration DOM metrics/cards, simple navigation
segments, basic forms, search/paging, appearance and icon catalog. It lacks
the Energy Manager contracts for route IDs, missing/derived/estimated values,
semantic metric tones, energy flow, native HA sensor selectors with unit and
device validation, large editable drafts, and existing chart interactions.

First extend the shared Core API with backward-compatible components, validated
with both consumers. Move generic markup, design tokens, responsive navigation,
cards, field primitives and icon semantics into Core; adapt both products using
one contract and retain the independent compatibility fallback for absent Core.
Do not replace an existing component with a visually similar but semantically
incomplete catalog example. Use the existing Energy Manager ui.mjs and
styles.mjs as the starting reference; product-specific business logic stays local.
Preserve IDs, labels, accessible names, theme selection and native entity-pickers.
Only expose controls for operations the consumer actually supports.

## 3. Shared charts (remaining)
Generalize the existing timeline/charts modules as Core chart adapters before
replacing them: real timestamps and DST, multi-series and interval lanes, units,
unknown gaps, step tariffs, tooltips, zoom/keyboard/touch, charging preview,
flow diagram, gauges, tolerances and data-quality labels. Core's current
equally-spaced one-series chart cannot replace these. No CDN and no extra
separate chart engine. Verify original numerical results against fixtures.
Keep controller, accounting, pricing and data retention unchanged.

## 4. Central incident catalog (partially implemented)
Storage failure, charging reconciliation and energy history access are mapped.
Register additional precise incident codes and prove cause relationships before
forwarding them; never invent cause IDs or aggregate unrelated sensor failures
under a single code. Core uses a bounded retention policy, so keep local detailed
logs, charging session events and exports. Verify missing provider, late startup,
reload, denied access, resolution and unrelated failures.

## 5. Production acceptance gates (not yet passed)
1. All Python / JS / browser smoke / HACS / hassfest checks green on the exact
   candidate; actual Core version checked, no UI regression with absent Core.
2. HA test instance: install Core, restart/add Core, then Energy beta; verify
   default and custom themes, narrow mobile layout, settings draft, all six main
   views, native pickers, log permissions/cleanup and current/historical data.
3. Compare energy/cost and 48-hour tariff results before/after, verify unchanged
   charge scheduling and safety settings in simulation (never start an actual
   charge just to test the UI). No new entities, duplicated calls, 403 loops,
   lost history or configuration changes.
4. Approval to merge and publish; only then update the production instance.
   Verify logs, sensors, active UI and data after restart. Keep rollback ready.

## Dashboard v1 update

Navigation, sections, headings, metrics, series controls and responsive axis layout
now come from the shared dashboard module. The exact same module is shipped as a
fallback for existing installations and checked against the pinned Core commit
by CI. Refresh the snapshot from UI Core when updating the pin. The Energy Manager
still owns the ECharts runtime, tariff semantics, flow diagrams and specialized
editors. The central log view remains optional.
