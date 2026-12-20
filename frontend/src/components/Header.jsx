import { documentLabel, relativeTime } from '../api.js';
import HistoryDropdown from './HistoryDropdown.jsx';
import TelemetryPopover from './TelemetryPopover.jsx';

export default function Header({ domain, setDomain, status, sync, refresh, history, newChat, openTrends }) {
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
    <div className="header-actions">
      <button className="quiet" onClick={newChat}>+ New</button>
      <HistoryDropdown {...history} domain={domain} />
      <button className="quiet refresh" onClick={refresh} disabled={sync.running}
        title={count == null ? 'Refresh corpus' : count.toLocaleString() + ' ' + documentLabel(domain, count) + ' · ' + relativeTime(sync.stamp || status?.last_refreshed_at)}>
        {sync.running ? 'Syncing' : 'Refresh'}
      </button>
      <TelemetryPopover status={status} openTrends={openTrends} />
    </div>
    {sync.message && <span role="status" className="sync-note">{sync.message}</span>}
  </header>;
}
