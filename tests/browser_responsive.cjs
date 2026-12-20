const assert = require('node:assert/strict');
const { chromium } = require('playwright');

const article = { id: 1, title: 'Council opens a flood inquiry', source: 'Dawn',
  sentiment_label: 'neutral', url: 'https://example.org/report' };
const citation = { article_id: 1, source: 'Dawn', url: article.url };
const lead = { prose: 'The council opened an inquiry.', citations: [citation] };
const sections = ['Who Was Involved', 'Sequence Of Events', 'Where It Stands'].map(heading =>
  ({ heading, bullets: ['The river authority reported flooding.', 'The council published its response.'],
     bullet_citations: [[citation], [citation]] }));

async function verify(browser, width, domain) {
  const page = await browser.newPage({ viewport: { width, height: width <= 390 ? 844 : 960 } });
  try {
    await page.addInitScript(domain => {
      localStorage.setItem('vantage_query_mode', 'summary');
      localStorage.setItem('vantage_domain', domain);
    }, domain);
    await page.route('**/sources?domain=*', route => route.fulfill({ json: {
      sources: ['arXiv', 'PubMed', 'OpenAlex', 'Europe PMC'].map((name, id) => ({ id, name, articles: 206, domain })),
    }}));
    await page.route('**/api/status', route => route.fulfill({ json: { news_count: 10, research_count: 4 } }));
    await page.route('**/api/suggestions?*', route => route.fulfill({ json: { suggestions: [{ text: 'What is new?' }] } }));
    let retry = true;
    await page.route('**/api/search?*', route => {
      const question = new URL(route.request().url()).searchParams.get('q');
      if (question === 'Temporary worker error' && retry) {
        retry = false;
        return route.fulfill({ status: 503, json: { detail: { message: 'The worker is busy. Try again shortly.' } } });
      }
      return route.fulfill({ json: {
        domain, articles: [article], mode_used: 'summary', stream_url: '/summary?ticket=mock',
        briefing: { overview: [lead], in_depth: [], sentiments: { neutral: 1 } },
      }});
    });
    await page.route('**/summary?ticket=mock', route => route.fulfill({
      contentType: 'text/event-stream',
      body: [{ event: 'lead', ...lead }, { event: 'done', lead, sections, sources: [article] }]
        .map(event => 'data: ' + JSON.stringify(event) + '\n\n').join(''),
    }));
    await page.route('**/api/threads**', route => {
      const url = new URL(route.request().url());
      if (route.request().method() === 'POST') return route.fulfill({ json: { id: 'browser-only' } });
      if (url.pathname.endsWith('/legacy-fixture')) {
        return route.fulfill({ json: { domain, messages: [
          { id: 'legacy-prompt', role: 'user', content: 'Saved question' },
          { id: 'legacy-answer', role: 'assistant', payload: {
            domain, mode: 'summary', articles: [article], sources: [{ ...article, source: article.title }],
            sections: [{ heading: 'Old Response', body: 'Source S1 reports that the council investigated [S2]. Points: 9', citations: [citation] }],
          } },
        ] } });
      }
      return route.fulfill({ json: [{ id: 'legacy-fixture', title: 'Saved question', last_mode: 'summary',
        domain, updated_at: new Date().toISOString() }] });
    });
    await page.goto(process.env.LIVE_API_URL || 'http://192.168.100.10:8000');
    await page.getByRole('heading', {name: 'Vantage', exact: true}).waitFor();
    await page.locator('.feed-strip .feed-pill').first().waitFor();
    await page.waitForFunction(domain => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() === (domain === 'news' ? 'rgb(217, 72, 15)' : 'rgb(15, 118, 110)'), domain);
    const palette = await page.evaluate(async () => {
      const fonts = ['Silkscreen', 'Pixelify Sans Variable', 'JetBrains Mono Variable'];
      const loaded = await Promise.all(fonts.map(async font => (await document.fonts.load('14px "' + font + '"')).length));
      return { loaded, accent: getComputedStyle(document.documentElement).getPropertyValue('--accent').trim().toLowerCase(),
        paper: getComputedStyle(document.body).backgroundColor };
    });
    assert(palette.loaded.every(Boolean));
    assert.equal(palette.accent, domain === 'news' ? 'rgb(217, 72, 15)' : 'rgb(15, 118, 110)');
    assert.equal(palette.paper, domain === 'news' ? 'rgb(244, 241, 234)' : 'rgb(238, 241, 244)');
    const contrast = await page.evaluate(() => {
      const node = document.createElement('span');
      document.body.append(node);
      function luminance(token) {
        node.style.color = 'var(--' + token + ')';
        const channels = getComputedStyle(node).color.match(/\d+/g).slice(0, 3).map(value => {
          const c = Number(value) / 255;
          return c < .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
        });
        return channels.reduce((total, value, i) => total + value * [.2126, .7152, .0722][i], 0);
      }
      const ratios = [['ink', 'canvas'], ['muted', 'surface'], ['accent-dark', 'surface'],
        ['accent-dark', 'accent-soft'], ['accent-bright', 'ink']].map(([a, b]) => {
        const values = [luminance(a), luminance(b)].sort((x,y) => y - x);
        return (values[0] + .05) / (values[1] + .05);
      });
      node.remove();
      return ratios;
    });
    assert(contrast.every(ratio => ratio >= 4.5), 'Contrast ratios: ' + contrast.join(', '));
    const bounds = async () => {
      const result = await page.evaluate(() => ({
        width: innerWidth, scroll: document.documentElement.scrollWidth,
        clipped: [...document.querySelectorAll('body *')]
          .filter(node => { const r = node.getBoundingClientRect(); return r.width && r.right > innerWidth + .2 && !node.closest('.feed-strip,.suggestion-window,.dossier-timeline'); })
          .map(node => [node.className, node.getBoundingClientRect().right]),
      }));
      assert(result.width === result.scroll && !result.clipped.length, JSON.stringify(result));
    };
    await bounds();
    assert.equal(await page.locator('.feed-strip .feed-pill').count(), 4);
    assert.equal(await page.locator('.feed-strip .feed-pill').evaluateAll(nodes =>
      new Set(nodes.map(node => node.getBoundingClientRect().top)).size), 1);
    const composer = page.locator('.composer');
    const pixels = page.locator('.pixel-command-border');
    const shot = (state) => page.screenshot({ path: '/tmp/vantage-pixel-' + domain + '-' + width + '-' + state + '.png' });
    const stamp = () => pixels.evaluate(canvas => {
      const ctx = canvas.getContext('2d');
      const frame = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
      let pixels = 0, hash = 2166136261;
      const colors = new Set();
      for (let i = 0; i < frame.length; i += 4) {
        if (!frame[i + 3]) continue;
        assertOpaque(frame[i + 3]);
        pixels += 1;
        const rgb = (frame[i] << 16) + (frame[i + 1] << 8) + frame[i + 2];
        colors.add(rgb);
        hash = Math.imul(hash ^ rgb ^ i, 16777619);
      }
      function assertOpaque(alpha) {
        if (alpha !== 255) throw new Error('A pixel was blended');
      }
      return { pixels, hash, colors: colors.size, smoothing: ctx.imageSmoothingEnabled };
    });
    const bleed = async () => {
      const frame = await composer.boundingBox();
      const signal = await pixels.boundingBox();
      assert(Math.abs(frame.x - signal.x - 16) <= 1 && Math.abs(frame.y - signal.y - 16) <= 1);
      assert(Math.abs(signal.width - frame.width - 32) <= 1 && Math.abs(signal.height - frame.height - 32) <= 1);
      assert(signal.x >= 0 && signal.x + signal.width <= width + 1);
      assert.equal(await pixels.evaluate(node => getComputedStyle(node).pointerEvents), 'none');
    };
    await bleed();
    assert.equal(await composer.evaluate(node => getComputedStyle(node).borderTopWidth), '3px');
    const idle = await stamp();
    assert(idle.pixels > 100 && idle.colors >= 4 && !idle.smoothing, JSON.stringify(idle));
    await shot('idle');
    await page.waitForTimeout(400);
    assert.notEqual((await stamp()).hash, idle.hash);
    await shot('idle-next-frame');
    await page.getByRole('textbox', {name: 'Your question'}).focus();
    await page.waitForTimeout(210);
    assert((await stamp()).colors >= 5);
    await shot('focused');
    await page.getByRole('button', {name: 'Instant', exact: true}).click();
    assert.equal(await pixels.count(), 0);
    assert.equal(await composer.evaluate(node => getComputedStyle(node).borderTopWidth), '3px');
    await shot('instant');
    const brief = page.getByRole('button', {name: 'AI Brief', exact: true});
    await brief.hover();
    await page.waitForTimeout(100);
    assert.match(await brief.evaluate(node => getComputedStyle(node).transform), /-2, -2/);
    assert.match(await brief.evaluate(node => getComputedStyle(node).boxShadow), /5px 5px/);
    await page.mouse.down();
    await page.waitForTimeout(100);
    assert.match(await brief.evaluate(node => getComputedStyle(node).transform), /2, 2/);
    await page.mouse.up();
    const submit = async query => {
      await page.getByRole('textbox', {name: 'Your question'}).fill(query);
      await page.getByRole('button', {name: 'Send question'}).click();
    };
    await submit('Who opened the inquiry?');
    await page.getByRole('heading', {name: '02 // Sequence Of Events'}).waitFor();
    await page.waitForTimeout(200);
    await submit('Temporary worker error');
    await page.getByRole('alert').waitFor();
    assert.match(await page.getByRole('alert').innerText(), /worker is busy/);
    await page.getByRole('button', {name: 'Retry', exact: true}).click();
    await page.locator('.dossier').nth(1).locator('.fact-bullets').first().waitFor();
    assert.equal(await page.locator('.dossier').count(), 2);
    const pinned = await page.locator('.masthead').evaluate(node => getComputedStyle(node).position);
    assert.equal(pinned, 'sticky');
    await page.locator('.dossier-timeline a').first().click();
    await page.waitForTimeout(250);
    const masthead = await page.locator('.masthead').boundingBox();
    const first = await page.locator('.dossier').first().boundingBox();
    assert(first.y >= masthead.y + masthead.height - 1, 'Timeline anchor hidden under masthead');
    assert.equal(await page.locator('.dock').count(), 0);
    await bleed();
    assert.equal(await page.locator('.masthead .composer').count(), 1);
    await bounds();
    await shot('dossier');
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.waitForTimeout(100);
    const still = await stamp();
    await page.waitForTimeout(400);
    assert(still.pixels > 100 && (await stamp()).hash === still.hash);
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.getByRole('button', {name: 'History', exact: true}).click();
    await page.getByRole('heading', {name: domain === 'news' ? 'News History' : 'Research History'}).waitFor();
    assert.equal(await page.locator('#thread-vault').evaluate(node => getComputedStyle(node).backgroundColor), domain === 'news' ? 'rgb(251, 249, 245)' : 'rgb(248, 250, 252)');
    await page.getByRole('button', {name: /Saved question/}).click();
    await page.getByRole('heading', {name: 'Saved question', exact: true}).waitFor();
    const legacy = await page.locator('.dossier-grid').innerText();
    assert.match(legacy, /the council investigated\./);
    assert.doesNotMatch(legacy, /Source S1|\[S2\]|Points:/);
    console.log(domain + ' ' + width + ': masthead, fonts, source strip, pixel bus and Retry passed');
  } finally {
    await page.close();
  }
}

(async () => {
  const browser = await chromium.launch({
    ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
    args: ['--no-sandbox'],
  });
  try {
    for (const width of (process.env.VIEWPORTS || '1440,1280,1024,768,390,320').split(',').map(Number)) {
      for (const domain of ['news', 'research']) await verify(browser, width, domain);
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
