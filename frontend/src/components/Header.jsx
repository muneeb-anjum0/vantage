import { documentLabel, relativeTime } from '../api.js';
import HistoryDropdown from './HistoryDropdown.jsx';
import TelemetryPopover from './TelemetryPopover.jsx';

export default function Header({ domain, setDomain, status, sync, refresh, history, newChat, openTrends, title, busy }) {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    function update() {
      const dossier = document.querySelector('.dossier-header');
      const masthead = document.querySelector('.masthead');
      setScrolled(Boolean(title && dossier && dossier.getBoundingClientRect().bottom < masthead.getBoundingClientRect().bottom));
    }
    update();
    window.addEventListener('scroll', update, { passive: true });
    return () => window.removeEventListener('scroll', update);
  }, [title]);
  const count = status?.[domain + '_count'];
  return <header className="topbar">
    <div className="header-left">
      <span className="wordmark">Vantage</span>
      <div role="group" aria-label="Corpus" className="segmented corpus">
        <span className="corpus-thumb" aria-hidden="true" data-domain={domain} />
        {['news', 'research'].map(value => <button key={value} aria-pressed={domain === value}
          onClick={() => setDomain(value)}>{value === 'news' ? 'News' : 'Research'}</button>)}
      </div>
    </div>
    {title && <div className="dossier-readout" data-visible={scrolled} inert={!scrolled}>
      <span title={title}>{title}</span>
      <button className="quiet" onClick={() => window.scrollTo({ top: 0,
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })}>Top ↑</button>
    </div>}
    <div className="header-actions">
      <button className="quiet" onClick={newChat}>+ New</button>
      <HistoryDropdown {...history} domain={domain} />
      <button className="quiet refresh" onClick={refresh} disabled={sync.running}
        title={count == null ? 'Refresh corpus' : count.toLocaleString() + ' ' + documentLabel(domain, count) + ' · ' + relativeTime(sync.stamp || status?.last_refreshed_at)}>
        {sync.running && <span className="sync-spinner" aria-hidden="true">↻</span>}
        {sync.running ? 'Syncing' : 'Refresh'}
      </button>
      <TelemetryPopover status={status} openTrends={openTrends} busy={busy} />
    </div>
    {sync.message && <span role="status" className="sync-note">{sync.message}</span>}
  </header>;
}
import { useEffect, useState } from 'react';
