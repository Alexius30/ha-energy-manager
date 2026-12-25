"""Private event journal and independent charge records."""
import asyncio
import json
import logging
import sqlite3
import time
from uuid import uuid4

DEFAULTS=dict(start=300,command=60,phase=300,missing=60,interval=300,days=7)
LIMITS=dict(start=(300,3600),command=(5,300),phase=(30,1800),missing=(0,300),interval=(60,3600),days=(1,365))


class Journal:
    def __init__(self,hass,path):
        self.hass,self.path=hass,path
        self.lock=asyncio.Lock()
        self.pending=[]
        self.settings=DEFAULTS.copy()
        self.worker=None
        self.last_clean=0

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

    def event(self,message,level="INFO",sid="",cause=""):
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
        return await self.flush("SELECT t,id,level,sid,cause,message FROM events WHERE (?='' OR level=?) AND instr(lower(message||sid||id||cause),lower(?))>0 ORDER BY t DESC LIMIT 100 OFFSET ?",(level,level,term,n))


def allocate(record,delta,config,get_state,zone):
    """Estimate source split per meter interval. Leave incomplete intervals unpriced."""
    if not delta:return
    from datetime import datetime, timezone
    from .tariff_forecast import build_tariff_forecast
    from .entity_bindings import field,read_binding
    def read(entity,unit="W"):
        if not entity:return None
        return read_binding({"entity_id":entity},field("Wert",unit=unit),get_state).get("value")
    grid=config.get("grid",{})
    battery=config.get("battery",{})
    net=read(grid.get("power_entity"))
    bat=read(battery.get("power_entity")) if battery.get("power_entity") else 0
    power=record["samples"][-1][1]
    if None in (net,bat,power) or not power or power<0:
        record["incomplete"]=True
        return
    if grid.get("power_sign")=="export_positive":net=-net
    if battery.get("power_sign")=="charge_positive":bat=-bat
    imp=min(power,max(0,net))
    storage=min(power-imp,max(0,bat))
    pv=power-imp-storage
    if pv and not config.get("plants"):
        record["incomplete"]=True
        return
    totals=record.setdefault("energy",dict(grid=0,pv=0,battery=0))
    for k,w in (("grid",imp),("pv",pv),("battery",storage)):
        totals[k]+=delta*w/power
    price=config.get("price",{})
    if not price:
        record["unpriced"]=True
        return
    current=build_tariff_forecast(price,datetime.now(timezone.utc),zone,read(price.get("price_entity"),"€/kWh"),hours=1)["current"]
    if (imp and current["import"]["source"]=="fallback") or (pv and "feedin_price" not in price):
        record["unpriced"]=True
        return
    record["cost"]=record.get("cost",0)+delta*(imp*current["import"]["price_eur_kwh"]+pv*current["feed_in"]["price_eur_kwh"])/power
