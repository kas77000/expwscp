"""A local stand-in for the algo server tool, so the tests never touch a real server.

It serves the same pages as the real tool (instance table in an iframe, config page with
the Config File dropdown, "load file" and Submit) and records anything that must never
happen: a click on Restart / Stop / Roll Back / Cancel, or a Submit without a load.

Two page behaviours are covered, because the real one is only known from the outside:
  newtab-reload   "Change Config File" opens a new tab, "load file" reloads the page
  sametab-ajax    same tab, "load file" fills the text box without reloading
"""
import html
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

MODES = ("newtab-reload", "sametab-ajax")
SERVERS = {"IFDEVA2": "host-x", "APIA": "host-a", "APIB": "host-b", "APIC": "host-c", "APIJ": "host-j",
           "APIM": "host-m", "IFDEVA": "host-qa"}
FILES = ["ai.brokerweight.properties", "ai.fixmsg.properties", "ai.venue.properties",
         "ai.venueweight.properties", "venuefixtags.xml", "ai.osu.properties", "inforeach.properties"]
MISSING = "ai.osu.properties"  # in the dropdown, but on no instance
USER = "tester"

OUTER = """<html><body><table><tr><td><div id="countrydivcontainer">
<iframe class="tabcontentiframe" src="/perfReport/jsp/inner.jsp" width="900" height="600"></iframe>
</div></td></tr></table></body></html>"""

LOAD_AJAX = """function loaddata() { var f = document.algoNAform;
  fetch('/raw?s=' + f.mserver.value + '&f=' + f.targetfile.value).then(r => r.text()).then(t => {
    f.newdata.value = t; f.oldfile.value = '/apps/x/' + f.mserver.value + '_' + f.targetfile.value + '_tester'; }); }"""
LOAD_RELOAD = """function loaddata() { var f = document.algoNAform; f.requestType.value = 'loaddata';
  f.action = '/perfReport/jsp/changeConfigFile.jsp'; f.submit(); }"""


def default_content(server, name):
    """What a file holds until a test deploys something else."""
    if name == MISSING:
        return f"{name} does not exist at {server}. Please select another file."
    return f"CHECK_EOF:TRUE\n# {name} for {server}\n<tag a=\"1\"> & \u00e9\nBKSE.AT 0\nCITI.AT 800\n"


class MockTool:
    """The fake tool, listening on a free local port."""

    def __init__(self, mode=MODES[0]):
        self.mode = mode
        self.live = {}  # (server, file) -> content deployed by a test
        self.danger = []  # anything that must never happen
        self.submits = []  # "server/file" for every Submit received
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/perfReport/jsp/algoServerMainTool.jsp"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        """Stop listening."""
        self.server.shutdown()
        self.server.server_close()

    def content(self, server, name):
        """The live content of a file."""
        return self.live.get((server, name), default_content(server, name))

    def inner_page(self):
        """The instance table with the four buttons."""
        rows = "".join(f'<tr><td><input type="checkbox" name="algoserver" value="{name}"></td><td>{name}</td>'
                       f"<td>{host}</td></tr>" for name, host in SERVERS.items())
        target = "_blank" if self.mode.startswith("newtab") else "_self"
        return f"""<html><body><form name="algoform" method="post" target="{target}"
 action="/perfReport/jsp/changeConfigFile.jsp"><center>
<table border="1"><tr><td><input type="checkbox" onclick="void 0"></td><td>Algo</td><td>Server</td></tr>{rows}</table>
<br><input type="button" value="Restart Server" onclick="restartserver()">
<input type="button" value="Stop Server Only" onclick="killserver()">
<input type="button" value="Change Config File" onclick="changeconfig()">
<input type="button" value="Roll Back Jar Files" onclick="rollback()"><br>
<input type="hidden" name="userId" value="{USER}"><input type="hidden" name="requestType" value="changeconfig">
<input type="hidden" name="region" value="AP"></center></form>
<script>
function changeconfig() {{ document.algoform.submit(); }}
function danger() {{ fetch('/danger', {{method: 'POST'}}); }}
var restartserver = danger, killserver = danger, rollback = danger;
</script></body></html>"""

    def config_page(self, server, target, loaded):
        """The config page of one instance, with target selected and its content if loaded."""
        options = "".join(f'<option value="{name}"{" selected" if name == target else ""}> {name} </option>'
                          for name in FILES)
        text = html.escape(self.content(server, target)) if loaded else ""
        paths = f"/apps/x/{server}_{target}_{USER}" if loaded else "null"
        load = LOAD_AJAX if self.mode.endswith("ajax") else LOAD_RELOAD
        return f"""<html><body><form name="algoNAform" target="_self" action="/perfReport/servlet/QuickShutVenue"
 method="post"><center>
<br><center>You are going to change the config for algo server: <b>{server}</b></center><br>
<table border="1"><tr><td>Config File</td><td><b><select name="targetfile">{options}</select>
<input type="button" value="load file" onclick="loaddata()"></b></td></tr>
<tr><td>Content</td><td><textarea name="newdata" cols="120" rows="40">{text}</textarea></td></tr></table><br>
<input type="button" value="Submit" onclick="updatedata()"><input type="button" value="Cancel" onclick="cancel()">
<input type="hidden" name="userId" value="{USER}"><input type="hidden" name="requestType">
<input type="hidden" name="comments"><input type="hidden" name="newfile" value="{paths}_new">
<input type="hidden" name="oldfile" value="{paths}">
<input type="hidden" name="region" value="AP"><input type="hidden" name="mserver" value="{server}">
</center></form><script>{load}
function updatedata() {{ var f = document.algoNAform; f.requestType.value = 'updatedata'; f.submit(); }}
function cancel() {{ fetch('/danger', {{method: 'POST'}}); }}</script></body></html>"""

    def get(self, path, query):
        """Answer a GET."""
        if path.endswith("algoServerMainTool.jsp"):
            return OUTER
        if path.endswith("inner.jsp"):
            return self.inner_page()
        if path == "/raw":
            return self.content(query["s"][0], query["f"][0])
        return ""

    def post(self, path, form):
        """Answer a POST; anything but opening a config page, a load or a Submit is recorded as danger."""
        request_type = form.get("requestType", [""])[0]
        if "changeConfigFile" in path:
            server = form.get("mserver", form.get("algoserver", ["?"]))[0]
            return self.config_page(server, form.get("targetfile", [FILES[0]])[0], request_type == "loaddata")
        if "QuickShutVenue" in path and request_type == "updatedata":
            server, target = form["mserver"][0], form["targetfile"][0]
            if f"{server}_{target}" not in form.get("oldfile", [""])[0]:
                self.danger.append("submit without load")
            self.live[(server, target)] = form.get("newdata", [""])[0].replace("\r\n", "\n")
            self.submits.append(f"{server}/{target}")
            return "<html><body><script>alert('Your request has been finished.');</script></body></html>"
        self.danger.append(path)
        return "danger"

    def _handler(self):
        tool = self

        class Handler(BaseHTTPRequestHandler):
            """Passes each request to the MockTool."""

            def log_message(self, format, *args):  # pylint: disable=redefined-builtin
                """Keep the test output quiet."""

            def _send(self, body):
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # pylint: disable=invalid-name
                """Pages and raw file content."""
                url = urlparse(self.path)
                self._send(tool.get(url.path, parse_qs(url.query)))

            def do_POST(self):  # pylint: disable=invalid-name
                """Form posts."""
                length = int(self.headers.get("Content-Length", 0))
                form = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True)
                self._send(tool.post(self.path, form))

        return Handler
