// Test runs only (SHOT=1 in run.env): a phone-sized screenshot of the booking page
// while the CAPTCHA screen is up, saved into the encrypted report.
import { chromium } from 'playwright-core';
const url = process.env.PAGE.replace(/\/+$/, '') + '/';
const out = process.argv[2] || '/tmp/report/phone-screen.png';
const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome', args: ['--no-sandbox'] });
const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true });
try {
  await page.goto(url, { timeout: 30e3 });
  await page.waitForSelector('body.capmode #wrap.ready', { timeout: 30e3 });
  await page.waitForTimeout(1500);
  await page.screenshot({ path: out });
  console.log('Phone screenshot saved');
} catch (e) { console.log('Phone screenshot failed:', e.message.split('\n')[0]); }
await browser.close();
