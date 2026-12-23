"""Optional local UI checks. Requires Playwright and its Chromium browser.

Run with a fresh local Twiggy server and the deterministic planner. No checkout.
"""

import argparse
import os
from datetime import datetime
from playwright.sync_api import expect, sync_playwright


def preferences(browser, base, hour, meal):
    # Choose a different browser time zone to exercise the India-time conversion.
    page = browser.new_page(timezone_id="America/New_York")
    page.clock.set_fixed_time(
        datetime.fromisoformat(f"2026-12-23T{hour:02d}:00:00+05:30")
    )
    pending = []
    page.route("**/api/tools/view_cart", lambda route: pending.append(route), times=1)
    with page.expect_request("**/api/tools/view_cart"):
        page.goto(base)
    page.wait_for_selector("#picks .card")
    assert pending and not page.locator("#cart .count").count()
    # Hold the first cart response until the click has already happened.
    with page.expect_request("**/api/chat") as request:
        page.click('[data-act="surprise"]')
        pending[0].continue_()
    assert meal in request.value.post_data_json["message"]
    page.wait_for_selector(".send:enabled")
    assert page.locator("#messages .card").count() > 0
    print("PASS", meal, "with a delayed initial cart")
    page.close()


def speech(browser, base):
    page = browser.new_page()
    # Exercise client wiring without recording audio or relying on a speech service.
    page.add_init_script("""
        window.spoken = [];
        window.SpeechRecognition = class {
          start() {
            setTimeout(() => {
              this.onresult({results: [[{transcript: "Order D0005"}]]});
              this.onend();
            }, 20);
          }
        };
        Object.defineProperty(window, "speechSynthesis", {
          value: {cancel() {}, speak(s) {window.spoken.push([s.text, s.lang]);}}
        });
        window.SpeechSynthesisUtterance = class {
          constructor(text) {this.text = text;}
        };
    """)
    page.goto(base)
    page.wait_for_selector("#cart .count")
    page.click('[data-act="audio"]')
    page.click('[data-act="mic"]')
    expect(page.locator("#prompt")).to_have_value("Order D0005")
    assert not page.locator("#messages .answer").count()
    page.click(".send")
    page.wait_for_selector(".send:enabled")
    spoken = page.evaluate("window.spoken")
    assert len(spoken) == 1 and "₹286" in spoken[0][0] and spoken[0][1] == "en-IN"
    expect(page.locator('#messages [data-ask="Yes"]')).to_be_enabled()
    page.click('#messages [data-ask="No"]')
    page.wait_for_selector(".send:enabled")
    assert page.evaluate("async () => (await api('orders')).length") == 0
    print("PASS simulated speech input, transcript review, voice reply and decline")
    page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    base = f"http://127.0.0.1:{parser.parse_args().port}/"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        try:
            speech(browser, base)
            for hour, meal in [
                (9, "breakfast"),
                (13, "lunch"),
                (17, "snack"),
                (21, "dinner"),
            ]:
                preferences(browser, base, hour, meal)
        finally:
            browser.close()
