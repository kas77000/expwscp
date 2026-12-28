"""Copy the live config files of the algo servers into one folder per instance.

Read-only: it ticks one instance, clicks "Change Config File", then for every
entry of the "Config File" dropdown clicks "load file" and saves the text box.
It never clicks Submit, Cancel, Restart Server, Stop Server Only or Roll Back
Jar Files, and it refuses to click a button whose onclick is not the expected one.

Setup (once):   pip install playwright        (uses the installed Edge, no browser download)
The first run asks for the address of the tool's main page and remembers it in tool_url.txt.

Usage:
    python fetch_configs.py                 # asks which instances
    python fetch_configs.py --all           # the 11 default instances
    python fetch_configs.py APIA APIC M     # only these (a single letter means API<letter>)

Result:  configs/APIA/ai.brokerweight.properties, configs/APIA/ai.venue.properties, ...
Re-running an instance overwrites its folder content with the latest version.
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Error as PWError
from playwright.sync_api import sync_playwright

URL_FILE = Path(__file__).resolve().parent / "tool_url.txt"  # local only, not committed
INSTANCES = ["APIA", "APIB", "APIC", "APID", "APIE", "APIF", "APIG", "APIH", "APII", "APIL", "APIM"]

CHANGE_BTN = 'input[type="button"][value="Change Config File"]'
FILE_SELECT = 'select[name="targetfile"]'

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


def find_frame(ctx, selector, timeout):
    """Return the frame (in any tab) that contains selector, or None."""
    end = time.time() + timeout
    while True:
        for page in ctx.pages:
            for frame in page.frames:
                try:
                    if frame.query_selector(selector):
                        return frame
                except PWError:
                    pass  # frame is navigating
        if time.time() >= end:
            return None
        time.sleep(0.25)


def click_checked(frame, value, expected_call):
    """Click the button with this label, only if its onclick calls expected_call."""
    button = frame.locator(f'input[type="button"][value="{value}"]')
    onclick = button.get_attribute("onclick") or ""
    if expected_call.lower() not in onclick.lower():
        raise RuntimeError(f'button "{value}" has onclick="{onclick}", expected {expected_call}(); not clicking')
    button.click()


def config_state(ctx):
    frame = find_frame(ctx, FILE_SELECT, 0)
    if frame is None:
        return None
    try:
        return frame.evaluate(STATE_JS)
    except PWError:
        return None


def open_main(ctx, args):
    for extra in ctx.pages[1:]:
        extra.close()
    ctx.pages[0].goto(args.url, wait_until="domcontentloaded")
    frame = find_frame(ctx, CHANGE_BTN, args.timeout)
    if frame is None and not args.headless:
        input('\nCannot see the server list. Log in / open the tool in the browser window '
              'until the instance table is visible, then press Enter here... ')
        frame = find_frame(ctx, CHANGE_BTN, args.timeout)
    if frame is None:
        raise RuntimeError('the "Change Config File" button was not found on the page')
    return frame


def load_file(ctx, filename, responses, timeout):
    """Select filename, click "load file", wait for the new content, return the page state."""
    frame = find_frame(ctx, FILE_SELECT, timeout)
    if frame is None:
        raise RuntimeError("config page disappeared")
    before = frame.evaluate(STATE_JS)
    frame.evaluate("() => { window.__cfgfetch = true; }")
    frame.select_option(FILE_SELECT, value=filename)
    seen = responses[0]
    click_checked(frame, "load file", "loaddata")

    end = time.time() + timeout
    last = None
    while time.time() < end:
        time.sleep(0.4)
        state = config_state(ctx)
        if state is None or state["text"] is None:
            last = None
            continue
        reacted = (not state["marker"]) or state["text"] != before["text"] or responses[0] > seen
        if reacted and state == last:  # page answered and content is stable
            return state
        last = state
    raise RuntimeError(f"timed out waiting for {filename} to load")


def fetch_instance(ctx, name, args, responses):
    frame = open_main(ctx, args)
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
    click_checked(frame, "Change Config File", "changeconfig")

    cfg = find_frame(ctx, FILE_SELECT, args.timeout)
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

    folder = Path(args.out) / name
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {"instance": name, "server": rows[name], "fetched_at": datetime.now().isoformat(timespec="seconds"),
                "files": {}}
    warnings = []
    contents = {}
    for filename in filenames:
        state = load_file(ctx, filename, responses, args.timeout)
        text = state["text"]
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
        (folder / Path(filename).name).write_bytes(text.encode("utf-8"))
        manifest["files"][filename] = {"bytes": len(text.encode("utf-8")), "lines": text.count("\n") + 1,
                                       "warnings": notes}
        print(f"    {filename:32} {len(text):>8} chars" + (f"   WARNING: {'; '.join(notes)}" if notes else ""))
        warnings += [f"{name}/{filename}: {note}" for note in notes]
    (folder / "_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return warnings


def dump_debug(ctx, name, out):
    folder = Path(out) / "_debug"
    folder.mkdir(parents=True, exist_ok=True)
    count = 0
    for page in ctx.pages:
        for frame in page.frames:
            try:
                (folder / f"{name}_{count}.html").write_text(frame.content(), encoding="utf-8")
                count += 1
            except PWError:
                pass
    return folder


def pick_instances(args):
    if args.all:
        return list(INSTANCES)
    raw = " ".join(args.instances)
    if not raw:
        for number, name in enumerate(INSTANCES, 1):
            print(f"  {number:2}. {name}")
        raw = input("Which instances? Numbers or names, e.g. '1 3 APIM' (Enter = all): ")
    picked = []
    for token in re.split(r"[,;\s]+", raw.strip().upper()):
        if not token:
            continue
        if token == "ALL":
            return list(INSTANCES)
        if token.isdigit() and 1 <= int(token) <= len(INSTANCES):
            token = INSTANCES[int(token) - 1]
        elif len(token) == 1:
            token = "API" + token
        if token not in picked:
            picked.append(token)
    return picked or list(INSTANCES)


def main():
    parser = argparse.ArgumentParser(description="Copy algo server config files into one folder per instance (read-only).")
    parser.add_argument("instances", nargs="*", help="instances to refresh, e.g. APIA APIC (default: ask)")
    parser.add_argument("--all", action="store_true", help="fetch all default instances: " + " ".join(INSTANCES))
    parser.add_argument("--out", default="configs", help="output folder (default: configs)")
    parser.add_argument("--url", help="address of the tool's main page (default: saved in tool_url.txt)")
    parser.add_argument("--timeout", type=float, default=30, help="seconds to wait for each page / file load")
    parser.add_argument("--channel", default="msedge", help="installed browser to drive: msedge or chrome")
    parser.add_argument("--headless", action="store_true", help="do not show the browser window")
    parser.add_argument("--profile", default=str(Path(__file__).resolve().parent / ".browser-profile"),
                        help="browser profile folder, keeps the login between runs")
    args = parser.parse_args()
    if not args.url and URL_FILE.exists():
        args.url = URL_FILE.read_text(encoding="utf-8").strip()
    if not args.url:
        args.url = input("Address of the tool's main page (the page with the instance table): ").strip()
        if not args.url:
            sys.exit("No address given.")
        URL_FILE.write_text(args.url + "\n", encoding="utf-8")
        print(f"Saved in {URL_FILE}")

    todo = pick_instances(args)
    print("Fetching:", " ".join(todo))
    failed, warnings = {}, []
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(args.profile, channel=args.channel, headless=args.headless)
        responses = [0]

        def on_response(_response):
            responses[0] += 1

        def on_dialog(dialog):
            print(f"    [dialog accepted] {dialog.message}")
            dialog.accept()

        ctx.on("response", on_response)
        ctx.on("dialog", on_dialog)
        if not ctx.pages:
            ctx.new_page()
        for name in todo:
            print(f"\n{name}")
            try:
                warnings += fetch_instance(ctx, name, args, responses)
            except Exception as error:  # keep going with the other instances
                failed[name] = str(error).splitlines()[0]
                print(f"    FAILED: {failed[name]}")
                print(f"    page HTML saved in {dump_debug(ctx, name, args.out)}")
        ctx.close()

    done = [name for name in todo if name not in failed]
    print(f"\nDone: {len(done)} ok ({' '.join(done) or '-'}), {len(failed)} failed, {len(warnings)} warnings")
    for name, reason in failed.items():
        print(f"  FAILED  {name}: {reason}")
    for warning in warnings:
        print(f"  WARNING {warning}")
    print(f"Output folder: {Path(args.out).resolve()}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
