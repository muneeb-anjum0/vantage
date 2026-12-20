import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { relativeTime, request } from '../api.js';

const ThreadRow = memo(function ThreadRow({ row, active, onSelect, mutate }) {
  const [title, setTitle] = useState(null);
  const turns = Math.ceil((row.message_count || 0) / 2);
  return <li className="history-row" data-active={active}>
    {title !== null ? <form className="history-rename" onSubmit={async event => {
      event.preventDefault();
      if (title.trim() && await mutate(row, { title: title.trim() })) setTitle(null);
    }}>
      <input autoFocus aria-label="Conversation title" maxLength={160} value={title}
        onChange={event => setTitle(event.target.value)} />
      <button className="quiet">Save</button>
    </form> : <button type="button" className="history-open" onClick={() => onSelect(row.id)}
      aria-current={active ? 'true' : undefined}>
      <strong title={row.title}>{row.title}</strong>
      <small>{relativeTime(row.updated_at)} · {turns} {turns === 1 ? 'turn' : 'turns'}</small>
    </button>}
    <div className="history-actions" role="group" aria-label={'Actions for ' + row.title}>
      <button type="button" className="quiet" onClick={() => mutate(row, { pinned: !row.pinned })}>
        {row.pinned ? 'Unpin' : 'Pin'}
      </button>
      <button type="button" className="quiet" onClick={() => setTitle(row.title)}>Rename</button>
      <button type="button" className="quiet" onClick={() => {
        if (window.confirm('Delete this conversation?')) mutate(row, undefined, 'DELETE');
      }}>Delete</button>
    </div>
  </li>;
});

function HistoryPanel({ domain, active, onSelect, onDelete, close }) {
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('All');
  const [items, setItems] = useState(null);
  const [count, setCount] = useState(null);
  const [notice, setNotice] = useState('');
  const [revision, setRevision] = useState(0);
  const callbacks = useRef({});
  callbacks.current = { onSelect, onDelete };
  const select = useCallback(id => callbacks.current.onSelect(id), []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const data = await request('/api/threads?domain=' + domain + '&q=' + encodeURIComponent(query),
          { signal: controller.signal });
        if (controller.signal.aborted) return;
        setItems(data);
        if (!query.trim()) setCount(data.length);
        setNotice('');
      } catch {
        if (!controller.signal.aborted) setNotice('Could not load history.');
      }
    }, query ? 120 : 0);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query, revision, domain]);

  const mutate = useCallback(async (item, body, method = 'PATCH') => {
    try {
      await request('/api/threads/' + item.id, { method, body });
      if (method === 'DELETE') {
        setItems(rows => rows?.filter(row => row.id !== item.id));
        setCount(value => value === null ? null : Math.max(0, value - 1));
        callbacks.current.onDelete(item.id);
      }
      setRevision(value => value + 1);
      return true;
    } catch {
      setNotice('Could not update the conversation.');
      return false;
    }
  }, []);

  const rows = (items || []).filter(row => filter === 'All' || (filter === 'Pinned' ? row.pinned : row.last_mode === 'summary'));
  const groups = [['Pinned', rows.filter(row => row.pinned)], ['Recent', rows.filter(row => !row.pinned)]];
  const message = notice || (items === null ? 'Loading history...' : rows.length ? ''
    : (query || filter !== 'All') ? 'No matching dossiers' : 'No saved dossiers yet');

  return <section id="history-dropdown" className="history-panel" aria-labelledby="history-title" role="region">
    <div className="history-heading">
      <h2 id="history-title">{domain === 'research' ? 'Research History' : 'News History'}</h2>
      {count !== null && <span className="history-count" aria-label={count + ' saved dossiers'}>{count}</span>}
      <button type="button" className="quiet" onClick={close} aria-label="Close history">Close</button>
    </div>
    <input className="history-search" type="search" aria-label="Search conversations" placeholder="Find a conversation"
      maxLength={1000} value={query} onChange={event => setQuery(event.target.value)} />
    <div className="history-filters" role="group" aria-label="Filter history">
      {['All', 'Pinned', 'AI Summary'].map(value =>
        <button type="button" className="quiet" key={value} aria-pressed={filter === value}
          onClick={() => setFilter(value)}>{value}</button>)}
    </div>
    {groups.filter(([, list]) => list.length).map(([name, list]) => <section key={name} className="history-group">
      <h3>{name}</h3>
      <ul>{list.map(row => <ThreadRow key={row.id} row={row} active={active === row.id}
        onSelect={select} mutate={mutate} />)}</ul>
    </section>)}
    {message && <p className="history-status" role="status">{message}</p>}
  </section>;
}

export default function HistoryDropdown({ open, toggle, close, domain, active, onSelect, onDelete }) {
  const anchor = useRef(null);
  const trigger = useRef(null);

  function dismissAndFocus() {
    close();
    trigger.current?.focus({ preventScroll: true });
  }

  useLayoutEffect(() => {
    if (!open) return;
    const wrapper = anchor.current;
    const button = trigger.current;
    function align() {
      wrapper.style.setProperty('--history-popover-top', (button.getBoundingClientRect().bottom + 8) + 'px');
    }
    align();
    button.focus({ preventScroll: true });
    window.addEventListener('resize', align);
    return () => window.removeEventListener('resize', align);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function outside(event) {
      if (!anchor.current?.contains(event.target)) close();
    }
    function escape(event) {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        event.preventDefault();
        close();
        trigger.current?.focus({ preventScroll: true });
      }
    }
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('keydown', escape);
    };
  }, [open, close]);

  return <div className="history-anchor" ref={anchor}>
    <button type="button" className="quiet history-trigger" ref={trigger} onClick={toggle}
      aria-label="History" aria-expanded={open} aria-controls={open ? 'history-dropdown' : undefined}>History</button>
    {open && <HistoryPanel key={domain} {...{ domain, active, onSelect, onDelete }} close={dismissAndFocus} />}
  </div>;
}
