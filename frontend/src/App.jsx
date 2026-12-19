import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import Header from './components/Header.jsx';
import HeroEmptyState, { FeedMarquee, SuggestedCarousel } from './components/HeroEmptyState.jsx';
import ChatDock from './components/ChatDock.jsx';
import ResponseCard from './components/ResponseCard.jsx';
import ThreadVaultModal from './components/ThreadVaultModal.jsx';
import TrendsModal from './components/TrendsModal.jsx';
import { documentLabel, preference, remember, request, summary, turnId } from './api.js';

const threadKey = domain => 'vantage_active_thread_' + domain;

function briefSections(briefing) {
  return (briefing.in_depth || []).map(point => ({ title: point.title, paragraphs: point.paragraphs }));
}

function dossierTurns(messages) {
  const turns = [];
  for (const message of messages) {
    if (message.role === 'user') {
      turns.push({ id: message.id, prompt: message.content });
    } else if (turns.length && !turns.at(-1).answer) {
      turns.at(-1).answer = message;
    } else {
      turns.push({ id: message.id, prompt: message.payload?.prompt || 'Saved briefing', answer: message });
    }
  }
  return turns;
}

export default function App() {
  const [domain, setDomain] = useState(() => preference('vantage_domain') === 'research' ? 'research' : 'news');
  const [mode, setMode] = useState(() => preference('vantage_query_mode') === 'summary' ? 'summary' : 'instant');
  const [sentiment, setSentiment] = useState('');
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);
  const [thread, setThread] = useState(null);
  const [history, setHistory] = useState(false);
  const [trends, setTrends] = useState(false);
  const [status, setStatus] = useState(null);
  const [feeds, setFeeds] = useState([]);
  const [newsPrompts, setNewsPrompts] = useState([]);
  const [sync, setSync] = useState({ running: false });
  const active = useRef(null);
  const refreshJob = useRef(null);
  const refreshPending = useRef(false);
  const latestDomain = useRef(domain);
  const end = useRef(null);
  const dock = useRef(null);
  const dockOrigin = useRef(null);
  const landing = messages.length === 0;

  useEffect(() => {
    latestDomain.current = domain;
    document.documentElement.dataset.domain = domain;
    remember('vantage_domain', domain);
  }, [domain]);
  useEffect(() => remember('vantage_query_mode', mode), [mode]);

  function reloadFeeds(target, signal) {
    return request('/sources?domain=' + target, { signal }).then(data => {
      if (latestDomain.current === target) setFeeds(data.sources);
    });
  }

  useEffect(() => {
    const controller = new AbortController();
    async function update() {
      try {
        const data = await request('/api/status', { signal: controller.signal });
        setStatus(data);
        await reloadFeeds(domain, controller.signal);
      } catch { /* Keep the last successful reading. */ }
    }
    update();
    const timer = setInterval(update, 30000);
    return () => { clearInterval(timer); controller.abort(); };
  }, [domain]);

  function suggestions(target, signal) {
    return request('/api/suggestions?domain=' + target, { signal })
      .then(data => {
        const rows = data.suggestions.slice(0, 5).map(row => row.text);
        if (latestDomain.current === target) setNewsPrompts(rows);
        return rows;
      }).catch(() => []);
  }
  useEffect(() => {
    const controller = new AbortController();
    suggestions(domain, controller.signal);
    return () => controller.abort();
  }, [domain]);

  useEffect(() => {
    function shortcuts(event) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setHistory(value => !value);
        setTrends(false);
      }
      if (event.shiftKey && event.key.toLowerCase() === 't' && !event.target.closest('input, textarea, [contenteditable]')) {
        event.preventDefault();
        setTrends(value => !value);
        setHistory(false);
      }
    }
    document.addEventListener('keydown', shortcuts);
    return () => document.removeEventListener('keydown', shortcuts);
  }, []);

  useLayoutEffect(() => {
    if (!dock.current) return;
    const observer = new ResizeObserver(entries => {
      document.documentElement.style.setProperty('--dock-clearance', (entries[0].target.offsetHeight + 104) + 'px');
    });
    observer.observe(dock.current);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (messages.length) end.current?.scrollIntoView({ block: 'end', behavior: 'smooth' });
  }, [messages.length]);

  useLayoutEffect(() => {
    const origin = dockOrigin.current;
    dockOrigin.current = null;
    if (landing || !origin || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const destination = dock.current.getBoundingClientRect();
    dock.current.animate([
      { transform: 'translate3d(0,' + (origin.top - destination.top) + 'px,0)' },
      { transform: 'translate3d(0,0,0)' },
    ], { duration: 420, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' });
  }, [landing]);

  function useThread(value, target = domain) {
    setThread(value);
    remember(threadKey(target), value);
    remember('vantage_active_thread_id', null);
  }

  function newChat() {
    active.current?.abort();
    active.current = null;
    setBusy(false);
    setMessages([]);
    useThread(null, domain);
  }

  async function loadThread(id, expectedDomain = null) {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    try {
      const suffix = expectedDomain ? '?domain=' + expectedDomain : '';
      const data = await request('/api/threads/' + id + suffix, { signal: controller.signal });
      if (controller.signal.aborted) return;
      if (expectedDomain && data.domain !== expectedDomain) return;
      const target = data.domain === 'research' ? 'research' : 'news';
      setMessages(data.messages);
      if (!expectedDomain) setDomain(target);
      useThread(id, target);
      setHistory(false);
    } catch (error) {
      if (!controller.signal.aborted) {
        useThread(null, expectedDomain || domain);
        setMessages([{ id: 'restore-error', role: 'assistant', content: error.message }]);
      }
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  useEffect(() => {
    const savedId = preference(threadKey(domain));
    const id = savedId || preference('vantage_active_thread_id');
    if (id) loadThread(id, savedId ? domain : null);
    return () => { active.current?.abort(); refreshJob.current?.abort(); };
  }, []);

  function switchDomain(target, fresh = false) {
    if (target === domain) return;
    active.current?.abort();
    active.current = null;
    setBusy(false);
    setDomain(target);
    setMessages([]);
    setThread(null);
    if (fresh) { remember(threadKey(target), null); return; }
    const id = preference(threadKey(target));
    if (id) loadThread(id, target);
  }

  async function reshufflePrompts() {
    const rows = await suggestions(domain);
    if (rows.length && rows.every((row, index) => row === newsPrompts[index])) {
      setNewsPrompts([...rows.slice(1), rows[0]]);
    }
  }

  async function refresh() {
    if (refreshPending.current) return;
    refreshPending.current = true;
    const target = domain;
    const controller = new AbortController();
    refreshJob.current = controller;
    const { signal } = controller;
    setSync(current => ({ ...current, running: true, message: '' }));
    try {
      const job = await request('/api/refresh?domain=' + target, { method: 'POST', signal });
      const deadline = Date.now() + 300000;
      while (!signal.aborted && Date.now() < deadline) {
        const data = await request('/api/status?job_id=' + job.job_id, { signal });
        setStatus(data);
        const details = data.refresh;
        if (details?.last_refreshed_at) {
          setSync(current => ({ ...current, stamp: details.last_refreshed_at }));
          await reloadFeeds(latestDomain.current, signal).catch(() => {});
        }
        if (details?.state === 'completed') {
          setSync(current => ({ ...current, message: 'Synced ' + Number(details.inserted || 0).toLocaleString() + ' new ' + documentLabel(target, Number(details.inserted)) }));
          return;
        }
        if (details?.state === 'failed') throw new Error('The refresh job failed.');
        await new Promise(resolve => setTimeout(resolve, 2500));
      }
      if (!signal.aborted) setSync(current => ({ ...current, message: 'Sync continues in the background.' }));
    } catch (error) {
      if (!signal.aborted) setSync(current => ({ ...current, message: error.message }));
    } finally {
      refreshPending.current = false;
      if (!signal.aborted) setSync(current => ({ ...current, running: false }));
    }
  }

  const pendingBridge = useRef(null);
  function bridge(target, prompt) {
    pendingBridge.current = prompt;
    switchDomain(target, true);
  }
  useEffect(() => {
    if (pendingBridge.current) {
      const prompt = pendingBridge.current;
      pendingBridge.current = null;
      send(prompt);
    }
  }, [domain]);

  async function send(prompt) {
    if (active.current) return;
    if (landing) dockOrigin.current = dock.current.getBoundingClientRect();
    const controller = new AbortController();
    active.current = controller;
    const { signal } = controller;
    const id = turnId();
    const answerId = id + '-answer';
    const start = performance.now();
    setBusy(true);
    setMessages(previous => [...previous, { id, role: 'user', content: prompt },
      { id: answerId, role: 'assistant', pending: true }]);
    function show(payload, content) {
      if (!signal.aborted) setMessages(previous => previous.map(message => message.id === answerId
        ? { ...message, pending: false, payload, content } : message));
    }
    try {
      const params = new URLSearchParams({ q: prompt, domain, mode });
      if (thread) params.set('thread_id', thread);
      if (domain === 'news' && sentiment) params.set('sentiment', sentiment);
      const data = await request('/api/search?' + params, { signal });
      const fallback = {
        domain, mode: 'instant', articles: data.articles, briefing: data.briefing, consensus: data.evidence?.consensus,
        message: data.message, bridge: data.suggested_domain, count: data.suggested_count, prompt, visuals: data.briefing.visuals,
        lead: data.briefing.overview?.[0], sections: briefSections(data.briefing), seconds: (performance.now() - start) / 1000,
      };
      let result = fallback;
      if (data.stream_url) {
        setMessages(previous => previous.map(message => message.id === answerId
          ? { ...message, stage: '[VEC] CORPUS RETRIEVED. OPENING DOSSIER...' } : message));
        const sections = [];
        let completed = false;
        let lead = null;
        try {
          await summary(data.stream_url, signal, event => {
            if (event.event === 'lead') lead = event;
            if (event.event === 'section') sections.push({ title: event.title, paragraphs: [] });
            if (event.event === 'sentence' && sections.length) sections.at(-1).paragraphs.push(event);
            if (['status', 'lead', 'sentence'].includes(event.event)) {
              show({ ...fallback, mode: 'summary', lead, sections: sections.map(section => ({
                ...section, paragraphs: [...section.paragraphs],
              })), note: event.event === 'status' ? event.note : null });
            }
            if (event.event === 'done') {
              completed = true;
              result = { ...fallback, mode: 'summary', lead: event.lead || lead, sections: event.sections || sections, note: null, sources: event.sources,
                visuals: event.visuals, consensus: event.consensus || fallback.consensus, seconds: (performance.now() - start) / 1000 };
            }
          });
        } catch (error) {
          if (signal.aborted) return;
        }
        if (!completed) result = { ...fallback, note: 'AI Brief did not complete. Showing the retrieved evidence.' };
      }
      if (signal.aborted) return;
      if (!data.stream_url && mode === 'summary' && data.articles.length) {
        result = { ...result, note: 'AI Brief is unavailable. Showing the retrieved evidence.' };
      }
      show(result);
      const content = result.message || [result.lead, ...result.sections.flatMap(section => section.paragraphs || [{ prose: section.body }])].filter(Boolean)
        .map(paragraph => paragraph.prose || paragraph.claim || '').join('\n');
      try {
        const record = await request('/api/threads', { method: 'POST', signal,
          body: { thread_id: thread, turn_id: id, prompt, content, payload: result, domain } });
        if (!signal.aborted) useThread(record.id, domain);
      } catch {
        if (!signal.aborted) show({ ...result, note: [result.note, 'Could not save this turn to History.'].filter(Boolean).join(' ') });
      }
    } catch (error) {
      show(undefined, error.message);
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  const turns = dossierTurns(messages);
  const visibleFeeds = feeds.filter(feed => (feed.domain || 'news') === domain);
  return <>
    <Header {...{ domain, setDomain: switchDomain, status, sync, refresh, newChat }} openHistory={() => setHistory(true)} openTrends={() => setTrends(true)} />
    <main className={landing ? 'landing' : 'chat'}>
      {landing ? <HeroEmptyState domain={domain} /> : <div id="thread" aria-label="Conversation">
        {turns.length > 1 && <nav className="dossier-timeline" aria-label="Dossier timeline">
          {turns.map((turn, index) => <a key={turn.id} href={'#dossier-' + turn.id}>
            [{String(index + 1).padStart(2, '0')}] {index === 0 ? 'Initial query' : turn.prompt}
          </a>)}
        </nav>}
        {turns.map((turn, index) => <ResponseCard key={turn.id} turn={turn} index={index}
          item={turn.answer || { pending: true }} onSwitch={bridge} feeds={feeds} />)}
        <div ref={end} />
      </div>}
      <div className="dock" ref={dock}>
        <ChatDock onSend={send} {...{ busy, mode, setMode, sentiment, setSentiment, domain }} />
      </div>
      {landing && <>
        <SuggestedCarousel prompts={newsPrompts} busy={busy} onSelect={send}
          onReshuffle={reshufflePrompts} />
        <FeedMarquee feeds={visibleFeeds} />
      </>}
    </main>
    <ThreadVaultModal open={history} close={() => setHistory(false)} active={thread} domain={domain} onSelect={id => loadThread(id, domain)}
      onDelete={id => { if (id === thread) newChat(); }} />
    <TrendsModal open={trends} close={() => setTrends(false)} feeds={visibleFeeds} domain={domain} />
  </>;
}
