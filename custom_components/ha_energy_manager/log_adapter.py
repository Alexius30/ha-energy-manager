"""Optional, allowlisted incident bridge; the local journal remains authoritative."""

# Only independent, explicitly verified transitions may share a central code.
INCIDENTS = {
    "Energiespeicherung": ("storage.failed", "error"),
    "Automatikprüfung": ("charging.check", "error"),
    "API EnergyDataView": ("history.unavailable", "warning"),
}


def _sink(hass):
    state = hass.data.get("ha_ui_core_alexius30")
    sink = state.get("logs_v1") if isinstance(state, dict) else None
    return sink if callable(sink) else None


def report(hass, code, *, level="warning", cause=None, resolved=False):
    """Use central IDs only; never transfer local texts or charge records."""
    try:
        sink = _sink(hass)
        if sink:
            return sink("ha_energy_manager", code, level.lower(), cause=cause, resolved=resolved)
    except Exception:
        pass
    return None


class CentralIncidents:
    """One transition per provider generation; support late setup and reload."""

    def __init__(self, hass):
        self.hass = hass
        self.sink = None
        self.states = {}

    def transition(self, key, resolved=False):
        if key not in INCIDENTS:
            return
        try:
            sink = _sink(self.hass)
            if sink != self.sink:
                self.sink = sink
                self.states.clear()
            if sink is None or self.states.get(key) is resolved:
                return
            code, level = INCIDENTS[key]
            result = sink("ha_energy_manager", code, level, resolved=resolved)
            # A filtered opening can be retried if the filter later changes.
            # Resolution may return None if the incident was already closed.
            if resolved or result is not None:
                self.states[key] = resolved
        except Exception:
            # Optional provider failures must never affect charging/accounting.
            pass
