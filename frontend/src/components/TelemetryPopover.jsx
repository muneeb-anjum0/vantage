import { useEffect, useRef } from 'react';

export default function TelemetryPopover({ status, openTrends, busy }) {
  const details = useRef(null);
  useEffect(() => {
    function outside(event) {
      if (details.current && !details.current.contains(event.target)) details.current.open = false;
    }
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, []);
  const gpu = status?.gpu_worker || {};
  const metric = (value, unit) => value == null ? 'Unavailable' : Math.round(value) + unit;
  return <details ref={details} className="telemetry">
    <summary className="quiet" aria-label="GTX 1060 telemetry">GTX <span className="number">1060</span>
      <span className="gpu-live">// {busy ? 'Busy' : gpu.timestamp ? 'Live' : 'Idle'}</span>
      <span className="gpu-led" data-state={busy ? 'busy' : gpu.timestamp ? 'live' : 'idle'} aria-hidden="true" />
    </summary>
    <div className="telemetry-panel">
      <dl>
        {Object.entries({
          GPU: metric(gpu.gpu_util_pct, '%'), Temperature: metric(gpu.temp_c, ' °C'),
          VRAM: metric(gpu.vram_used_mb, ' MB'), Power: metric(gpu.power_w, ' W'),
          CPU: metric(gpu.cpu_util_pct, '%'), RAM: metric(gpu.ram_used_mb, ' MB'),
          Enriched: status?.queue?.done ?? 'Unavailable', Pending: status?.queue?.pending ?? 'Unavailable',
          Throughput: gpu.docs_per_sec == null ? 'Unavailable' : gpu.docs_per_sec.toFixed(1) + ' docs/s',
        }).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
      </dl>
      <button className="quiet" onClick={() => { details.current.open = false; openTrends(); }}>Open Live Sources &amp; Trends</button>
    </div>
  </details>;
}
