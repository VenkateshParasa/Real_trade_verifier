import re
from playwright.sync_api import Playwright, sync_playwright, expect


def run(playwright: Playwright) -> None:
    browser = playwright.chromium.launch(headless=False)
    context = browser.new_context()
    page = context.new_page()
    page.goto("https://www.tradingview.com/chart/?symbol=NSE%3ARELIANCE")
    page.get_by_role("button", name="Indicators, metrics, and").click()
    page.get_by_role("searchbox", name="Search").click()
    page.get_by_role("searchbox", name="Search").fill("rsi")
    page.get_by_text("t", exact=True).nth(1).click()
    page.get_by_role("button", name="Close", exact=True).click()
    page.locator("div").filter(has_text=re.compile(r"^Relative Strength Index$")).nth(1).click()
    page.get_by_role("button", name="Close", exact=True).click()
    page.locator("div").filter(has_text=re.compile(r"^Relative Strength Index$")).nth(1).click()
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_role("button", name="Close menu").click()
    page.get_by_role("button", name="Indicators, metrics, and").click()
    page.locator("div").filter(has_text=re.compile(r"^RSI Divergence Indicator$")).first.click()
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_role("button", name="Close menu").click()
    page.get_by_role("button", name="Indicators, metrics, and").click()
    page.get_by_role("searchbox", name="Search").fill("")
    page.get_by_role("tab", name="Strategies").click()
    page.get_by_text("BarUpDn Strategy").click()
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_role("button", name="Close menu").click()
    page.get_by_role("button").first.click()
    with page.expect_popup() as page1_info:
        page.get_by_role("row", name="Home").click()
    page1 = page1_info.value

    # ---------------------
    context.close()
    browser.close()


with sync_playwright() as playwright:
    run(playwright)
