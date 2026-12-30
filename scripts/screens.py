#!/usr/bin/env python3
"""scripts/screens.py — screenshot + overflow/console-error checker for the dockmind UI.

Standalone, runnable as `python scripts/screens.py` from anywhere (paths are resolved
relative to the repo root, not the caller's cwd).

What it does:
  1. Starts the dockmind FastAPI app (`api.main:app`) under uvicorn on a free local
     port, in offline/deterministic mode (`DOCKMIND_LLM_MODE=offline`) and pointed at
     a throwaway temp-dir SQLite file (`DOCKMIND_DB_PATH`), so this never touches any
     real data file. Waits for `/health` to return 200 before doing anything else.
  2. Uses Playwright Chromium to open the app at each of the required viewports and
     saves a PNG to docs/ui_glass/screens/<w>x<h>.png. At each viewport it asserts
     `document.documentElement.scrollWidth <= document.documentElement.clientWidth`
     (no horizontal overflow) and collects any browser console errors / uncaught page
     errors.
  3. Also captures an empty-state and an API-error-state screenshot at 1440x900 and
     375x812, using mechanisms the app already exposes (no new endpoints invented):
       - empty state: the Glass shell's "Needs attention" rail/drawer/sheet and the
         bottom timeline are driven entirely by whatever `GET /api/alerts` returns
         (`app.js`'s `needsAttentionP1`/`needsAttentionP2`/`laneChips()`), so we
         intercept that one real endpoint at the network layer and fulfill it with
         `[]` instead of hitting the seeded demo DB — a genuine "zero alerts" state
         for the real `ui-glass` build (header, rails, map, timeline all render
         normally; only the alert-derived panels show the §4.14 empty banner). The
         live SSE stream (`/api/stream`) is aborted too, same as the error-state
         capture below, so a replayed alert can't repopulate the list a moment
         after load.
       - API-error state: `ui/api.js` already has a documented runtime fallback —
         it pings `/health` once per page session and, if that fails, treats every
         endpoint call as if `MOCK` were true for the rest of the session (serving
         `ui/mock/*.json` instead). We reproduce "backend unreachable" at the
         network layer (Playwright route interception aborts `/health` and
         `/api/*`, but leaves the static `mock/*.json` files and the app's own
         JS/CSS reachable) rather than killing the uvicorn process, because killing
         the process would also take down the static file server the page itself is
         loaded from.
  4. Prints a clear PASS/FAIL summary per viewport (widths with horizontal overflow,
     and any console errors, listed explicitly).

Prerequisites: `pip install playwright && python -m playwright install chromium`. If
that install can't complete (no network egress, etc.), this script will try the
pre-installed browser at /opt/pw-browsers/chromium instead and say so; if neither
chromium is available it exits with a clear message instead of crashing with a
confusing traceback.
"""
from __future__ import annotations

import glob
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCREENS_DIR = REPO_ROOT / "docs" / "ui_glass" / "screens"

# Required breakpoints, per phases/PHASE_UI_GLASS.md's acceptance criteria and
# roles/FRONTEND_DEV.md's scope item 3: 360, 375, 414, 768, 1024, 1280, 1440, 1920
# and 844x390 (landscape phone). Heights are representative device viewport heights.
VIEWPORTS = [
    (360, 740),
    (375, 812),
    (414, 896),
    (844, 390),
    (768, 1024),
    (1024, 768),
    (1280, 800),
    (1440, 900),
    (1920, 1080),
]

# Empty-state and API-error-state screenshots are captured at these two sizes only
# (one desktop, one phone), per the task brief.
EXTRA_STATE_VIEWPORTS = [(1440, 900), (375, 812)]

HEALTH_TIMEOUT_S = 30


# ---------------------------------------------------------------------------
# Server lifecycle
# ---------------------------------------------------------------------------
def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_health(base_url: str, proc: subprocess.Popen, timeout_s: float) -> None:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(
                f"server process exited early (code {proc.returncode}); output:\n{out}"
            )
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=2) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, ConnectionError, OSError) as e:
            last_err = e
        time.sleep(0.3)
    out = proc.stdout.read() if proc.stdout else ""
    raise TimeoutError(
        f"server did not answer /health within {timeout_s}s (last error: {last_err}); "
        f"server output so far:\n{out}"
    )


def start_server() -> tuple[subprocess.Popen, str, str]:
    """Starts uvicorn against a throwaway temp DB, offline LLM mode. Returns
    (process, base_url, db_dir) — caller is responsible for stop_server() and
    cleaning up db_dir."""
    port = _free_port()
    db_dir = tempfile.mkdtemp(prefix="dockmind-screens-")
    db_path = str(Path(db_dir) / "screens.db")

    env = dict(os.environ)
    env["DOCKMIND_LLM_MODE"] = "offline"
    env["DOCKMIND_DB_PATH"] = db_path

    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "api.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_for_health(base_url, proc, HEALTH_TIMEOUT_S)
    except Exception:
        stop_server(proc)
        raise
    return proc, base_url, db_dir


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


# ---------------------------------------------------------------------------
# Playwright import + browser resolution
# ---------------------------------------------------------------------------
def _import_playwright():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401

        return sync_playwright
    except ImportError:
        print(
            "Playwright is not installed. Per roles/FRONTEND_DEV.md, trying:\n"
            "  pip install playwright && python -m playwright install chromium\n"
        )
        rc = subprocess.call([sys.executable, "-m", "pip", "install", "playwright"])
        if rc != 0:
            print("pip install playwright failed; cannot continue without it.")
            return None
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401

            return sync_playwright
        except ImportError:
            print("playwright still not importable after pip install; cannot continue.")
            return None


def _fallback_chromium_executable() -> str | None:
    """Pre-installed browser path mentioned in the task brief, used only if the
    normal `python -m playwright install chromium` path doesn't work."""
    candidates = sorted(glob.glob("/opt/pw-browsers/chromium*/chrome-linux64/chrome"))
    return candidates[-1] if candidates else None


def _launch_browser(pw):
    """Tries the standard `python -m playwright install chromium` path first;
    falls back to the pre-installed browser at /opt/pw-browsers/chromium if that
    doesn't work, printing which path was used (per the task brief)."""
    try:
        subprocess.run(
            [sys.executable, "-m", "playwright", "install", "chromium"],
            check=True,
            capture_output=True,
            text=True,
            timeout=300,
        )
        print("Using `python -m playwright install chromium` browser.")
        return pw.chromium.launch(args=["--no-sandbox"])
    except Exception as e:  # noqa: BLE001 — genuinely want to fall back on anything
        print(f"`playwright install chromium` path failed ({e}); trying pre-installed browser.")
        exe = _fallback_chromium_executable()
        if not exe:
            raise RuntimeError(
                "No usable Chromium found (neither `playwright install chromium` nor "
                "/opt/pw-browsers/chromium*)."
            )
        print(f"Using pre-installed browser at {exe}")
        return pw.chromium.launch(executable_path=exe, args=["--no-sandbox"])


# ---------------------------------------------------------------------------
# Per-viewport check
# ---------------------------------------------------------------------------
def _new_page_with_listeners(context):
    page = context.new_page()
    console_errors: list[str] = []
    page.on(
        "console",
        lambda msg: console_errors.append(f"console.{msg.type}: {msg.text}")
        if msg.type == "error"
        else None,
    )
    page.on("pageerror", lambda exc: console_errors.append(f"pageerror: {exc}"))
    return page, console_errors


def check_viewport(browser, base_url: str, width: int, height: int, out_path: Path) -> dict:
    context = browser.new_context(viewport={"width": width, "height": height})
    page, console_errors = _new_page_with_listeners(context)
    result = {"width": width, "height": height, "overflow": False, "console_errors": [], "error": None}
    try:
        page.goto(base_url + "/", wait_until="load", timeout=30000)
        # Alpine hydration + the initial Promise.all() of API calls in app.js's
        # init() happen just after `load`; give them a moment to settle. Can't
        # use wait_until="networkidle" here: on a real (non-mock) backend the
        # dashboard opens a long-lived `/api/stream` SSE connection on init,
        # which never goes network-idle.
        page.wait_for_timeout(1000)
        scroll_width, client_width = page.evaluate(
            "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
        )
        result["overflow"] = scroll_width > client_width + 1  # 1px rounding tolerance
        result["scroll_width"] = scroll_width
        result["client_width"] = client_width
        page.screenshot(path=str(out_path))
    except Exception as e:  # noqa: BLE001
        result["error"] = str(e)
    finally:
        result["console_errors"] = list(console_errors)
        context.close()
    return result


def capture_empty_state(browser, base_url: str, width: int, height: int, out_path: Path) -> dict:
    """Empty state: the real ui-glass Glass shell (header, left rail/icon-rail,
    map, right rail/drawer, bottom timeline), with the alert-derived panels
    (Needs attention, timeline lanes) showing the §4.14 "All clear" empty
    banner instead of data. `app.js`'s `needsAttentionP1`/`needsAttentionP2`/
    `laneChips()` are plain derivations of whatever `GET /api/alerts` returned,
    so intercepting that one real endpoint and fulfilling it with `[]`
    reproduces a genuine zero-alerts state without inventing a new endpoint or
    touching the seeded demo DB — same network-interception technique as
    `capture_error_state` below, just a 200+`[]` instead of an abort. The SSE
    stream is aborted too so a replayed alert can't repopulate the list a
    moment after load."""
    context = browser.new_context(viewport={"width": width, "height": height})
    context.route(
        "**/api/alerts*",
        lambda route: route.fulfill(status=200, content_type="application/json", body="[]"),
    )
    context.route("**/api/stream", lambda route: route.abort())
    page, console_errors = _new_page_with_listeners(context)
    result = {"width": width, "height": height, "console_errors": [], "error": None}
    try:
        page.goto(base_url + "/", wait_until="load", timeout=30000)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(out_path))
    except Exception as e:  # noqa: BLE001
        result["error"] = str(e)
    finally:
        result["console_errors"] = list(console_errors)
        context.close()
    return result


def capture_error_state(browser, base_url: str, width: int, height: int, out_path: Path) -> dict:
    """API-error state: abort `/health` and `/api/*` at the network layer (but not
    the static `mock/*.json` files) so `ui/api.js`'s own documented runtime
    fallback kicks in for the whole page session, same as if the backend were
    unreachable. Deliberately doesn't kill the uvicorn process, since that also
    serves the static page itself."""
    context = browser.new_context(viewport={"width": width, "height": height})
    context.route("**/health", lambda route: route.abort())
    context.route("**/api/**", lambda route: route.abort())
    page, console_errors = _new_page_with_listeners(context)
    result = {"width": width, "height": height, "console_errors": [], "error": None}
    try:
        page.goto(base_url + "/", wait_until="load", timeout=30000)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(out_path))
    except Exception as e:  # noqa: BLE001
        result["error"] = str(e)
    finally:
        result["console_errors"] = list(console_errors)
        context.close()
    return result


def capture_needs_attention_p2(browser, base_url: str, width: int, height: int, out_path: Path) -> dict:
    """Round-3 review item 4 (carried over from round 2): every P1/P2 row in
    the standard 13 screenshots happens to be a P1 (this demo seeds 5 open
    P1s before either of its 2 `needs_review` P2s in the same rail list), so
    P2's dashed-chip + Confirm/Dismiss row styling has gone two rounds
    unconfirmed by a screenshot. Rather than touching the standard 13 (which
    would trade away the P1-first-glance confirmation those already
    provide), scroll just the Needs-attention list down to its P2 rows for
    one extra, clearly-named capture — same low-risk pattern as
    capture_frames_screen above."""
    context = browser.new_context(viewport={"width": width, "height": height})
    page, console_errors = _new_page_with_listeners(context)
    result = {"width": width, "height": height, "console_errors": [], "error": None}
    try:
        page.goto(base_url + "/", wait_until="load", timeout=30000)
        page.wait_for_timeout(1000)
        # §3.1-§3.3 duplicate this same markup (persistent rail / slide-over
        # drawer / phone sheet) so more than one `section[aria-label="Needs
        # attention"] .overflow-y-auto` exists in the DOM at once — only one
        # is actually laid out (non-zero clientHeight) at a given viewport,
        # so pick that one rather than assuming DOM order.
        page.evaluate(
            """
            () => {
              const candidates = document.querySelectorAll('section[aria-label="Needs attention"] .overflow-y-auto');
              for (const el of candidates) {
                if (el.clientHeight > 0) { el.scrollTop = el.scrollHeight; break; }
              }
            }
            """
        )
        page.wait_for_timeout(300)
        page.screenshot(path=str(out_path))
    except Exception as e:  # noqa: BLE001
        result["error"] = str(e)
    finally:
        result["console_errors"] = list(console_errors)
        context.close()
    return result


def capture_frames_screen(browser, base_url: str, width: int, height: int, out_path: Path) -> dict:
    """Round-3 review item 3 (G-9): none of the standard 13 screenshots land on
    the Frames screen, so its filter row's native `<select>`s (object class,
    zone) — where G-9's dark `color-scheme`/`option` styling actually lives —
    had never been directly captured for a reviewer to confirm by eye. A
    plain click on the header's real "Frames" nav tab (same as an operator
    would do), not a new endpoint or any app.js change."""
    context = browser.new_context(viewport={"width": width, "height": height})
    page, console_errors = _new_page_with_listeners(context)
    result = {"width": width, "height": height, "console_errors": [], "error": None}
    try:
        page.goto(base_url + "/", wait_until="load", timeout=30000)
        page.wait_for_timeout(1000)
        page.get_by_role("tab", name="Frames").click()
        page.wait_for_timeout(500)
        page.screenshot(path=str(out_path))
    except Exception as e:  # noqa: BLE001
        result["error"] = str(e)
    finally:
        result["console_errors"] = list(console_errors)
        context.close()
    return result


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    SCREENS_DIR.mkdir(parents=True, exist_ok=True)

    sync_playwright = _import_playwright()
    if sync_playwright is None:
        print("BLOCKED: Playwright unavailable; see message above. No screenshots taken.")
        return 1

    print("Starting dockmind server (offline mode, throwaway temp DB)...")
    proc, base_url, db_dir = start_server()
    print(f"Server up at {base_url}")

    viewport_results = []
    empty_results = []
    error_results = []
    frames_results = []
    try:
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            try:
                for width, height in VIEWPORTS:
                    out_path = SCREENS_DIR / f"{width}x{height}.png"
                    print(f"Capturing {width}x{height} -> {out_path}")
                    viewport_results.append(check_viewport(browser, base_url, width, height, out_path))

                for width, height in EXTRA_STATE_VIEWPORTS:
                    out_path = SCREENS_DIR / f"empty-{width}x{height}.png"
                    print(f"Capturing empty state {width}x{height} -> {out_path}")
                    empty_results.append(capture_empty_state(browser, base_url, width, height, out_path))

                    out_path = SCREENS_DIR / f"error-{width}x{height}.png"
                    print(f"Capturing API-error state {width}x{height} -> {out_path}")
                    error_results.append(capture_error_state(browser, base_url, width, height, out_path))

                # Round-3 review item 3 (G-9): one capture of the Frames
                # screen so its native <select> dark styling is in the
                # standard screenshot set for a reviewer to confirm by eye.
                frames_out = SCREENS_DIR / "frames-1440x900.png"
                print(f"Capturing Frames screen 1440x900 -> {frames_out}")
                frames_results.append(capture_frames_screen(browser, base_url, 1440, 900, frames_out))

                p2_out = SCREENS_DIR / "needs-attention-p2-1440x900.png"
                print(f"Capturing Needs-attention P2 rows 1440x900 -> {p2_out}")
                frames_results.append(capture_needs_attention_p2(browser, base_url, 1440, 900, p2_out))
            finally:
                browser.close()
    finally:
        stop_server(proc)

    # ------------------------------------------------------------------ #
    # Summary
    # ------------------------------------------------------------------ #
    print("\n" + "=" * 72)
    print("SCREENSHOT + OVERFLOW/CONSOLE-ERROR SUMMARY")
    print("=" * 72)

    overflow_widths = []
    any_console_errors = {}
    any_hard_errors = []

    def _report(label, results):
        for r in results:
            tag = f"{label} {r['width']}x{r['height']}"
            if r.get("error"):
                print(f"[FAIL] {tag}: script error — {r['error']}")
                any_hard_errors.append(tag)
                continue
            overflow_flag = r.get("overflow", False)
            errs = r.get("console_errors", [])
            status = "FAIL" if (overflow_flag or errs) else "PASS"
            extra = ""
            if "scroll_width" in r:
                extra = f" (scrollWidth={r['scroll_width']} clientWidth={r['client_width']})"
            print(f"[{status}] {tag}{extra}")
            if overflow_flag:
                overflow_widths.append(tag)
            if errs:
                any_console_errors[tag] = errs

    _report("viewport", viewport_results)
    _report("empty", empty_results)
    _report("error-state", error_results)
    _report("frames", frames_results)

    print("-" * 72)
    print("Horizontal overflow: " + (", ".join(overflow_widths) if overflow_widths else "none"))
    if any_console_errors:
        print("Console errors:")
        for tag, errs in any_console_errors.items():
            for e in errs:
                print(f"  - {tag}: {e}")
    else:
        print("Console errors: none")
    if any_hard_errors:
        print("Script errors (page failed to load/screenshot): " + ", ".join(any_hard_errors))
    print("=" * 72)

    ok = not overflow_widths and not any_console_errors and not any_hard_errors
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
