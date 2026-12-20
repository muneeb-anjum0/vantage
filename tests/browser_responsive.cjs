const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { writeFileSync } = require('node:fs');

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
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => {
      if (message.type() === 'error' && !message.text().includes('503')) errors.push(message.text());
    });
    await page.addInitScript(domain => {
      localStorage.setItem('vantage_query_mode', 'summary');
      localStorage.setItem('vantage_domain', domain);
    }, domain);
    const fetchedDomains = new Set();
    await page.route('**/sources?domain=*', route => {
      const requested = new URL(route.request().url()).searchParams.get('domain');
      fetchedDomains.add(requested);
      const names = requested === 'research'
        ? { arxiv_ai: 'arXiv AI', arxiv_lg: 'arXiv LG', pubmed: 'PubMed', openalex: 'OpenAlex', pmc: 'Europe PMC' }
        : { bbc: 'BBC', pbs: 'PBS', guardian: 'The Guardian', dawn: 'Dawn' };
      return route.fulfill({ json: { sources: Object.entries(names)
        .map(([id, name]) => ({ id, name, articles: 206, domain: requested })) } });
    });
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
      const rows = [{ id: 'legacy-fixture', title: 'Saved question', pinned: true },
        { id: 'browser-only', title: 'Current dossier' },
        ...Array.from({ length: 18 }, (_, i) => ({ id: 'saved-' + i,
          title: i === 0 ? 'LongHeadline'.repeat(16) : 'Saved dossier ' + i }))];
      const search = url.searchParams.get('q')?.toLowerCase() || '';
      return route.fulfill({ json: url.searchParams.get('domain') === domain ? rows
        .filter(row => row.title.toLowerCase().includes(search))
        .map(row => ({ ...row, last_mode: 'summary', domain, message_count: 2,
          updated_at: new Date().toISOString() })) : [] });
    });
    await page.goto(process.env.LIVE_API_URL || 'http://192.168.100.10:8000');
    await page.getByRole('heading', {name: 'Vantage', exact: true}).waitFor();
    await page.locator('.feed-strip .feed-pill').first().waitFor();
    await page.waitForFunction(domain => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() === (domain === 'news' ? 'rgb(217, 72, 15)' : 'rgb(15, 118, 110)')
      && getComputedStyle(document.body).backgroundColor === (domain === 'news' ? 'rgb(244, 241, 234)' : 'rgb(238, 241, 244)'), domain);
    assert.equal(await page.locator('.topbar').evaluate(node => getComputedStyle(node).borderBottomWidth), '0px');
    assert.match(await page.locator('.feed-pill small').first().evaluate(node => getComputedStyle(node).fontFamily), /Inter/);
    assert.deepEqual([...fetchedDomains].sort(), ['news', 'research']);
    if (domain === 'research') assert.match(await page.locator('.feed-pill').first().innerText(), /arXiv\s+412/);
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
    const history = page.getByRole('button', { name: 'History', exact: true });
    const panel = page.getByRole('region', { name: domain === 'news' ? 'News History' : 'Research History' });
    const closed = () => page.waitForFunction(() => document.querySelector('.history-trigger').ariaExpanded === 'false'
      && !document.querySelector('#history-dropdown'));
    async function inspectHistory(view) {
      await panel.getByRole('button', { name: /Saved question/ }).waitFor();
      await panel.evaluate(node => Promise.all(node.getAnimations().map(animation => animation.finished)));
      assert.equal(await history.getAttribute('aria-expanded'), 'true');
      assert.equal(await history.getAttribute('aria-controls'), 'history-dropdown');
      const button = await history.boundingBox();
      const menu = await panel.boundingBox();
      assert(Math.abs(menu.y - button.y - button.height - 8) < 1, JSON.stringify({ button, menu }));
      if (width <= 640) {
        assert(Math.abs(menu.x - 12) < 1 && Math.abs(menu.x + menu.width - width + 12) < 1);
      } else {
        assert(Math.abs(menu.x + menu.width - button.x - button.width) < 1);
      }
      assert.equal(await panel.evaluate(node => getComputedStyle(node).backgroundColor),
        domain === 'news' ? 'rgb(251, 249, 245)' : 'rgb(248, 250, 252)');
      assert(await panel.evaluate(node => {
        const rect = node.getBoundingClientRect();
        const target = document.elementFromPoint(rect.left + rect.width / 2, rect.top + 12);
        node.scrollTop = 80;
        const scrolled = node.scrollTop > 0;
        node.scrollTop = 0;
        return node.contains(target) && scrolled;
      }), 'History must scroll and sit above the masthead');
      await bounds();
      await page.screenshot({ path: '/tmp/vantage-polish-' + domain + '-' + width + '-' + view + '.png' });
    }
    await page.keyboard.press('Control+k');
    await inspectHistory('landing');
    await panel.getByRole('searchbox').fill('Saved question');
    await page.waitForFunction(() => document.querySelectorAll('.history-row').length === 1);
    await page.keyboard.press('Escape');
    await closed();
    assert(await history.evaluate(node => document.activeElement === node));
    await history.click();
    await panel.waitFor();
    await page.mouse.click(5, 150);
    await closed();
    await history.click();
    await panel.waitFor();
    await history.click();
    await closed();
    assert.equal(await page.locator('.feed-strip .feed-pill').count(), 4);
    assert.equal(await page.locator('.feed-strip .feed-pill').evaluateAll(nodes =>
      new Set(nodes.map(node => node.getBoundingClientRect().top)).size), 1);
    const composer = page.locator('.composer');
    const svg = composer.locator('.command-orbit-svg');
    const motion = () => page.evaluate(() => document.getAnimations().filter(animation =>
      animation.animationName === 'command-orbit-loop').map(animation => ({
        time: animation.currentTime,
        duration: animation.effect.getTiming().duration,
        delay: animation.effect.getTiming().delay,
        frames: animation.effect.getKeyframes().map(frame => Object.keys(frame).filter(key =>
          !['offset', 'computedOffset', 'easing', 'composite'].includes(key))),
      })));
    async function checkOrbit(duration) {
      assert.equal(await svg.count(), 1);
      assert.equal(await svg.getAttribute('viewBox'), null);
      const geometry = await composer.evaluate(node => {
        const svg = node.querySelector('.command-orbit-svg');
        const surface = node.querySelector('.composer-content');
        const bounds = element => {
          const { x, y, width, height } = element.getBoundingClientRect();
          return [x, y, width, height];
        };
        const rects = [...svg.querySelectorAll('rect')].map(rect => ({
          ...Object.fromEntries(['x', 'y', 'width', 'height', 'stroke-width', 'pathLength', 'shape-rendering']
            .map(attribute => [attribute, rect.getAttribute(attribute)])),
          length: rect.getTotalLength(),
          timing: getComputedStyle(rect).animationTimingFunction,
        }));
        return { frame: bounds(node), overlay: bounds(svg), surface: bounds(surface), rects,
          padding: getComputedStyle(node).paddingTop, border: getComputedStyle(node).borderTopWidth,
          clipping: getComputedStyle(svg).overflow, outerClipping: getComputedStyle(node).overflow,
          pointer: getComputedStyle(svg).pointerEvents };
      });
      assert.deepEqual(geometry.frame, geometry.overlay);
      const [x, y, width, height] = geometry.frame;
      assert.deepEqual(geometry.surface, [x + 3, y + 3, width - 6, height - 6]);
      assert.equal(geometry.padding, '3px');
      assert.equal(geometry.border, '0px');
      assert.equal(geometry.clipping, 'hidden');
      assert.equal(geometry.outerClipping, 'visible');
      assert.equal(geometry.pointer, 'none');
      assert.equal(geometry.rects.length, 4);
      for (const { length, timing, ...attributes } of geometry.rects) {
        assert.deepEqual(attributes, { x: '0', y: '0', width: '100%', height: '100%',
          'stroke-width': '6', pathLength: '1000', 'shape-rendering': 'crispEdges' });
        assert(Math.abs(length - 2 * (width + height)) < .25);
        assert.equal(timing, 'linear');
      }
      assert.equal(await composer.locator('canvas').count(), 0);
      const animations = await motion();
      assert.equal(animations.length, 4);
      for (const [index, animation] of animations.entries()) {
        assert.equal(animation.duration, duration);
        assert(Math.abs(animation.delay - duration * [0, -.06, -.12, -.185][index]) < .1);
        assert(animation.frames.every(properties => properties.join(',') === 'strokeDashoffset'));
      }
    }
    await checkOrbit(4200);
    assert.match(await composer.evaluate(node => getComputedStyle(node).boxShadow), /4px 4px 0px/);
    const before = await motion();
    await page.getByRole('textbox', {name: 'Your question'}).focus();
    await page.waitForTimeout(150);
    const after = await motion();
    assert(after.every((animation, i) => animation.time > before[i].time));
    assert.equal(await composer.evaluate(node => getComputedStyle(node).backgroundColor),
      domain === 'news' ? 'rgb(184, 59, 10)' : 'rgb(17, 94, 89)');
    if (domain === 'news') {
      const perspective = composer.locator('.perspectives summary');
      await perspective.click();
      const option = composer.getByRole('button', { name: 'Positive', exact: true });
      await option.waitFor();
      assert(await option.evaluate(node => {
        const { x, y, width, height } = node.getBoundingClientRect();
        return node.contains(document.elementFromPoint(x + width / 2, y + height / 2));
      }), 'Perspective option is clipped');
      await page.keyboard.press('Escape');
    }
    await page.getByRole('button', {name: 'Instant', exact: true}).click();
    assert.equal((await motion()).length, 0);
    assert.equal(await svg.count(), 0);
    assert.equal(await composer.evaluate(node => getComputedStyle(node).paddingTop), '3px');
    const brief = page.getByRole('button', {name: 'AI Brief', exact: true});
    await brief.hover();
    await page.waitForFunction(node => /-2, -2/.test(getComputedStyle(node).transform), await brief.elementHandle());
    assert.match(await brief.evaluate(node => getComputedStyle(node).boxShadow), /5px 5px/);
    await page.mouse.down();
    await page.waitForFunction(node => /2, 2/.test(getComputedStyle(node).transform), await brief.elementHandle());
    assert.match(await brief.evaluate(node => getComputedStyle(node).transform), /2, 2/);
    await page.mouse.up();
    const submit = async query => {
      await page.getByRole('textbox', {name: 'Your question'}).fill(query);
      await page.getByRole('button', {name: 'Send question'}).click();
    };
    await submit('Who opened the inquiry?');
    await page.locator('.masthead .composer[data-busy="true"]').waitFor();
    await checkOrbit(2100);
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
    await checkOrbit(4200);
    assert.equal(await page.locator('.masthead .composer').count(), 1);
    await bounds();
    if (width === 1280) {
      const box = await svg.boundingBox();
      const length = 2 * (box.width + box.height);
      const phases = [
        ['top', box.width / 2],
        ['right', box.width + box.height / 2],
        ['bottom', box.width + box.height + box.width / 2],
        ['left', box.width * 2 + box.height * 1.5],
      ];
      const samples = [];
      const prefix = '/tmp/vantage-orbit-' + domain;
      for (const [edge, distance] of phases) {
        const phase = (distance / length + 1 - .2025) % 1;
        await svg.evaluate((node, time) => {
          for (const animation of node.getAnimations({ subtree: true })) {
            animation.pause();
            animation.currentTime = time;
          }
        }, phase * 4200);
        const file = prefix + '-' + edge + '.png';
        await page.screenshot({ path: file });
        samples.push({ edge, distance, phase, file, box });
      }
      writeFileSync(prefix + '-samples.json', JSON.stringify(samples));
      await svg.evaluate(node => node.getAnimations({ subtree: true }).forEach(animation => animation.play()));
    }
    await page.emulateMedia({ reducedMotion: 'reduce' });
    assert.equal((await motion()).length, 0);
    assert.equal(await svg.isVisible(), false);
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    await page.waitForFunction(() => window.scrollY > 0);
    if (width > 900) await page.locator('.dossier-readout[data-visible=true]').waitFor();
    await history.click();
    await inspectHistory('dossier');
    assert.equal(await panel.locator('.history-row[data-active=true] .history-open strong').innerText(), 'Current dossier');
    await panel.getByRole('button', { name: /Saved question/ }).click();
    await closed();
    await page.getByRole('heading', {name: 'Saved question', exact: true}).waitFor();
    const legacy = await page.locator('.dossier-grid').innerText();
    assert.match(legacy, /the council investigated\./);
    assert.doesNotMatch(legacy, /Source S1|\[S2\]|Points:/);
    await history.click();
    await panel.waitFor();
    const other = domain === 'news' ? 'Research' : 'News';
    const header = await page.locator('.topbar').elementHandle();
    await page.getByRole('button', { name: other, exact: true }).click();
    await closed();
    assert(await header.evaluate(node => node === document.querySelector('.topbar')));
    await history.click();
    await page.getByRole('region', { name: other + ' History' }).getByText('No saved dossiers yet').waitFor();
    await page.getByRole('button', { name: '+ New', exact: true }).click();
    await closed();
    assert.deepEqual(errors, []);
    console.log(domain + ' ' + width + ': masthead, fonts, source strip, continuous SVG orbit, Retry and anchored History passed');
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
