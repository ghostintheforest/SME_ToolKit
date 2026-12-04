

"""Shared Edge session for PTS and CVSQ.

One Edge window, started with remote debugging on port 9222 and its
own profile folder (edge_debug_profile), so every tool opens tabs in the same place.
"""
import json
import threading
import shutil
import subprocess
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright

DEBUG_PORT = 9222
DEBUG_URL = f"http://127.0.0.1:{DEBUG_PORT}"
# Separate from ford_browser_profile, which fsa_api.py opens with
# launch_persistent_context. Two browsers cannot share one profile folder.
PROFILE_DIR = Path(__file__).resolve().parent.parent / "edge_debug_profile"
LAUNCH_TIMEOUT_S = 15

# Only CDP target IDs explicitly created by Consult Eater are eligible for cleanup.
_owned_targets = set()
_owned_lock = threading.Lock()

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


class EdgeSessionError(Exception):
    """Raised when the shared Edge window cannot be reached."""


def is_debug_edge_running():
    """True if something answers on the debug port."""
    try:
        with urllib.request.urlopen(f"{DEBUG_URL}/json/version", timeout=1) as response:
            return "Browser" in json.load(response)
    except Exception:
        return False


def _find_edge():
    for path in EDGE_PATHS:
        if Path(path).exists():
            return path
    found = shutil.which("msedge")
    if found:
        return found
    raise EdgeSessionError("Microsoft Edge was not found.")


def ensure_edge(start_url=None):
    """Start the debug Edge window if needed.

    Returns "running" if it was already up, or "launched" if we started it.
    When launched, start_url is opened as its first tab.
    """
    if is_debug_edge_running():
        return "running"

    command = [
        _find_edge(),
        f"--remote-debugging-port={DEBUG_PORT}",
        f"--user-data-dir={PROFILE_DIR}",
        "--no-first-run",
    ]
    if start_url:
        command.append(start_url)

    subprocess.Popen(command, close_fds=True)

    deadline = time.monotonic() + LAUNCH_TIMEOUT_S
    while time.monotonic() < deadline:
        if is_debug_edge_running():
            return "launched"
        time.sleep(0.5)

    raise EdgeSessionError(
        f"Edge started but port {DEBUG_PORT} never answered. "
        "Close any Edge window already using edge_debug_profile and try again."
    )


@contextmanager
def edge_context():
    """Connect to the shared Edge window and yield its browser context."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(DEBUG_URL, timeout=5000)
        if not browser.contexts:
            raise EdgeSessionError("Edge has no open browser context.")
        yield browser.contexts[0]


def find_tab(context, url_prefix):
    """Return the newest tab whose address starts with url_prefix."""
    for page in reversed(context.pages):
        if page.url.startswith(url_prefix):
            return page
    return None


def register_owned_tab(context, page):
    """Record a specific tab, never an existing tab found by URL alone."""
    session = context.new_cdp_session(page)
    try:
        target = session.send("Target.getTargetInfo")["targetInfo"]["targetId"]
        with _owned_lock:
            _owned_targets.add(target)
    finally:
        session.detach()
    return page


def close_owned_tabs():
    """Close only recorded CDP targets, leaving other Edge tabs untouched."""
    with _owned_lock:
        targets = set(_owned_targets)
    if not targets or not is_debug_edge_running():
        return {"closed": 0, "remaining": len(targets)}
    closed = set()
    seen = set()
    with edge_context() as context:
        for page in list(context.pages):
            try:
                session = context.new_cdp_session(page)
                try:
                    target = session.send("Target.getTargetInfo")["targetInfo"]["targetId"]
                finally:
                    session.detach()
                seen.add(target)
                if target in targets:
                    page.close(run_before_unload=False)
                    closed.add(target)
            except Exception:
                # Leave failed targets registered for a later retry.
                continue
    with _owned_lock:
        _owned_targets.difference_update(closed | (targets - seen))
        return {"closed": len(closed), "remaining": len(_owned_targets)}


def open_tab(context, url, timeout=10000):
    """Open url as a new tab in the existing window, not a new window."""
    web_pages = [page for page in context.pages if page.url.startswith("http")]
    if not web_pages:
        page = context.new_page()
        page.goto(url, timeout=timeout)
        return register_owned_tab(context, page)

    opener = web_pages[-1]
    with opener.expect_popup(timeout=timeout) as popup:
        opener.evaluate("(url) => window.open(url, '_blank')", url)
    return register_owned_tab(context, popup.value)



