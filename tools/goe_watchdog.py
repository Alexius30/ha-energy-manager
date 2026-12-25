"""Optional external stop-only watchdog. Run outside the HA VM on a trusted LAN."""
import argparse
import ipaddress
import json
import logging
import time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def get(url,token=None):
    req=Request(url,headers={"Authorization":"Bearer "+token} if token else {})
    with urlopen(req,timeout=5) as response:
        return json.load(response)


def stop(get_json,base,serial,armed):
    status=get_json(base+"/api/status?filter=sse,frc,alw")
    if str(status.get("sse"))!=serial:
        raise ValueError("Wallbox-Seriennummer nicht bestätigt")
    if status.get("frc")==1 and status.get("alw") is False:return True
    if not armed:
        logging.warning("TEST: würde Ladefreigabe sperren")
        return False
    result=get_json(base+"/api/set?frc=1")
    if result.get("frc") is not True:raise RuntimeError("Off-Befehl abgelehnt")
    status=get_json(base+"/api/status?filter=sse,frc,alw")
    return str(status.get("sse"))==serial and status.get("frc")==1 and status.get("alw") is False


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--ha",required=True)
    parser.add_argument("--token-file",type=Path,required=True)
    parser.add_argument("--charger-ip",required=True)
    parser.add_argument("--serial",required=True)
    parser.add_argument("--arm",action="store_true",help="Erlaubt ausschließlich Off-Befehle")
    args=parser.parse_args()
    address=ipaddress.ip_address(args.charger_ip)
    if address.version!=4 or not address.is_private:parser.error("Private lokale IPv4 erforderlich")
    if not args.ha.startswith(("https://","http://")):parser.error("HA URL erforderlich")
    token=args.token_file.read_text().strip()
    if not token:parser.error("Token fehlt")
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    failed=None
    auth_blocked=False
    while True:
        healthy=False
        if not auth_blocked:
            try:healthy=get(args.ha.rstrip("/")+"/api/ha_energy_manager/watchdog",token).get("healthy") is True
            except HTTPError as exc:
                if exc.code in (401,403):
                    auth_blocked=True
                    logging.error("HA-Zugriff verweigert; keine erneuten Anfragen bis Prozessneustart")
            except Exception:
                logging.warning("HA nicht erreichbar")
        if healthy:failed=None
        elif failed is None:failed=time.monotonic()
        elif time.monotonic()-failed>=120:
            try:
                if stop(get,"http://"+str(address),args.serial,args.arm):
                    logging.warning("Ladesperre bestätigt")
            except Exception as exc:logging.error("Ladesperre nicht bestätigt: %s",type(exc).__name__)
        time.sleep(15)


if __name__=="__main__":main()
