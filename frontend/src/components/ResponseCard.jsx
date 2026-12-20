import { documentLabel } from '../api.js';
import { Fragment, useMemo } from 'react';
import { safeUrl } from '../api.js';

function displayText(value = '') {
  return String(value ?? '').trim()
    .replace(/^Source\s+S\d+\s+(?:indicates|states|reports|discusses|notes|shows)\s*(?:that\s+)?/i, '')
    .replace(/(?:according to\s+)?(?:\bSource\s+S\d+\b|\[\s*S\d+(?:\s*[,;/]\s*S\d+)*\s*\])/gi, '')
    .replace(/(?:Article|Comments) URL:\s*https?:\/\/\S+|(?:Points|#\s*Comments):\s*\d+/gi, '')
    .replace(/\s+([,.!?;:])/g, '$1').replace(/\s{2,}/g, ' ').trim();
}

function sourceLabel(row, fallback, url) {
  const label = displayText(row.source_name || fallback);
  return label && label.toLowerCase() !== displayText(row.title).toLowerCase()
    ? label : new URL(url).hostname;
}

function Links({ rows, publisher = row => row.source, sentiment = false }) {
  const seen = new Set();
  return rows.flatMap(row => {
    const url = safeUrl(row.url);
    if (!url || seen.has(url)) return [];
    const separator = seen.size ? ', ' : '';
    seen.add(url);
    const title = sourceLabel(row, publisher(row), url);
    const tone = ['negative', 'positive'].includes(row.sentiment_label) ? row.sentiment_label : 'neutral';
    return <Fragment key={url}>{separator}<a className={sentiment ? 'source-tone-' + tone : 'inline-citation'}
      href={url} target="_blank" rel="noopener noreferrer" title={row.title}>{title}</a></Fragment>;
  });
}

function Paragraph({ item }) {
  const prose = displayText(item.prose ?? item.claim ?? (item.segments || []).filter(part => part.type === 'text')
    .map(part => part.text).join(''));
  return <p className="stream-line">
    {item.lead && <strong className="depth-lead">{displayText(item.lead)}: </strong>}
    {prose}{item.citations?.length > 0 && <>{prose && (!/[.!?]$/.test(prose) ? '. ' : ' ')}<Links rows={item.citations} /></>}
  </p>;
}

function LegacyResponse({ html }) {
  const content = useMemo(() => {
    const template = document.createElement('template');
    template.innerHTML = html;
    const tags = new Set(['section', 'div', 'p', 'span', 'strong', 'h3', 'a', 'figure', 'figcaption', 'small']);
    function convert(node, key) {
      if (node.nodeType === Node.TEXT_NODE) {
        const value = displayText(node.textContent);
        return value ? (node.textContent.startsWith(' ') ? ' ' : '') + value
          + (node.textContent.endsWith(' ') ? ' ' : '') : '';
      }
      const tag = node.localName;
      if (!tags.has(tag)) return null;
      const Tag = tag;
      return <Tag key={key} className={node.className}
        {...(tag === 'a' ? { href: safeUrl(node.getAttribute('href')) || undefined, target: '_blank', rel: 'noopener noreferrer' } : {})}>
        {Array.from(node.childNodes).map(convert)}
      </Tag>;
    }
    return Array.from(template.content.childNodes).map(convert);
  }, [html]);
  return content;
}

function Meter({ data }) {
  const counts = data.briefing?.sentiments || {};
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
  if (data.domain === 'research') {
    const agreeing = Math.max(0, ...(data.consensus || []).map(claim =>
      claim.publisher_count || claim.source_ids?.length || claim.citations?.length || 0));
    const strong = agreeing >= 3;
    const filled = strong ? 8 : agreeing >= 2 ? 5 : 2;
    return <span className="block-meter">Consensus <span aria-hidden="true">[{'█'.repeat(filled)}{'░'.repeat(10 - filled)}]</span> {strong ? 'Strong' : agreeing >= 2 ? 'Shared' : 'Limited'}</span>;
  }
  if (!total) return null;
  const [tone, count] = Object.entries(counts).sort((left, right) => right[1] - left[1])[0];
  const percentage = Math.round(count / total * 100);
  const filled = Math.round(percentage / 10);
  return <span className={'block-meter source-tone-' + tone}>Tone <span aria-hidden="true">[{'█'.repeat(filled)}{'░'.repeat(10 - filled)}]</span> {percentage}% {tone.slice(0, 3)}</span>;
}

function DossierSections({ data }) {
  const legacy = (data.sections || []).map(section => section.heading
    ? { title: section.heading, paragraphs: section.body ? [{ prose: section.body, citations: section.citations }] : [], bullets: section.bullets, bulletCitations: section.bullet_citations }
    : section);
  const originalLead = legacy.find(section => /^(overview|lead)$/i.test(section.title));
  const lead = data.lead ? [data.lead] : originalLead?.paragraphs || data.briefing?.overview || data.overview || [];
  const sections = (legacy.length ? legacy.filter(section => section !== originalLead) : data.briefing?.in_depth || data.in_depth || [])
    .flatMap(section => /^in-depth$/i.test(section.title)
      ? section.paragraphs.map(paragraph => ({ title: paragraph.lead || 'Reported details', paragraphs: [{ ...paragraph, lead: undefined }] }))
      : [section]).filter(section => section.paragraphs?.length || section.bullets?.length);
  return <>
    {lead.length > 0 && <section className="executive-lead">
      <h3 className="briefing-heading">Executive lead</h3>
      {lead.map((point, index) => <Paragraph key={index} item={point} />)}
    </section>}
    {sections.length > 0 && <div className="dossier-grid" data-count={sections.length}>
      {sections.map((section, index) => <section key={index} className="dossier-section">
        <h3 className="briefing-heading">{String(index + 1).padStart(2, '0')} // {displayText(section.title)}</h3>
        {section.bullets?.length ? <ul className="fact-bullets">{section.bullets.map((prose, i) =>
          <li key={i}><Paragraph item={{ prose, citations: section.bulletCitations?.[i] }} /></li>)}</ul>
          : section.paragraphs.map((point, i) => <Paragraph key={i} item={point} />)}
      </section>)}
    </div>}
  </>;
}

export default function ResponseCard({ item, turn, index, feeds, onSwitch, onRetry, busy }) {
  const data = item.payload;
  const names = new Map(feeds.map(feed => [feed.id, feed.name]));
  const sources = data?.sources || data?.articles || [];
  const urls = new Set();
  return <article className="answer dossier" id={'dossier-' + turn.id}>
    <header className="dossier-header">
      <div className="dossier-kicker">{index === 0 ? 'Initial dossier' : 'Addendum ' + String(index + 1).padStart(2, '0')}</div>
      <h2>{turn.prompt}</h2>
      {data?.articles?.length > 0 && <div className="response-meta">
        {data.mode !== 'no_evidence' && <span className="mode-pill">{data.mode === 'summary' ? 'AI Brief' : 'Instant'}</span>}
        {Number.isFinite(data.seconds) && <span className="number">{data.seconds.toFixed(1)} s</span>}
        <span><span className="number">{data.articles.length}</span> {documentLabel(data.domain, data.articles.length)}</span>
        <Meter data={data} />
      </div>}
    </header>
    {item.pending ? <p className="terminal-status" role="status">{item.stage || '[PLAN] NORMALIZING QUERY...'} <span>█</span></p>
      : data?.error ? <section className="deck-error" role="alert">
        <h3 className="briefing-heading">Brief unavailable</h3>
        <p>{data.message}</p><button className="quiet" disabled={busy} onClick={onRetry}>Retry</button>
      </section>
      : !data ? <p role="status">{item.content}</p> : <>
        {data.bridge && <button className="quiet" onClick={() => onSwitch(data.bridge, data.prompt || turn.prompt)}>
          Open {data.bridge} corpus{data.count > 0 ? ' (' + data.count + ' ' + documentLabel(data.bridge, data.count) + ')' : ''}
        </button>}
        {data.note && <p className="mode-note" role="status">{data.note.startsWith('Qwen is')
          ? <>[SYN] ASSEMBLING DOSSIER... <span className="status-cursor">█</span></> : data.note}</p>}
        {data.message ? <p role="status">{data.message}</p> : data.html && !data.sections
          ? <LegacyResponse html={data.html} /> : <DossierSections data={data} />}
        {data.visuals?.map((visual, i) => <Visual key={i} visual={visual} />)}
        {sources.length > 0 && <section className="answer-sources">
          <h3 className="briefing-heading">Source ledger</h3>
          <div className="source-ledger">{sources.map((row, i) => {
            const url = safeUrl(row.url);
            if (!url || urls.has(url)) return null;
            urls.add(url);
            const name = sourceLabel(row, names.get(row.source) || row.source, url);
            return <a key={url} href={url} target="_blank" rel="noopener noreferrer" title={row.title}
              className={'source-ticket source-tone-' + (row.sentiment_label || 'neutral')}>
              [S{i + 1}] {name}
            </a>;
          })}</div>
        </section>}
      </>}
  </article>;
}

function Visual({ visual }) {
  const items = visual.items || visual.rows || [];
  if (!items.length) return null;
  const max = Math.max(1, ...items.map(item => Number(item.value) || 0));
  return <figure className="depth-visual">
    <figcaption>{visual.title}</figcaption>
    {items.map((item, index) => <div key={index}>
      <span>{item.label || item.source}</span>
      {visual.type === 'comparison_bar' && <meter min={0} max={max} value={item.value} aria-label={item.source} />}
      <strong>{item.display || (typeof item.value === 'number' ? item.value + (visual.unit || '') : null) ||
        (item.counts && Object.entries(item.counts).map(([key, value]) => value + ' ' + key).join(' · '))}</strong>
    </div>)}
  </figure>;
}
