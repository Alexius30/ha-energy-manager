"""Exercise the actual UI Core release, without a real HA account or device writes."""
import os
from pathlib import Path
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CORE = Path(os.environ["UI_CORE_CHECKOUT"]).resolve() / "custom_components/ha_ui_core_alexius30/www"
WWW = ROOT / "custom_components/ha_energy_manager/www"
assert (CORE / "v1.js").is_file() and (CORE / "logs.js").is_file()

FIXTURE = b"""<!doctype html><meta name="viewport" content="width=device-width">
<section id="existing">Lokales Protokoll</section><section id="shared"></section>
<script type="module">
import {mountSharedLogs} from "/ha-ui-core-alexius30/ui-core-adapter.mjs";
window.calls = []; window.subscriptionClosed = 0;
window.start = (admin=true, deny=false, custom) => {
 const hass = {user:{is_admin:admin},callWS: async message => {
   calls.push(message);
   if(deny) throw Error("unauthorized");
   return {page:0,total:1,stats:{root:1,dependent:0,events:1},days:[[1798243200,1]],
     entries:[{id:"sample",source:"ha_energy_manager",level:"error",code:"storage.failed",message:"Speicherfehler",
       first:1798243200,last:1798243200,count:1,resolved:false,chain:[]}],settings:{}};
 },connection:{subscribeMessage: async()=>()=>{subscriptionClosed++}}};
 return mountSharedLogs(document.querySelector("#shared"),()=>hass,custom);
};
</script>"""


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(FIXTURE)
        else:
            super().do_GET()

    def translate_path(self, path):
        if path.startswith("/ha-ui-core-alexius30/"):
            return str(CORE / path.split("/")[-1])
        return str(WWW / path.split("/")[-1])


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("CHROMIUM_EXECUTABLE") or None)
        page = browser.new_page(viewport={"width":390,"height":800})
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        url = f"http://127.0.0.1:{server.server_port}/"

        def open_page():
            page.goto(url)
            page.wait_for_function("typeof window.start === 'function'")

        open_page()
        assert not page.evaluate("start(false)")
        assert page.evaluate("calls.length") == 0
        assert page.locator("#existing").inner_text() == "Lokales Protokoll"

        assert page.evaluate("start()")
        row=page.locator('details.log-row[data-id="sample"]')
        row.locator("summary").get_by_text("Speicherfehler",exact=True).wait_for()
        assert row.locator("summary b").inner_text()=="Fehler"
        assert not row.locator("p").last.is_visible()
        row.locator("summary").click()
        row.get_by_text("1×",exact=False).wait_for()
        assert page.evaluate("calls.every(m => m.type==='ha_ui_core_alexius30/logs' && m.source==='ha_energy_manager')")
        page.evaluate("document.querySelector('#shared').replaceChildren()")
        page.wait_for_function("subscriptionClosed === 1")

        open_page()
        page.evaluate("start(true,true)")
        page.get_by_text("Zentrales Logcenter nicht verfügbar", exact=False).wait_for()
        assert page.evaluate("calls.length") == 1
        assert page.locator("#existing").inner_text() == "Lokales Protokoll"

        open_page()
        page.route("**/ha-ui-core-alexius30/**", lambda route: route.abort())
        assert not page.evaluate("start()")
        page.get_by_text("Zentrales Logcenter nicht verfügbar", exact=False).wait_for()
        assert page.evaluate("calls.length") == 0
        page.unroute_all()

        open_page()
        assert not page.evaluate("start(true,false,async()=>null)")
        assert page.evaluate("calls.length") == 0
        # A late response must never mount into a page that has been navigated away from.
        assert not page.evaluate("""async()=>{const result=start(true,false,async()=>{
          await new Promise(r=>setTimeout(r,10));return {};
        }); document.querySelector('#shared').remove(); return await result}""")
        assert page.evaluate("calls.length") == 0
        assert not errors, errors
        browser.close()
finally:
    server.shutdown()
