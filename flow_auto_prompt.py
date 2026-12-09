#!/usr/bin/env python3
"""
Connects to Codespace Chrome on http://localhost:9222, finds the logged-in flow.google.com tab,
types a 3D Cutaway Engineering Style Prompt, and clicks Generate.
"""
import sys, time
from playwright.sync_api import sync_playwright

PROMPT = (
    "9:16 vertical 3D isometric cutaway engineering animation showing how a Jet Engine works, "
    "dark studio background, glowing neon cyan cold intake air and fiery orange exhaust airflow arrows, "
    "ultra-clean educational CAD-style 3D render, smooth camera orbit"
)

def main():
    prompt_text = " ".join(sys.argv[1:]).strip() or PROMPT
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://localhost:9222")
        page = None
        for ctx in browser.contexts:
            for pg in ctx.pages:
                if "flow.google.com" in pg.url:
                    page = pg
                    break
        if not page:
            print("ERROR: Open https://flow.google.com in Chrome first!")
            sys.exit(1)

        page.bring_to_front()
        box = page.locator("textarea, [contenteditable='true']").first
        box.click()
        box.fill(prompt_text)
        time.sleep(1)
        gen_btn = page.locator("button:has-text('Generate'), button:has-text('Create'), button[aria-label*='Send'], button[type='submit']").first
        gen_btn.click()
        print("SUCCESS: Prompt entered & Generate clicked on Flow!", flush=True)

if __name__ == "__main__":
    main()
