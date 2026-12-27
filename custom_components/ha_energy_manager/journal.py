"""Private event journal and independent charge records."""
import asyncio
import json
import logging
import sqlite3
import time
import re
from uuid import uuid4

DEFAULTS=dict(low_ma=500,high_ma=500,hold=60,log_pct=50,release=60,stable=10,watts=300,milliamps=500,drop=30,cloud=600,start=300,command=60,phase=300,missing=60,interval=300,days=7)
LIMITS=dict(low_ma=(0,2000),high_ma=(0,2000),hold=(5,180),log_pct=(0,100),release=(5,300),stable=(1,300),watts=(10,11000),milliamps=(100,5000),drop=(1,300),cloud=(30,3600),start=(300,3600),command=(5,300),phase=(30,1800),missing=(0,300),interval=(60,3600),days=(1,365))


class Journal:
    def __init__(self,hass,path,central=None):
        self.hass,self.path=hass,path
        self.lock=asyncio.Lock()
        self.pending=[]
        self.settings=DEFAULTS.copy()
        self.worker=None
        self.last_clean=0
        self.active={}
        self.central=central

    def execute(self,rows,query,args):
        db=sqlite3.connect(self.path,timeout=4)
        try:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS events(t REAL, id TEXT PRIMARY KEY, level TEXT, sid TEXT, cause TEXT, message TEXT)")
                db.execute("CREATE INDEX IF NOT EXISTS age ON events(t)")
                db.execute("CREATE TABLE IF NOT EXISTS charges(id TEXT PRIMARY KEY,t REAL,data TEXT)")
                db.execute("CREATE INDEX IF NOT EXISTS recent ON charges(t)")
                for row in rows:
                    if len(row)==3:
                        db.execute("INSERT OR REPLACE INTO charges VALUES(?,?,?)",row)
                    else:
                        db.execute("INSERT INTO events VALUES(?,?,?,?,?,?)",row)
                now=time.time()
                if now-self.last_clean>=3600:
                    db.execute("DELETE FROM events WHERE t<?",(now-self.settings["days"]*86400,))
                    self.last_clean=now
                if query:
                    return db.execute(query,args).fetchall()
        finally:
            db.close()

    async def flush(self,query=None,args=()):
        async with self.lock:
            rows,self.pending=self.pending,[]
            try:
                return await self.hass.async_add_executor_job(self.execute,rows,query,args)
            except Exception:
                logging.getLogger(__name__).exception("Journal unavailable")
                self.pending=(rows+self.pending)[-1000:]
                return []

    async def drain(self):
        await asyncio.sleep(.2)
        while self.pending:
            if await self.flush()==[]:break

    def append(self,row):
        self.pending.append(row)
        if not self.worker or self.worker.done():
            self.worker=self.hass.async_create_task(self.drain())

    def incident(self,key,message,level="WARNING"):
        """Report transitions only; return the original event for dependent failures."""
        if key not in self.active:self.active[key]=self.event(message,level)
        if self.central:self.central.transition(key)
        return self.active[key]

    def resolved(self,key):
        if key in self.active:
            self.event("Behoben · "+key,cause=self.active.pop(key))
        if self.central:self.central.transition(key,resolved=True)

    def event(self,message,level="INFO",sid="",cause=""):
        message=re.sub(r'(?i)(bearer\s+|(?:token|password|api[_-]?key|authorization)\s*[:=]\s*)[^\s,;]+',r'\1[entfernt]',str(message))

        key=uuid4().hex
        self.append((time.time(),key,level,sid,cause,str(message)[:1500]))
        return key

    def save(self,record):
        self.append((record["id"],record["start"],json.dumps(record,ensure_ascii=False)))

    async def page(self,p):
        n=max(0,int(p.get("offset",0)))
        if p["op"]=="history":
            return [json.loads(r[0]) for r in await self.flush("SELECT data FROM charges ORDER BY t DESC LIMIT 20 OFFSET ?",(n,))]
        term=str(p.get("search",""))[:100]
        level=p.get("level","")
        return await self.flush("SELECT t,id,level,sid,cause,message,COALESCE((SELECT json_extract(data,'$.name') FROM charges WHERE charges.id=events.sid),'') AS rule_name FROM events WHERE (?='' OR level=?) AND instr(lower(message||sid||id||cause||rule_name),lower(?))>0 ORDER BY t DESC LIMIT 100 OFFSET ?",(level,level,term,n))


def source_mix(ev,pv,grid,battery):
    """Household and battery charging receive PV before the vehicle."""
    from math import isfinite
    if not all(isinstance(v,(int,float)) and isfinite(v) for v in (ev,pv,grid,battery)) or ev<=0 or pv<0:
        return None
    house=pv+grid+battery-ev
    if house < -50:return None
    house=max(0,house)
    solar=min(ev,max(0,pv-house-max(0,-battery)))
    stored=min(ev-solar,max(0,battery-max(0,house-pv)))
    imported=ev-solar-stored
    if imported>max(0,grid)+50:return None
    return dict(pv=solar/ev,battery=stored/ev,grid=imported/ev)


def snapshot_sources(config,get_state,zone,power):
    from datetime import datetime, timezone
    from .tariff_forecast import build_tariff_forecast
    from .entity_bindings import field,read_binding
    def read(entity,unit="W"):
        if not entity:return None
        return read_binding({"entity_id":entity},field("Wert",unit=unit),get_state).get("value")
    grid=config.get("grid",{})
    battery=config.get("battery",{})
    plants=config.get("plants",[])
    pv=[read(p.get("power_entity")) for p in plants]
    net=read(grid.get("power_entity"))
    bat=read(battery.get("power_entity")) if battery.get("power_entity") else 0
    if not plants or any(v is None or v<0 for v in pv) or net is None or bat is None:return None
    if grid.get("power_sign")=="export_positive":net=-net
    if battery.get("power_sign")=="charge_positive":bat=-bat
    mix=source_mix(power,sum(pv),net,bat)
    if mix is None:return None
    price=config.get("price",{})
    tariffs=build_tariff_forecast(price,datetime.now(timezone.utc),zone,read(price.get("price_entity"),"€/kWh"),hours=1)["current"] if price.get("source") in ("manual","ha_entity") else {}
    return {"mix":mix,"import":tariffs.get("import",{}).get("price_eur_kwh") if tariffs.get("import",{}).get("source")!="fallback" else None,
            "pv":tariffs.get("feed_in",{}).get("price_eur_kwh") if "feedin_price" in price else None}


def allocate_interval(record,delta,start,end):
    if delta<=0:return
    if not start or not end:
        record["incomplete"]=True
        record["unknown_kwh"]=record.get("unknown_kwh",0)+delta
        return
    totals=record.setdefault("energy",dict(grid=0,pv=0,battery=0))
    for key in totals:
        totals[key]+=delta*(start["mix"][key]+end["mix"][key])/2
    for sample in (start,end):
        for key,price in (("grid","import"),("pv","pv")):
            fraction=sample["mix"][key]
            if not fraction:continue
            val=sample[price]
            if val is None:record["unpriced"]=True
            else:record["cost"]=record.get("cost",0)+delta*fraction*val/2
