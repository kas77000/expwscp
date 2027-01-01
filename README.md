# AI3 Configs Manager

A small Windows app that copies the config files of the algo server instances to a local
folder, and sends edited files back. It works by driving the existing web tool
(`algoServerMainTool.jsp`) in a browser, exactly as you would by hand.

## What it does

**Fetch.** For each instance you tick, the app opens the tool, ticks that instance, clicks
*Change Config File*, loads every entry of the *Config File* list and saves it in
`<config folder>/<instance>/`. Files the tool reports as "does not exist" on an instance
are skipped.

**Deploy.** A grid of files by instances shows what you have locally. Tick what to send;
each instance only ever receives its own local file. For every tick the app:

1. loads the live version and shows you the differences with your local file,
2. waits for you to press **Deploy**, **Skip this one** or **Stop everything**,
3. saves a backup of the live version in `<config folder>/_backups/<instance>/`,
4. clicks *Submit*, then reads the file back from the server to check it matches.

**What it never does.** The only buttons it clicks are *Change Config File*, *load file*
and, after your confirmation, *Submit*. It never clicks *Restart Server*, *Stop Server
Only*, *Roll Back Jar Files* or *Cancel*, and it stops if more than one instance is ticked
or if the page is not on the instance and file you chose.

Instances handled: APIA to APIH, APII, APIL, APIM and IFDEVA (the QA instance).

## Setup

You need Windows with Microsoft Edge and Python 3.10 or later.

```
pip install -r requirements.txt
```

No browser download is needed: the app uses the installed Edge.

## Launching the app

Double-click **`AlgoConfigs.cmd`**. It works from a shared folder and offers to install the
one missing package if needed. You can also run `python config_gui.py`.

The first time:

1. Paste the address of the tool's main page (the page with the instance table) in
   **Tool address**.
2. Choose where to keep the config files with **Browse...** next to **Config folder**.

Both are saved in `settings.json` next to the code, so everybody using the same shared copy
gets the same address and folder. Each user's browser login is kept separately, in
`%LOCALAPPDATA%\AlgoConfigTool`.

If the instance table does not appear because you need to log in first, the app tells you:
log in in the browser window that opened, then continue.

### Command line

To fetch without the window:

```
python fetch_configs.py              # asks which instances
python fetch_configs.py --all        # all of them
python fetch_configs.py APIA APIC M  # only these (one letter means API<letter>)
```

Deploying is only available in the window.

## Files

| File | Purpose |
|---|---|
| `AlgoConfigs.cmd` | Launcher: double-click to open the app |
| `config_gui.py` | The window |
| `algotool.py` | The logic that drives the web tool (fetch and deploy) |
| `fetch_configs.py` | Command-line fetch |
| `app.ico` | The app icon |
| `tests/` | Automated tests |

To use the app from a shared folder, the first five are enough.

Not in the repository, created when you use the app: `settings.json` (tool address and
config folder) and the config folder itself.

## Tests

The tests run against a fake copy of the tool (`tests/mock_tool.py`) that is started on
your own machine. They never contact a real server. They do start a hidden Edge window.

```
pip install -r requirements-dev.txt
python -m pytest
```

They take a few minutes. Useful options:

| Setting | Effect |
|---|---|
| `python -m pytest tests/test_algotool.py` | Only the fetch and deploy logic |
| `python -m pytest --cov` | Also measure how much of the code the tests reach |
| `ALGOTOOL_TEST_CHANNEL=chromium` | Use Playwright's own browser instead of Edge (run `python -m playwright install chromium` first) |
| `ALGOTOOL_TEST_TIMEOUT=60` | Seconds allowed per page load, for a slow machine (default 20) |
