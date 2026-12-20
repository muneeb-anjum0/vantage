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
    let releaseSummary;
    const firstSummary = new Promise(resolve => { releaseSummary = resolve; });
    await page.route('**/summary?ticket=mock', async route => {
      await firstSummary;
      return route.fulfill({
      contentType: 'text/event-stream',
      body: [{ event: 'lead', ...lead }, { event: 'done', lead, sections, sources: [article] }]
        .map(event => 'data: ' + JSON.stringify(event) + '\n\n').join(''),
      });
    });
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
    const tracers = () => composer.evaluate(node => {
      const rect = node.getBoundingClientRect();
      return ['::before', '::after'].map((pseudo, index) => {
        const style = getComputedStyle(node, pseudo);
        const motion = style.transform === 'none' ? 0 : new DOMMatrix(style.transform).m41;
        const width = parseFloat(style.width);
        const start = index === 0 ? 3 + parseFloat(style.left) + motion
          : rect.width - 3 - parseFloat(style.right) - width + motion;
        return { content: style.content, height: style.height, start, end: start + width,
          frame: rect.width, overflow: style.overflowX, pointer: style.pointerEvents,
          duration: style.animationDuration, timing: style.animationTimingFunction };
      });
    });
    const motion = () => page.evaluate(() => document.getAnimations().filter(animation =>
      animation.animationName === 'command-trace').map(animation => ({
        time: animation.currentTime,
        duration: animation.effect.getTiming().duration,
        frames: animation.effect.getKeyframes().map(frame => Object.keys(frame).filter(key =>
          !['offset', 'computedOffset', 'easing', 'composite'].includes(key))),
      })));
    async function checkRails(durations) {
      const rails = await tracers();
      assert.deepEqual(rails.map(rail => rail.duration), durations);
      for (const rail of rails) {
        assert(rail.height === '3px' && rail.overflow === 'hidden' && rail.pointer === 'none', JSON.stringify(rail));
        assert(rail.start >= -.2 && rail.end <= rail.frame + .2, JSON.stringify(rail));
        assert.equal(rail.timing, 'linear');
      }
      assert.equal(await composer.locator('canvas').count(), 0);
    }
    await checkRails(['2.8s', '3.7s']);
    assert.equal(await composer.evaluate(node => getComputedStyle(node).borderTopWidth), '3px');
    assert.match(await composer.evaluate(node => getComputedStyle(node).boxShadow), /4px 4px 0px/);
    const before = await motion();
    assert.equal(before.length, 2);
    assert(before.every(animation => animation.frames.every(properties =>
      properties.every(key => ['transform', 'opacity'].includes(key)))));
    await page.getByRole('textbox', {name: 'Your question'}).focus();
    await page.waitForTimeout(150);
    const after = await motion();
    assert(after.every((animation, i) => animation.time > before[i].time));
    assert.equal(await composer.evaluate(node => getComputedStyle(node).borderTopColor),
      domain === 'news' ? 'rgb(184, 59, 10)' : 'rgb(17, 94, 89)');
    await page.getByRole('button', {name: 'Instant', exact: true}).click();
    assert.equal((await motion()).length, 0);
    assert((await tracers()).every(rail => rail.content === 'none'));
    assert.equal(await composer.evaluate(node => getComputedStyle(node).borderTopWidth), '3px');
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
    await page.locator('.masthead .composer[data-busy="true"]').waitFor();
    await checkRails(['1.4s', '1.9s']);
    releaseSummary();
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
    await checkRails(['2.8s', '3.7s']);
    assert.equal(await page.locator('.masthead .composer').count(), 1);
    await bounds();
    if (domain === 'news' && width === 1280) {
      await page.screenshot({ path: '/tmp/vantage-ai-brief-news.png' });
    }
    await page.emulateMedia({ reducedMotion: 'reduce' });
    assert.equal((await motion()).length, 0);
    assert((await tracers()).every(rail => rail.content === 'none'));
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.getByRole('button', {name: 'History', exact: true}).click();
    await page.getByRole('heading', {name: domain === 'news' ? 'News History' : 'Research History'}).waitFor();
    assert.equal(await page.locator('#thread-vault').evaluate(node => getComputedStyle(node).backgroundColor), domain === 'news' ? 'rgb(251, 249, 245)' : 'rgb(248, 250, 252)');
    await page.getByRole('button', {name: /Saved question/}).click();
    await page.getByRole('heading', {name: 'Saved question', exact: true}).waitFor();
    const legacy = await page.locator('.dossier-grid').innerText();
    assert.match(legacy, /the council investigated\./);
    assert.doesNotMatch(legacy, /Source S1|\[S2\]|Points:/);
    console.log(domain + ' ' + width + ': masthead, fonts, source strip, CSS rails and Retry passed');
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
