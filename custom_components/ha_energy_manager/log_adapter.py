"""Optional side channel for Journal.incident/resolved. No activation on import."""


def report(hass, code, *, level="warning", cause=None, resolved=False):
    """Use central IDs only. Never transfer journal messages, sessions or charge records."""
    try:
        sink = hass.data.get("ha_ui_core_alexius30", {}).get("logs_v1")
        if callable(sink):
            return sink("ha_energy_manager", code, level.lower(), cause=cause, resolved=resolved)
    except Exception:
        # Journal is authoritative even when the optional provider fails.
        return None
    return None
