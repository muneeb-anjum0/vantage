import { useEffect, useRef, useState } from 'react';
import ElectricBorder from './ElectricBorder.jsx';

const perspectives = [['', 'All perspectives'], ['positive', 'Positive'], ['neutral', 'Neutral'], ['negative', 'Negative']];

export default function ChatDock({ onSend, busy, mode, setMode, sentiment, setSentiment, domain }) {
  const targetColor = domain === 'research' ? '#2563EB' : '#059669';
  const [color, setColor] = useState(targetColor);
  const previousColor = useRef(targetColor);
  useEffect(() => {
    const start = performance.now();
    const rgb = hex => [1, 3, 5].map(offset => parseInt(hex.slice(offset, offset + 2), 16));
    const from = rgb(previousColor.current);
    const to = rgb(targetColor);
    let frame;
    function paint(now) {
      const progress = Math.min(1, (now - start) / 350);
      const weight = 1 - (1 - progress) ** 3;
      const next = '#' + to.map((channel, index) =>
        Math.round(from[index] + weight * (channel - from[index])).toString(16).padStart(2, '0')).join('');
      previousColor.current = next;
      setColor(next);
      if (progress < 1) frame = requestAnimationFrame(paint);
    }
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
      previousColor.current = targetColor;
      setColor(targetColor);
    } else if (previousColor.current !== targetColor) {
      frame = requestAnimationFrame(paint);
    }
    return () => cancelAnimationFrame(frame);
  }, [targetColor]);
  const [value, setValue] = useState('');
  const textarea = useRef(null);
  const menu = useRef(null);
  useEffect(() => {
    textarea.current.style.height = 'auto';
    textarea.current.style.height = Math.min(140, textarea.current.scrollHeight) + 'px';
  }, [value]);
  useEffect(() => {
    const dismiss = event => {
      if (menu.current && (!menu.current.contains(event.target) || event.key === 'Escape')) menu.current.open = false;
    };
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('keydown', dismiss);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('keydown', dismiss);
    };
  }, []);
  function submit(event) {
    event.preventDefault();
    if (!busy && value.trim()) {
      onSend(value.trim());
      setValue('');
    }
  }
  return <ElectricBorder theme="light" borderRadius={2} thickness={1.5} strands={3} speed={1}
    chaos={0.5} spread={0.6} arcs={1} flicker={0.5} interactive={false}
    active={mode === 'summary'} color={color}>
    <form id="composer" className="composer" data-mode={mode} onSubmit={submit}>
    <label className="terminal-prefix" htmlFor="question">VANTAGE://{domain.toUpperCase()} &gt;</label>
    <div className="question-field">
    <textarea id="question" ref={textarea} rows={1} maxLength={1000} value={value}
      aria-label="Your question"
      onChange={event => setValue(event.target.value)}
      onKeyDown={event => {
        if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) submit(event);
      }} />
    {!value && <span key={domain} className="question-placeholder theme-enter" aria-hidden="true">
      {domain === 'news' ? 'Ask about the news' : 'Ask about the research'}
    </span>}
    </div>
    <div className="composer-controls">
      {domain === 'news' && <details ref={menu} className="perspectives">
        <summary className="quiet">{perspectives.find(([key]) => key === sentiment)?.[1]} <span aria-hidden="true">⌄</span></summary>
        <div className="perspective-menu">{perspectives.map(([key, label]) => <button type="button" key={key}
          className={key} aria-pressed={key === sentiment}
          onClick={() => { setSentiment(key); menu.current.open = false; }}>{label}</button>)}</div>
      </details>}
      <div className="segmented mode-switch" role="group" aria-label="Response mode" data-mode={mode}>
        <span className="mode-thumb" aria-hidden="true" />
        {[['instant', 'Instant'], ['summary', 'AI Brief']].map(([key, label]) =>
          <button type="button" key={key} aria-pressed={mode === key} onClick={() => setMode(key)}>{label}</button>)}
      </div>
      <button id="send" type="submit" disabled={busy || !value.trim()} aria-label={busy ? 'Working' : 'Send question'}>
        {busy ? <span className="spinner" /> : <span aria-hidden="true">Run ↵</span>}
      </button>
    </div>
    </form>
  </ElectricBorder>;
}
