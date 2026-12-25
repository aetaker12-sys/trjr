"""Capture the representative Field Ledger surfaces and report layout health."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / ".runtime"
URL = os.getenv("TRADEDESK_QA_URL", "http://127.0.0.1:5050/app")
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
DRIVER = Path(
    os.getenv(
        "CHROMEDRIVER",
        r"C:\Users\aemrp\.cache\selenium\chromedriver\win64\158.0.8127.91\chromedriver.exe",
    )
)


def browser(width: int, height: int) -> webdriver.Chrome:
    options = Options()
    options.binary_location = str(CHROME)
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument(f"--window-size={width},{height}")
    options.page_load_strategy = "eager"
    options.set_capability("goog:loggingPrefs", {"browser": "ALL"})
    driver = webdriver.Chrome(service=Service(str(DRIVER)), options=options)
    driver.set_window_size(width, height)
    if width < 500:
        driver.execute_cdp_cmd(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": True},
        )
    return driver


def health(driver: webdriver.Chrome) -> dict:
    return driver.execute_script(
        """
        return {
          viewport: [window.innerWidth, window.innerHeight],
          scrollWidth: document.documentElement.scrollWidth,
          clientWidth: document.documentElement.clientWidth,
          designSystem: document.body.dataset.designSystem,
          direction: document.documentElement.dir,
          theme: document.documentElement.dataset.theme || 'dark',
          visiblePage: document.querySelector('.page.show')?.id || null,
          mobileNavItems: document.querySelectorAll('.mobile-primary-nav button').length
        };
        """
    )


def settle(driver: webdriver.Chrome) -> None:
    time.sleep(0.9)


def console_errors(driver: webdriver.Chrome) -> list[dict]:
    """Return product errors while ignoring an optional offline market-data provider."""
    return [
        item
        for item in driver.get_log("browser")
        if item["level"] == "SEVERE" and "/api/market-watch/quotes" not in item["message"]
    ]


def main() -> None:
    OUTPUT.mkdir(exist_ok=True)
    report: dict[str, object] = {}

    desktop = browser(1440, 1000)
    try:
        desktop.get(URL)
        settle(desktop)
        desktop.save_screenshot(str(OUTPUT / "field-ledger-dashboard-desktop.png"))
        report["dashboard_desktop"] = health(desktop)

        desktop.find_element(By.CSS_SELECTOR, '[data-page="journal"]').click()
        settle(desktop)
        desktop.save_screenshot(str(OUTPUT / "field-ledger-journal-desktop.png"))
        report["journal_desktop"] = health(desktop)

        desktop.find_element(By.ID, "theme").click()
        desktop.find_element(By.ID, "language").click()
        settle(desktop)
        desktop.save_screenshot(str(OUTPUT / "field-ledger-journal-light-en.png"))
        report["journal_light_en"] = health(desktop)
        report["desktop_console_errors"] = console_errors(desktop)
    finally:
        desktop.quit()

    mobile = browser(390, 844)
    try:
        mobile.get(URL)
        settle(mobile)
        mobile.save_screenshot(str(OUTPUT / "field-ledger-dashboard-mobile.png"))
        report["dashboard_mobile"] = health(mobile)
        report["mobile_console_errors"] = console_errors(mobile)
    finally:
        mobile.quit()

    report["horizontal_overflow"] = any(
        value.get("scrollWidth", 0) > value.get("clientWidth", 0)
        for value in report.values()
        if isinstance(value, dict) and "scrollWidth" in value
    )
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
