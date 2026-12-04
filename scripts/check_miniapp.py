"""Walk through the Mini App demo (docs/) in a phone-sized browser.

Covers booking, moving and cancelling as a client, and the owner's day view, in
light and dark, with a fixed clock. Fails on any JavaScript error.

    pip install playwright && python -m playwright install chromium
    python scripts/check_miniapp.py docs miniapp-shots
"""

import os
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

DOCS = Path(sys.argv[1]).resolve()
SHOTS = Path(sys.argv[2]).resolve()
SHOTS.mkdir(exist_ok=True, parents=True)
FIXED = sys.argv[3] if len(sys.argv) > 3 else "2026-12-01T13:20:00"  # a Tuesday, 13:20


def serve(route):
    path = route.request.url.split("example.test/", 1)[1].split("?")[0].split("#")[0] or "index.html"
    f = DOCS / path
    ctype = {
        "html": "text/html",
        "css": "text/css",
        "js": "application/javascript",
        "svg": "image/svg+xml",
        "woff2": "font/woff2",
    }[f.suffix[1:]]
    route.fulfill(status=200, body=f.read_bytes(), headers={"content-type": ctype})


errors = []


def page_for(b, scheme, url="https://example.test/"):
    ctx = b.new_context(
        viewport={"width": 390, "height": 844}, device_scale_factor=3, color_scheme=scheme, has_touch=True
    )
    ctx.route(
        "https://telegram.org/**",
        lambda r: r.fulfill(status=200, body="", headers={"content-type": "application/javascript"}),
    )
    ctx.route("https://example.test/**", serve)
    p = ctx.new_page()
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on("console", lambda m: m.type == "error" and errors.append(m.text))
    p.clock.install(time=FIXED)
    p.goto(url)
    return p


def shot(p, name):
    p.wait_for_timeout(450)
    p.screenshot(path=str(SHOTS / f"{name}.png"))


with sync_playwright() as pw:
    chrome = os.environ.get("CHROME_PATH")
    b = pw.chromium.launch(executable_path=chrome) if chrome else pw.chromium.launch()
    for scheme in ["light", "dark"]:
        p = page_for(b, scheme)
        tag = scheme
        expect(p.locator("h1")).to_have_text("Reyhan Salon")
        expect(p.locator(".demo")).to_contain_text("Demo")
        btn = p.locator(".bar .btn")
        expect(btn).to_be_disabled()
        shot(p, f"{tag}-01-services")
        p.get_by_role("button", name="Nails", exact=True).click()
        assert p.locator(".svc").count() == 2, p.locator(".svc").count()
        p.get_by_role("button", name="All", exact=True).click()
        p.locator(".svc", has_text="Women's haircut").click()
        expect(btn).to_have_text("Choose a time · $28")
        shot(p, f"{tag}-02-service-picked")
        btn.click()
        # today 13:20 -> earliest bookable is after 13:35
        times = p.locator(".slot").all_inner_texts()
        assert times and all(t >= "14:00" for t in times), times
        p.locator(".day").nth(1).click()  # Wed 2 Dec
        free = p.locator(".slot:not([disabled])")
        assert free.count() > 3 and p.locator(".slot[disabled]").count() >= 1
        free.nth(4).click()
        picked = p.locator(".slot[aria-pressed=true]").inner_text()
        expect(btn).to_have_text(f"Book for {picked}")
        shot(p, f"{tag}-03-day-time")
        # Sunday is closed
        sunday = p.locator(".day[disabled]")
        assert sunday.count() >= 1
        btn.click()
        expect(p.locator("h1")).to_have_text("Check and confirm")
        name = p.locator("#f-name")
        name.fill("")
        expect(btn).to_be_disabled()
        name.fill("Anna")
        p.locator("#f-note").fill("First visit")
        shot(p, f"{tag}-04-confirm")
        btn.click()
        expect(p.locator("h1")).to_have_text("You're booked")
        shot(p, f"{tag}-05-booked")
        p.get_by_role("button", name="My appointments", exact=True).click()
        cards = p.locator(".appt")
        assert cards.count() == 2, cards.count()  # the sample one plus ours
        shot(p, f"{tag}-06-my-appointments")
        # move ours
        ours = p.locator(".appt", has_text="Women's haircut")
        ours.get_by_role("button", name="Move").click()
        expect(p.locator(".picked")).to_contain_text("moving your booking")
        p.locator(".day").nth(2).click()
        p.locator(".slot:not([disabled])").first.click()
        moved_to = p.locator(".slot[aria-pressed=true]").inner_text()
        btn.click()
        expect(p.locator("#toast")).to_contain_text("Moved to Thu 3 Dec, " + moved_to)
        expect(p.locator(".appt", has_text="Women's haircut")).to_contain_text("Thu 3 Dec, " + moved_to)
        # cancel it
        p.locator(".appt", has_text="Women's haircut").get_by_role("button", name="Cancel").click()
        shot(p, f"{tag}-07-cancel-sheet")
        p.get_by_role("button", name="Yes, cancel it").click()
        assert p.locator(".appt").count() == 1
        # owner view
        p.get_by_role("button", name="Owner", exact=True).click()
        expect(p.locator("h1")).to_have_text("Today")
        assert p.locator(".now").count() == 1
        assert p.locator(".tl").count() >= 3
        shot(p, f"{tag}-08-owner-day")
        p.locator(".tl.warn").first.click() if p.locator(".tl.warn").count() else p.locator(
            ".tl"
        ).first.click()
        shot(p, f"{tag}-09-owner-sheet")
        if p.get_by_role("button", name="Mark as confirmed").count():
            p.get_by_role("button", name="Mark as confirmed").click()
            expect(p.locator("#toast")).to_contain_text("Booking confirmed")
        else:
            p.get_by_role("button", name="Close", exact=True).click()
        # next day, then add a booking as owner
        p.get_by_role("button", name="Next day").click()
        expect(p.locator("h1")).to_have_text("Tomorrow")
        p.get_by_role("button", name="＋ Add booking").click()
        p.locator(".svc", has_text="Gel manicure").click()
        btn.click()
        p.locator(".slot:not([disabled])").first.click()
        btn.click()
        expect(p.locator("h1")).to_have_text("New booking")
        expect(btn).to_be_disabled()
        p.locator("#f-name").fill("Walk-in client")
        btn.click()
        expect(p.locator("#toast")).to_contain_text("Booking saved for Walk-in client")
        expect(p.locator(".tl", has_text="Walk-in client")).to_have_count(1)
        # reload keeps state
        p.reload()
        p.get_by_role("button", name="Owner", exact=True).click()
        p.get_by_role("button", name="Next day").click()
        expect(p.locator(".tl", has_text="Walk-in client")).to_have_count(1)
        # reset
        p.get_by_role("button", name="Reset the demo").click()
        p.get_by_role("button", name="Next day").click()
        expect(p.locator(".tl", has_text="Walk-in client")).to_have_count(0)
        # nothing wider than the phone on the owner screen
        w = p.evaluate("document.documentElement.scrollWidth")
        assert w <= 390, w
        p.context.close()

    # owner deep link and a Sunday
    p = page_for(b, "light", "https://example.test/?view=owner")
    expect(p.locator(".seg.role [aria-pressed=true]")).to_have_text("Owner")
    p.context.close()
    p = page_for(b, "light")
    p.clock.set_fixed_time("2026-12-06T12:00:00")  # Sunday
    p.reload()
    expect(p.locator(".hero p")).to_contain_text("closed today")
    p.locator(".svc").first.click()
    p.locator(".bar .btn").click()
    expect(p.locator(".day[aria-pressed=true] small")).to_have_text("Mon")
    p.context.close()
    # evening after closing: the time screen opens on the next day with free times,
    # and today, if tapped, says there is nothing left
    p = page_for(b, "light", "https://example.test/")
    p.clock.set_fixed_time("2026-12-01T19:50:00")
    p.reload()
    p.locator(".svc").first.click()
    p.locator(".bar .btn").click()
    expect(p.locator(".day[aria-pressed=true] b")).to_have_text("2")
    assert p.locator(".slot:not([disabled])").count() > 0
    p.locator(".day").first.click()
    expect(p.locator(".empty")).to_contain_text("No free times left today")
    p.context.close()
    # small phone
    ctx = b.new_context(viewport={"width": 320, "height": 640}, device_scale_factor=2)
    ctx.route(
        "https://telegram.org/**",
        lambda r: r.fulfill(status=200, body="", headers={"content-type": "application/javascript"}),
    )
    ctx.route("https://example.test/**", serve)
    p = ctx.new_page()
    p.clock.install(time=FIXED)
    p.goto("https://example.test/")
    for target in ["home", "owner"]:
        if target == "owner":
            p.get_by_role("button", name="Owner", exact=True).click()
        w = p.evaluate("document.documentElement.scrollWidth")
        assert w <= 320, (target, w)
    p.screenshot(path=str(SHOTS / "small-320-owner.png"))
    ctx.close()
    b.close()

if errors:
    print("JS ERRORS:", errors)
    sys.exit(1)
print("all flows passed, no JS errors")
