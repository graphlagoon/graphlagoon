// Regenerates ../screens. Run from frontend/: node ../docs/dev/plans/agent-collaboration/mockups/shots.mjs
import { createRequire } from 'node:module';
import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const { chromium } = createRequire(process.cwd() + '/')('playwright');
const here = fileURLToPath(new URL('.', import.meta.url));
const browser = await chromium.launch();
for (const f of readdirSync(here).filter((n) => n.endsWith('.html')).sort()) {
  const name = f.replace('.html', '');
  for (const [w, h, suffix] of [[1440, 900, ''], ...(/^C(1|3|10)-/.test(name) ? [[1024, 700, '-1024']] : [])]) {
    const page = await browser.newPage({ viewport: { width: w, height: h } });
    page.on('pageerror', (e) => console.log(name, 'ERROR', e.message));
    await page.goto('file://' + here + f);
    // Clipped content is a defect of the mockup: report it.
    const cut = await page.evaluate(() => [...document.querySelectorAll('.side,.mid,.flow,main,.strip,.n,.p,.row')]
      .filter((e) => e.scrollHeight > e.clientHeight + 2 || e.scrollWidth > e.clientWidth + 2)
      .map((e) => `${e.className || e.tagName}:${e.scrollWidth - e.clientWidth}x${e.scrollHeight - e.clientHeight}`));
    console.log(name + suffix, cut.length ? 'CUT ' + cut.join(' ') : 'ok');
    await page.screenshot({ path: `${here}../screens/${name}${suffix}.png` });
    await page.close();
  }
}
await browser.close();
