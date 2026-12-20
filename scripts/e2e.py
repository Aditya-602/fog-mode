#!/usr/bin/env python3
"""Drive the real page in a headless browser, against a local or deployed app.

    .venv/bin/python scripts/e2e.py URL [speed] [screenshot_dir]

Creates a fog_buildup trip through the form and waits for the page's own
polling to show SAFE -> AT RISK -> MISSED. Exits non-zero on any failure.
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

url = sys.argv[1]
speed = sys.argv[2] if len(sys.argv) > 2 else "10"
shots = Path(sys.argv[3]) if len(sys.argv) > 3 else None
problems, seen, polls = [], [], 0

with sync_playwright() as p:
    page = p.chromium.launch(args=["--use-angle=metal", "--ignore-gpu-blocklist"] if sys.platform == "darwin" else []).new_page(viewport={"width": 390, "height": 844})

    def shot(name):
        if shots:
            shots.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=shots / f"{name}.png", full_page=True)

    def count(response):
        global polls
        polls += "/trips/" in response.url

    page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
    page.on("response", count)

    page.goto(url)
    page.wait_for_selector("#form:visible")
    page.wait_for_function("window.fogScene", timeout=60000)  # the 3D scene must start
    shot("1-form-mobile")
    page.select_option("[name=speed]", speed)
    page.click("#submit")
    page.wait_for_selector("#trip:visible")

    deadline = time.time() + 480
    while time.time() < deadline and seen[-1:] != ["Missed"]:
        state = page.get_attribute("#state", "aria-label")
        if seen[-1:] != [state]:
            seen.append(state)
            print(f"{time.strftime('%H:%M:%S')}  {state}: {page.inner_text('#reason')}", flush=True)
            page.wait_for_timeout(2500)  # let the scene settle for the picture
            shot(f"2-{state.lower().replace(' ', '-')}-mobile")
        page.wait_for_timeout(500)

    alternatives = page.locator("#alternatives time").count()
    page.hover("#chart svg")
    if not page.is_visible("#tip"):
        problems.append("chart tooltip did not appear")
    for width in (320, 390, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
            wide = page.evaluate("""[...document.querySelectorAll('main *')]
                .filter(e => e.getBoundingClientRect().right > innerWidth && !e.closest('.fog'))
                .map(e => e.id || e.tagName)""")
            problems.append(f"page scrolls sideways at {width}px: {wide}")
    page.reload()
    page.wait_for_selector("#trip:visible")  # the trip must survive a reload
    shot("3-missed-desktop")
    page.click("#again")
    page.wait_for_selector("#form:visible")

if seen != ["Safe", "At risk", "Missed"]:
    problems.append(f"unexpected states: {seen}")
if alternatives != 2:
    problems.append(f"expected 2 alternatives, saw {alternatives}")
if polls < 3:
    problems.append(f"page only polled {polls} times")
print(f"states={seen} polls={polls} alternatives={alternatives} problems={problems}")
sys.exit(bool(problems))
