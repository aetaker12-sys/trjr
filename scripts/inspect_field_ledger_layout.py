"""Print representative layout bounds for local Field Ledger QA."""

import json

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service


options = Options()
options.binary_location = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
options.add_argument("--headless=new")
options.add_argument("--window-size=1440,1000")
driver = webdriver.Chrome(
    service=Service(r"C:\Users\aemrp\.cache\selenium\chromedriver\win64\158.0.8127.91\chromedriver.exe"),
    options=options,
)
try:
    driver.set_window_size(1440, 1000)
    driver.get("http://127.0.0.1:5050/app")
    data = driver.execute_script(
        """
        const bounds = selector => {
          const node = document.querySelector(selector);
          if (!node) return null;
          const r = node.getBoundingClientRect();
          return {left:r.left,right:r.right,width:r.width,scrollWidth:node.scrollWidth,clientWidth:node.clientWidth};
        };
        return {
          viewport: innerWidth,
          document: [document.documentElement.clientWidth, document.documentElement.scrollWidth],
          main: bounds('main'), sidebar: bounds('.sidebar'), quick: bounds('.quick-workspace-grid'),
          kpis: bounds('.journal-kpis'), journal: bounds('#journal'),
          mainStyle: getComputedStyle(document.querySelector('main')).cssText,
          gridColumns: getComputedStyle(document.querySelector('.journal-kpis')).gridTemplateColumns
        };
        """
    )
    print(json.dumps(data, indent=2), flush=True)
finally:
    driver.quit()
