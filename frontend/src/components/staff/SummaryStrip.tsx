import type { SummaryStripMetrics } from '../../lib/metrics';

interface SummaryStripProps {
  metrics: SummaryStripMetrics;
}

export function SummaryStrip({ metrics }: SummaryStripProps) {
  const outcomes = Object.entries(metrics.outcomeCounts);

  return (
    <section className="summary-strip" aria-label="Call Metrics Overview">
      <div className="summary-card">
        <span className="summary-label">Total Calls</span>
        <span className="summary-value">{metrics.totalCalls}</span>
      </div>

      <div className="summary-card">
        <span className="summary-label">Median Latency</span>
        <span className="summary-value">
          {metrics.medianLatencyMs != null ? `${metrics.medianLatencyMs} ms` : '-'}
        </span>
        <span className="summary-sub">Agent turns</span>
      </div>

      <div className="summary-card">
        <span className="summary-label">P95 Latency</span>
        <span className="summary-value">
          {metrics.p95LatencyMs != null ? `${metrics.p95LatencyMs} ms` : '-'}
        </span>
        <span className="summary-sub">Agent turns</span>
      </div>

      <div className="summary-card summary-card-outcomes">
        <span className="summary-label">Outcomes</span>
        <div className="outcome-badges-list">
          {outcomes.length === 0 ? (
            <span className="outcome-badge-empty">None recorded</span>
          ) : (
            outcomes.map(([outcome, count]) => (
              <span key={outcome} className={`outcome-chip outcome-${outcome.toLowerCase()}`}>
                <span className="outcome-name">{outcome}:</span>
                <span className="outcome-count">{count}</span>
              </span>
            ))
          )}
        </div>
      </div>

      <div className="summary-strip-note">
        <span className="note-icon" aria-hidden="true">ℹ️</span>
        <span>Note: STT latency is not recorded yet.</span>
      </div>
    </section>
  );
}
