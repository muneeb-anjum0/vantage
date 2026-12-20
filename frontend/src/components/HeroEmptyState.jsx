import { useEffect, useRef } from 'react';

export default function HeroEmptyState({ domain, outlets }) {
  return <div className="hero">
    <h1>Vantage</h1>
    <p className="theme-enter" key={domain}>{domain === 'news'
      ? (outlets ? `Regional and tech news from ${outlets} outlets.` : 'Regional and tech news intelligence.')
      : 'Peer-reviewed sports science, biomechanics, nutrition & tech research intelligence.'}</p>
  </div>;
}

export function SuggestedCarousel({ prompts, busy, onSelect, onReshuffle }) {
  const track = useRef(null);
  const hovering = useRef(false);
  useEffect(() => {
    const node = track.current;
    if (!node || prompts.length < 2 || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    let frame;
    let previous = performance.now();
    let offset = 0;
    let speed = 22;
    const target = () => hovering.current ? 0 : 22;
    const tick = now => {
      const dt = Math.min((now - previous) / 1000, 0.05);
      previous = now;
      speed += (target() - speed) * (1 - Math.exp(-3.2 * dt));
      const loop = node.scrollWidth / 2;
      if (loop > 0) {
        offset = (offset + speed * dt) % loop;
        node.style.transform = `translate3d(${-offset}px, 0, 0)`;
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [prompts]);
  if (!prompts.length) return null;
  const cards = (copy, hidden = false) => prompts.map((prompt, index) => <button
    className="suggestion-card" key={copy + prompt} disabled={busy} tabIndex={hidden ? -1 : undefined}
    onClick={() => onSelect(prompt)}>{prompt}</button>);
  return <section className="suggestion-carousel" aria-label="Suggested questions">
    <div className="suggestion-window" onPointerEnter={() => { hovering.current = true; }}
      onPointerLeave={() => { hovering.current = false; }}>
      <div className="suggestion-track" ref={track}>
        <div className="suggestion-group">{cards(0)}</div>
        <div className="suggestion-group" aria-hidden="true">{cards(1, true)}</div>
      </div>
    </div>
    <button className="quiet reshuffle" onClick={onReshuffle}>↻ Reshuffle</button>
  </section>;
}

export function FeedMarquee({ feeds }) {
  const providers = new Map();
  for (const feed of feeds) {
    const id = feed.id.startsWith('arxiv_') ? 'arxiv' : feed.id;
    const previous = providers.get(id);
    providers.set(id, { ...feed, id, short_name: id === 'arxiv' ? 'arXiv' : feed.short_name,
      articles: (previous?.articles || 0) + (feed.articles || 0) });
  }
  if (!feeds.length) return null;
  return <section className="feed-directory" aria-label="Live sources">
    <h2>Live sources</h2>
    <div className="feed-strip" tabIndex={0} aria-label="Source counts">
      {[...providers.values()].map(feed => <span className="feed-pill" key={feed.id}>
        {feed.short_name || feed.name} <small>{feed.articles ?? 0}</small>
      </span>)}
    </div>
  </section>;
}
