const { chromium } = require('playwright');

async function checkBrowser() {
  const browser = await chromium.launch();
  await browser.close();
}

checkBrowser().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
