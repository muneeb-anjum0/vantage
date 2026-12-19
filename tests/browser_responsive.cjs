const assert = require('node:assert/strict');
const { chromium } = require('playwright');

const article = { id: 1, domain: 'news', title: 'Council opens a flood inquiry', source: 'Dawn',
  sentiment_label: 'neutral', url: 'https://example.org/report' };
const citation = { article_id: 1, source: 'Dawn', url: article.url };
const lead = { prose: 'The council opened an inquiry.', citations: [citation] };
const sections = ['Who Was Involved', 'Sequence Of Events', 'Where It Stands'].map(heading =>
  ({ heading, body: 'The source reported flooding.', citations: [citation] }));

(async () => {
  const browser = await chromium.launch({
    ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
    args: ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
  });
  try {
    for (const width of (process.env.VIEWPORTS || '1440,1280,1024,768,390,320').split(',').map(Number)) {
      const page = await browser.newPage({ viewport: { width, height: width <= 390 ? 844 : 960 } });
      await page.addInitScript(() => {
        localStorage.setItem('vantage_query_mode', 'summary');
      });
      await page.route('**/api/search?*', route => route.fulfill({json: {
        domain: 'news', out_of_scope: false, articles: [article],
        briefing: { overview: [lead], in_depth: [], sentiments: { neutral: 1 } },
        mode_used: 'summary', stream_url: '/summary?ticket=mock',
      }}));
      await page.route('**/summary?ticket=mock', route => route.fulfill({
        contentType: 'text/event-stream',
        body: [{ event: 'lead', ...lead }, { event: 'done', lead, sections, sources: [article] }]
          .map(event => 'data: ' + JSON.stringify(event) + '\n\n').join(''),
      }));
      await page.route('**/api/threads', route => route.request().method() === 'POST'
        ? route.fulfill({json: {id: 'browser-only'}}) : route.continue());
      await page.goto(process.env.LIVE_API_URL || 'http://192.168.100.10:8000');
      await page.getByRole('heading', {name: 'Vantage', exact: true}).waitFor();
      const assertBounds = () => page.evaluate(() => {
        const elements = document.querySelectorAll('.topbar button, .topbar summary, .composer button, .composer summary, .electric-border__canvas');
        const overflow = [...elements].flatMap(node => {
          const { left, right } = node.getBoundingClientRect();
          return left < -1 || right > innerWidth + 1 ? [{ label: node.className, left, right }] : [];
        });
        return { width: innerWidth, scroll: document.documentElement.scrollWidth, overflow };
      });
      const landing = await assertBounds();
      assert(landing.width === landing.scroll && !landing.overflow.length, JSON.stringify(landing));
      await page.getByRole('textbox', {name: 'Your question'}).fill('Who opened the inquiry?');
      await page.getByRole('button', {name: 'Send question'}).click();
      await page.getByRole('heading', {name: '02 // Sequence Of Events'}).waitFor();
      const fonts = await page.evaluate(async () => {
        const families = ['Silkscreen', 'Pixelify Sans Variable', 'JetBrains Mono Variable'];
        return Promise.all(families.map(async family => (await document.fonts.load('14px "' + family + '"')).length > 0));
      });
      assert(fonts.every(Boolean), 'Dossier fonts unavailable at ' + width);
      const dossier = await assertBounds();
      assert(dossier.width === dossier.scroll && !dossier.overflow.length, JSON.stringify(dossier));
      assert.equal(await page.locator('.user').count(), 0);
      assert.equal(await page.locator('.dossier-grid > section').count(), 3);
      const columns = await page.locator('.dossier-grid').evaluate(node => getComputedStyle(node).gridTemplateColumns);
      assert.equal(columns.split(' ').length, width > 768 ? 2 : 1);
      await page.waitForTimeout(520);
      await page.evaluate(() => window.scrollTo({top: document.body.scrollHeight, behavior: 'instant'}));
      const composer = await page.locator('.composer').boundingBox();
      const ledger = await page.locator('.answer-sources').boundingBox();
      assert(ledger.y + ledger.height + 48 <= composer.y, 'Source ledger overlaps command bar at ' + width + ': ' + JSON.stringify({ledger, composer}));
      assert(await page.locator('.electric-border__canvas').evaluate(canvas => !!canvas.getContext('webgl2')),
        'No WebGL2 canvas at ' + width);
      await page.getByRole('button', {name: 'Research', exact: true}).click();
      await page.locator('html[data-domain="research"]').waitFor();
      await page.getByText('VANTAGE://RESEARCH >', {exact: true}).waitFor();
      assert.equal(await page.locator('.dossier').count(), 0);
      const research = await assertBounds();
      assert(research.width === research.scroll && !research.overflow.length, JSON.stringify(research));
      await page.getByRole('button', {name: 'History', exact: true}).click();
      await page.getByRole('heading', {name: 'Research History'}).waitFor();
      assert.equal(await page.locator('#thread-vault').evaluate(node => getComputedStyle(node).backgroundColor),
        'rgb(255, 255, 255)');
      console.log('Dossier, fonts, controls and electric border passed at ' + width);
      await page.close();
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
