"""Drive the algo server tool in a browser: fetch config files and deploy edited ones.

Used by fetch_configs.py (command line) and config_gui.py (window).

The only buttons it ever clicks are "Change Config File", "load file" and, for a
deploy the user confirmed, "Submit". Each is clicked only if its onclick is the
expected one. It never clicks Restart Server, Stop Server Only, Roll Back Jar Files
or Cancel.
"""
import difflib
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Error as PWError
from playwright.sync_api import sync_playwright

# The code can sit in a shared folder. The tool address and the config folder are the same for
# everybody and are saved next to the code; only the browser login is kept per user.
HERE = Path(__file__).resolve().parent
SETTINGS_FILE = HERE / "settings.json"  # tool address and config folder, shared (not committed)
URL_FILE = HERE / "tool_url.txt"  # older place for the tool address, still read
DEFAULT_PROFILE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AlgoConfigTool" / "browser-profile"
INSTANCES = ["APIA", "APIB", "APIC", "APID", "APIE", "APIF", "APIG", "APIH", "APII", "APIL", "APIM", "IFDEVA"]

CHANGE_BTN = 'input[type="button"][value="Change Config File"]'
FILE_SELECT = 'select[name="targetfile"]'
TEXTAREA = 'textarea[name="newdata"]'
MISSING_RE = re.compile(r"^\S+ does not exist at \S+\.\s*Please select another file\.?$")

ROWS_JS = """() => {
  const rows = {};
  for (const tr of document.querySelectorAll('tr')) {
    if (tr.querySelector('tr') || !tr.querySelector('input[type=checkbox]')) continue;
    const cells = [...tr.cells].map(c => c.innerText.trim()).filter(Boolean);
    if (cells.length >= 2) rows[cells[0]] = cells[1];
  }
  return rows;
}"""

STATE_JS = """() => {
  const q = n => document.querySelector('[name="' + n + '"]');
  const val = n => (q(n) ? q(n).value : null);
  return {marker: !!window.__cfgfetch, text: val('newdata'), selected: val('targetfile'),
          mserver: val('mserver'), oldfile: val('oldfile')};
}"""


class NotOnServer(RuntimeError):
    """The file does not exist on that instance; nothing was sent."""


def is_missing(text):
    """True for the tool's "<file> does not exist at <instance>. Please select another file." text."""
    return bool(MISSING_RE.match(text.strip()))


def load_settings():
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_setting(key, value):
    """Save one setting next to the code. Returns False if that folder cannot be written."""
    settings = load_settings()
    if settings.get(key) == value:
        return True
    settings[key] = value
    try:
        SETTINGS_FILE.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except OSError:
        return False
    return True


def saved_url():
    """The saved tool address."""
    url = load_settings().get("url", "")
    if not url and URL_FILE.exists():
        url = URL_FILE.read_text(encoding="utf-8").strip()
    return url


def save_url(url):
    return save_setting("url", url.strip())


def config_folder():
    """Where the config files are kept (one subfolder per instance)."""
    return Path(load_settings().get("config_folder") or Path.home() / "Documents" / "AlgoConfigs")


def local_files(out, instance):
    """Config files already fetched for this instance."""
    folder = Path(out) / instance
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and not p.name.startswith("_"))


class Session:
    """One browser window on the tool. Use as a context manager, from a single thread."""

    def __init__(self, url, out="configs", timeout=30, channel="msedge", headless=False,
                 profile=DEFAULT_PROFILE, log=print, ask=None):
        self.url, self.out, self.timeout = url, Path(out), timeout
        self.channel, self.headless, self.profile = channel, headless, str(profile)
        self.log = log
        self.ask = ask  # ask(message): block until the user says the page is ready; None = never ask
        self.responses = 0
        self.dialogs = []

    def __enter__(self):
        self._pw = sync_playwright().start()
        try:
            self.ctx = self._pw.chromium.launch_persistent_context(self.profile, channel=self.channel,
                                                                   headless=self.headless)
        except Exception:
            self._pw.stop()
            raise
        self.ctx.on("response", self._on_response)
        self.ctx.on("dialog", self._on_dialog)
        if not self.ctx.pages:
            self.ctx.new_page()
        return self

    def __exit__(self, *exc):
        try:
            self.ctx.close()
        except PWError:
            pass
        finally:
            self._pw.stop()

    def _on_response(self, _response):
        self.responses += 1

    def _on_dialog(self, dialog):
        self.dialogs.append(dialog.message)
        self.log(f'    [popup, clicked OK] "{dialog.message}"')
        dialog.accept()

    # ---- page helpers -------------------------------------------------------

    def _find_frame(self, selector, timeout):
        """Return the frame (in any tab) that contains selector, or None."""
        end = time.time() + timeout
        while True:
            for page in self.ctx.pages:
                for frame in page.frames:
                    try:
                        if frame.query_selector(selector):
                            return frame
                    except PWError:
                        pass  # frame is navigating
            if time.time() >= end:
                return None
            time.sleep(0.25)

    @staticmethod
    def _click_checked(frame, value, expected_call):
        """Click the button with this label, only if its onclick calls expected_call."""
        button = frame.locator(f'input[type="button"][value="{value}"]')
        onclick = button.get_attribute("onclick") or ""
        if expected_call.lower() not in onclick.lower():
            raise RuntimeError(f'button "{value}" has onclick="{onclick}", expected {expected_call}(); not clicking')
        button.click()

    def _state(self):
        frame = self._find_frame(FILE_SELECT, 0)
        if frame is None:
            return None
        try:
            return frame.evaluate(STATE_JS)
        except PWError:
            return None

    def _close_extra_tabs(self):
        for extra in self.ctx.pages[1:]:
            try:
                extra.close()
            except PWError:
                pass

    def open_instance(self, name):
        """Tick name on the main page, click "Change Config File". Returns (server host, file names)."""
        self._close_extra_tabs()
        self.ctx.pages[0].goto(self.url, wait_until="domcontentloaded")
        frame = self._find_frame(CHANGE_BTN, self.timeout)
        if frame is None and self.ask and not self.headless:
            self.ask("Cannot see the server list.\n\nLog in / open the tool in the browser window until the "
                     "instance table is visible, then continue.")
            frame = self._find_frame(CHANGE_BTN, self.timeout)
        if frame is None:
            raise RuntimeError('the "Change Config File" button was not found on the page')

        rows = frame.evaluate(ROWS_JS)
        if name not in rows:
            raise RuntimeError(f"{name} is not in the table (page lists: {', '.join(rows)})")
        box = frame.locator(f"xpath=//tr[not(.//tr)][td[normalize-space(.)='{name}']]//input[@type='checkbox']")
        if box.count() != 1:
            raise RuntimeError(f"expected 1 checkbox on the {name} row, found {box.count()}")
        frame.evaluate("() => document.querySelectorAll('input[type=checkbox]').forEach(c => { c.checked = false; })")
        box.check()
        checked = frame.evaluate("() => document.querySelectorAll('input[type=checkbox]:checked').length")
        if checked != 1:
            raise RuntimeError(f"{checked} checkboxes are ticked instead of 1; stopping")
        self._click_checked(frame, "Change Config File", "changeconfig")

        cfg = self._find_frame(FILE_SELECT, self.timeout)
        if cfg is None:
            raise RuntimeError("the config page (Config File dropdown) did not open")
        state = cfg.evaluate(STATE_JS)
        if state["mserver"] is not None:
            on_page = state["mserver"]
        else:
            found = re.search(r"algo server:\s*(\S+)", cfg.inner_text("body"))
            on_page = found.group(1) if found else None
        if on_page != name:
            raise RuntimeError(f"config page is for {on_page!r}, not {name}")
        filenames = cfg.evaluate("s => [...document.querySelector(s).options].map(o => o.value)", FILE_SELECT)
        return rows[name], filenames

    def load_file(self, filename):
        """Select filename, click "load file", wait for the new content, return the page state."""
        frame = self._find_frame(FILE_SELECT, self.timeout)
        if frame is None:
            raise RuntimeError("config page disappeared")
        before = frame.evaluate(STATE_JS)
        frame.evaluate("() => { window.__cfgfetch = true; }")
        frame.select_option(FILE_SELECT, value=filename)
        seen = self.responses
        self._click_checked(frame, "load file", "loaddata")

        end = time.time() + self.timeout
        last = None
        while time.time() < end:
            time.sleep(0.4)
            state = self._state()
            if state is None or state["text"] is None:
                last = None
                continue
            reacted = (not state["marker"]) or state["text"] != before["text"] or self.responses > seen
            if reacted and state == last:  # page answered and content is stable
                return state
            last = state
        raise RuntimeError(f"timed out waiting for {filename} to load")

    # ---- fetch --------------------------------------------------------------

    def fetch(self, name):
        """Save every existing config file of this instance. Returns a list of warnings."""
        server, filenames = self.open_instance(name)
        folder = self.out / name
        folder.mkdir(parents=True, exist_ok=True)
        manifest = {"instance": name, "server": server, "fetched_at": datetime.now().isoformat(timespec="seconds"),
                    "files": {}, "not_on_server": []}
        warnings, contents = [], {}
        for filename in filenames:
            state = self.load_file(filename)
            text = state["text"]
            target = folder / Path(filename).name
            if is_missing(text):
                manifest["not_on_server"].append(filename)
                # drop a placeholder saved by an earlier version of this script
                if target.exists() and is_missing(target.read_text(encoding="utf-8", errors="replace")):
                    target.unlink()
                self.log(f"    {filename:32} does not exist on {name}, skipped")
                continue
            notes = []
            if state["selected"] != filename:
                notes.append(f"dropdown shows {state['selected']} after loading")
            if state["oldfile"] and f"{name}_{filename}" not in state["oldfile"]:
                notes.append(f"server-side path is {state['oldfile']}")
            if not text.strip():
                notes.append("content is empty")
            same = [other for other, body in contents.items() if body == text and text.strip()]
            if same:
                notes.append(f"identical to {same[0]}")
            contents[filename] = text
            target.write_bytes(text.encode("utf-8"))
            manifest["files"][filename] = {"bytes": len(text.encode("utf-8")), "lines": text.count("\n") + 1,
                                           "warnings": notes}
            self.log(f"    {filename:32} {len(text):>8} chars" + (f"   WARNING: {'; '.join(notes)}" if notes else ""))
            warnings += [f"{name}/{filename}: {note}" for note in notes]
        (folder / "_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        self._close_extra_tabs()
        return warnings

    # ---- deploy -------------------------------------------------------------

    def _check_target(self, name, filename, state):
        """Stop unless the config page is on exactly this instance and file."""
        expected = f"{name}_{filename}"
        if state["mserver"] != name or state["selected"] != filename or expected not in (state["oldfile"] or ""):
            raise RuntimeError(f"page is not on {name} / {filename} (instance={state['mserver']}, "
                               f"file={state['selected']}, server path={state['oldfile']}); not deploying")

    def deploy(self, name, filename, confirm):
        """Replace filename on instance name with its local copy.

        confirm(name, filename, diff_text) -> bool is called with the live-vs-local diff
        before anything is sent. Returns "deployed", "identical" or "cancelled".
        Raises NotOnServer if the file does not exist on that instance.
        """
        local_path = self.out / name / Path(filename).name
        try:
            local = local_path.read_bytes().decode("utf-8").replace("\r\n", "\n")
        except UnicodeDecodeError:
            raise RuntimeError(f"{local_path} is not valid UTF-8; not deploying")
        if not local.strip():
            raise RuntimeError(f"{local_path} is empty; not deploying")
        if is_missing(local):
            raise RuntimeError(f"{local_path} only holds the tool's 'does not exist' message; not deploying")

        _, filenames = self.open_instance(name)
        if filename not in filenames:
            raise NotOnServer(f"{filename} is not in the Config File list of {name}; not deploying")
        state = self.load_file(filename)
        live = state["text"]
        if is_missing(live):
            raise NotOnServer(f"{filename} does not exist on {name}; not deploying")
        self._check_target(name, filename, state)
        if live == local:
            self.log(f"    {filename}: already identical on {name}, nothing to deploy")
            self._close_extra_tabs()
            return "identical"

        backup = self.out / "_backups" / name / f"{Path(filename).name}.{datetime.now():%Y%m%d-%H%M%S}.bak"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(live.encode("utf-8"))
        self.log(f"    live version saved in {backup}")

        diff = "\n".join(difflib.unified_diff(live.split("\n"), local.split("\n"),
                                              f"{name}/{filename} (live)", f"{name}/{filename} (local)", lineterm=""))
        if not confirm(name, filename, diff):
            self.log(f"    {filename}: cancelled, nothing sent")
            self._close_extra_tabs()
            return "cancelled"

        frame = self._find_frame(FILE_SELECT, self.timeout)
        if frame is None:
            raise RuntimeError("config page disappeared; nothing sent")
        frame.fill(TEXTAREA, local)
        state = frame.evaluate(STATE_JS)
        self._check_target(name, filename, state)
        if state["text"] != local:
            raise RuntimeError("the text box does not hold exactly the local file; nothing sent")
        popups = len(self.dialogs)
        self._click_checked(frame, "Submit", "updatedata")

        end = time.time() + self.timeout
        while not any("finished" in message.lower() for message in self.dialogs[popups:]):
            if time.time() > end:
                raise RuntimeError(f'Submit was clicked for {name}/{filename} but the "Your request has been '
                                   f'finished" message did not appear in {self.timeout:.0f}s; check it by hand')
            try:
                self.ctx.pages[0].wait_for_timeout(200)
            except PWError:
                time.sleep(0.2)

        # read it back from the server
        self.open_instance(name)
        after = self.load_file(filename)["text"]
        self._close_extra_tabs()
        if after.rstrip() != local.rstrip():
            check = backup.with_suffix(".after")
            check.write_bytes(after.encode("utf-8"))
            raise RuntimeError(f"{name}/{filename} was submitted, but reading it back gives different content "
                               f"(saved in {check}); check it by hand")
        self.log(f"    {filename}: deployed on {name} and verified by reading it back")
        return "deployed"

    def dump_debug(self, name):
        folder = self.out / "_debug"
        folder.mkdir(parents=True, exist_ok=True)
        count = 0
        for page in self.ctx.pages:
            for frame in page.frames:
                try:
                    (folder / f"{name}_{count}.html").write_text(frame.content(), encoding="utf-8")
                    count += 1
                except PWError:
                    pass
        return folder
