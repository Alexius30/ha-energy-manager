"""One wake-up per entry. Always re-evaluate live conditions before dispatch."""
from datetime import datetime, timedelta, timezone
from time import monotonic
from zoneinfo import ZoneInfo


def delay(now, rules, price, zone):
    if not rules:
        return 600
    now=now.astimezone(timezone.utc)
    times = {"00:00"}
    seconds = 86400
    for rule in rules:
        times.update((rule.get("start_time"), rule.get("end_time")))
        follow = rule.get("follow_up", {})
        if follow.get("enabled"):
            times.add(follow.get("time"))
    if any(r.get("tariff", {}).get("enabled") for r in rules):
        for profile in price.get("tariff_profiles", []):
            if profile.get("enabled", True) and profile.get("direction") == "import":
                for key in ("effective_at","effective_to"):
                    if profile.get(key):
                        boundary=datetime.fromisoformat(profile[key])
                        if boundary.tzinfo and boundary>now:
                            seconds=min(seconds,(boundary-now).total_seconds())
                times.add(profile.get("start_time"))
                if profile.get("end_time"):
                    end = datetime.strptime(profile["end_time"], "%H:%M")
                    times.add((end + timedelta(minutes=1)).strftime("%H:%M"))
    local = now.astimezone(ZoneInfo(zone))
    # A missing civil time (e.g. 02:30) becomes due at the DST jump itself.
    if (now+timedelta(minutes=16)).astimezone(local.tzinfo).utcoffset()!=local.utcoffset():
        edge=now.replace(second=0,microsecond=0)
        for minute in range(1,18):
            at=edge+timedelta(minutes=minute)
            if at.astimezone(local.tzinfo).utcoffset()!=local.utcoffset():
                seconds=min(seconds,(at-now).total_seconds())
                break
    for value in filter(None,times):
        hour, minute = map(int,value.split(":"))
        for day in (0,1):
            for fold in (0,1):
                at = (local + timedelta(days=day)).replace(hour=hour,minute=minute,second=0,microsecond=0,fold=fold)
                gap = at.timestamp()-now.timestamp()
                if gap > 0:
                    seconds = min(seconds,gap)
    if seconds > 900:
        return min(600,seconds-900)
    if seconds > 90:
        return min(60,seconds-90)
    return min(10,seconds)


def after_start(hass,entry,activate):
    """Do not let recovery participate in HA's startup task barrier."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    from homeassistant.core import callback, CoreState

    @callback
    def started(_event=None):
        if entry.get("shutting_down") or "charging_start" in entry:return
        entry["charging_start"]=hass.async_create_background_task(
            activate(),"Energy Manager charging startup",eager_start=False)

    if hass.state is CoreState.running:
        started()
        return lambda:None
    return hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED,started)


class Schedule:
    def __init__(self,hass,entry,check):
        self.hass,self.entry,self.check = hass,entry,check
        self.controller = entry["controller"]
        self.timer = self.unsubscribe = self.task = None
        self.running = self.pending = self.closed = False
        self.due = monotonic()

    def configure(self):
        if self.closed:return
        from homeassistant.helpers.event import async_track_state_change_event
        from homeassistant.core import callback
        from .ev_state import referenced_entities
        if self.unsubscribe:
            self.unsubscribe()
            self.unsubscribe = None
        config = self.entry["stored_data"]["app_config"]
        ids = referenced_entities(config.get("ev",{}))
        price = config.get("price",{}).get("price_entity")
        if price:
            ids.add(price)

        priority_sources = {b.get("entity_id") for kind in ("vehicles","charge_points")
                            for device in config.get("ev",{}).get(kind,[])
                            for role,b in device.get("bindings",{}).items() if role in ("soc","status","connected")}

        @callback
        def changed(event):
            old,new = event.data.get("old_state"),event.data.get("new_state")
            if old and new and old.state == new.state and old.attributes == new.attributes:
                return
            if old and new and old.state!=new.state:
                self.controller.observe_release(event.data["entity_id"],old.state,new.state)
            self.controller.changed.set()
            # The monitor already observes current and power during charging.
            if not self.controller.owner or event.data["entity_id"] == price or event.data["entity_id"] in priority_sources:
                self.wake()

        if ids:
            self.unsubscribe = async_track_state_change_event(self.hass,ids,changed)
        self.wake()

    def stop(self):
        if self.closed:return
        self.closed = True
        if self.timer:
            self.timer.cancel()
        if self.unsubscribe:
            self.unsubscribe()

    def wake(self):
        if self.closed:
            return
        if self.running:
            self.pending = True
        elif not self.timer or self.due > monotonic()+.2:
            self.arm(.2)

    def arm(self,seconds):
        if self.timer:
            self.timer.cancel()
        self.due = monotonic()+seconds
        self.timer = self.hass.loop.call_later(seconds,self.start)

    def start(self):
        self.timer = None
        if not self.closed:
            self.running = True
            self.task=self.hass.async_create_background_task(self.run(), "Energy Manager rule check", eager_start=False)

    async def run(self):
        seconds = 10
        try:
            if self.closed or self.entry.get("shutting_down"):
                return
            checked = await self.check(None)
            c = self.controller
            data = self.entry["stored_data"]
            rules = [r for r in data.get("charging_rules",{}).get("rules",[]) if c.automatic(r)]
            seconds = delay(datetime.now(timezone.utc),rules,data["app_config"].get("price",{}),self.hass.config.time_zone)
            if c.owner:c.changed.set()
            if checked is False or c.ticket or c.testing or c.lock.locked() or c.resume or c.owner:
                seconds = min(seconds,10)
        finally:
            self.running = False
            if not self.closed and not self.entry.get("shutting_down"):
                self.arm(.2 if self.pending else seconds)
            self.pending = False
