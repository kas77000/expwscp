"""Copy the live config files of the algo servers into one folder per instance (command line).

Read-only. For a window with tick boxes, and to deploy files, run config_gui.py instead.

Setup (once):   pip install playwright        (uses the installed Edge, no browser download)
The first run asks for the address of the tool's main page and saves it in settings.json.

Usage:
    python fetch_configs.py                 # asks which instances
    python fetch_configs.py --all           # all default instances
    python fetch_configs.py APIA APIC M     # only these (a single letter means API<letter>)

Result:  <config folder>/APIA/ai.brokerweight.properties, <config folder>/APIA/ai.venue.properties, ...
Re-running an instance overwrites its files with the latest version. Files the tool
reports as "does not exist" on an instance are skipped.
"""
import argparse
import re
import sys
from pathlib import Path

from algotool import DEFAULT_PROFILE, INSTANCES, Session, config_folder, save_url, saved_url


def instance_name(token):
    """Turn what the user typed (a number in the list, one letter, or a name) into an instance name."""
    if token.isdigit() and 1 <= int(token) <= len(INSTANCES):
        return INSTANCES[int(token) - 1]
    if len(token) == 1:
        return "API" + token
    return token


def pick_instances(args):
    """The instances to fetch: --all, the ones on the command line, or the ones typed at the prompt."""
    if args.all:
        return list(INSTANCES)
    raw = " ".join(args.instances)
    if not raw:
        for number, name in enumerate(INSTANCES, 1):
            print(f"  {number:2}. {name}")
        raw = input("Which instances? Numbers or names, e.g. '1 3 APIM' (Enter = all): ")
    tokens = [token for token in re.split(r"[,;\s]+", raw.strip().upper()) if token]
    if "ALL" in tokens:
        return list(INSTANCES)
    picked = []
    for name in map(instance_name, tokens):
        if name not in picked:
            picked.append(name)
    return picked or list(INSTANCES)


def parse_args(argv=None):
    """Read the command line."""
    parser = argparse.ArgumentParser(description="Copy algo server config files into one folder per instance (read-only).")
    parser.add_argument("instances", nargs="*", help="instances to refresh, e.g. APIA APIC (default: ask)")
    parser.add_argument("--all", action="store_true", help="fetch all default instances: " + " ".join(INSTANCES))
    parser.add_argument("--out", default=str(config_folder()),
                        help="config folder (default: the one chosen in the window, else Documents\\AlgoConfigs)")
    parser.add_argument("--url", help="address of the tool's main page (default: the one saved in settings.json)")
    parser.add_argument("--timeout", type=float, default=30, help="seconds to wait for each page / file load")
    parser.add_argument("--channel", default="msedge", help="browser to drive: msedge or chrome (installed), or chromium (Playwright's own)")
    parser.add_argument("--headless", action="store_true", help="do not show the browser window")
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE), help="browser profile folder, keeps the login")
    return parser.parse_args(argv)


def tool_url(args):
    """The tool address: --url, the saved one, or asked once and then saved."""
    url = args.url or saved_url()
    if not url:
        url = input("Address of the tool's main page (the page with the instance table): ").strip()
        if not url:
            sys.exit("No address given.")
        save_url(url)
    return url


def fetch_all(session, todo):
    """Fetch each instance, carrying on after a failure. Returns ({instance: reason}, [warnings])."""
    failed, warnings = {}, []
    for name in todo:
        print(f"\n{name}")
        try:
            warnings += session.fetch(name)
        except Exception as error:  # pylint: disable=broad-exception-caught  # keep going with the others
            failed[name] = (str(error).splitlines() or [type(error).__name__])[0]
            print(f"    FAILED: {failed[name]}")
            print(f"    page HTML saved in {session.dump_debug(name)}")
    return failed, warnings


def main(argv=None):
    """Run from the command line. Exits with 1 if an instance failed."""
    args = parse_args(argv)
    url = tool_url(args)
    todo = pick_instances(args)
    print("Fetching:", " ".join(todo))
    with Session(url, args.out, args.timeout, args.channel, args.headless, args.profile,
                 ask=lambda message: input(f"\n{message}\nPress Enter to continue... ")) as session:
        failed, warnings = fetch_all(session, todo)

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
