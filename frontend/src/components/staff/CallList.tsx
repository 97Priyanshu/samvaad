import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { useStaffCalls } from '../../context/useStaffCalls';
import { SummaryStrip } from './SummaryStrip';
import {
  calculateSummaryStripMetrics,
  formatCallDuration,
  maskPhoneNumber,
  calculateCallMedianLatency,
} from '../../lib/metrics';

export function CallList() {
  const { calls, isLoading, error, refreshCalls } = useStaffCalls();

  useEffect(() => {
    refreshCalls();
  }, [refreshCalls]);

  const summaryMetrics = calculateSummaryStripMetrics(calls);

  const formatStartedTime = (iso?: string | null) => {
    if (!iso) return '-';
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return '-';
      return d.toLocaleString([], {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
    } catch {
      return iso;
    }
  };

  return (
    <div className="call-list-container">
      <div className="call-list-header">
        <div>
          <h2 className="section-title">Call Logs &amp; Metrics</h2>
          <p className="section-subtitle">Real-time receptionist calls, turns, and latency metrics</p>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => refreshCalls()}
          disabled={isLoading}
          aria-label="Refresh call logs"
        >
          {isLoading ? <span className="spinner-small" /> : '↻ Refresh'}
        </button>
      </div>

      {/* Summary Strip */}
      <SummaryStrip metrics={summaryMetrics} />

      {/* Error State */}
      {error && (
        <div className="alert-banner alert-error" role="alert">
          <span className="alert-icon">⚠️</span>
          <div className="alert-content">
            <strong>Error loading calls:</strong> {error}
            <button
              type="button"
              className="btn-retry"
              onClick={() => refreshCalls()}
            >
              Retry
            </button>
          </div>
        </div>
      )}

      {/* Loading State */}
      {isLoading && calls.length === 0 && (
        <div className="staff-loading-card">
          <span className="spinner" />
          <p>Loading calls and latency data...</p>
        </div>
      )}

      {/* Empty State */}
      {!isLoading && !error && calls.length === 0 && (
        <div className="staff-empty-card">
          <span className="empty-icon" aria-hidden="true">📞</span>
          <h3>No Calls Recorded Yet</h3>
          <p>
            When callers interact with Samvaad via voice or chat, their sessions,
            transcripts, and latency benchmarks will appear here.
          </p>
          <Link to="/" className="btn btn-primary btn-sm">
            Launch Voice Receptionist
          </Link>
        </div>
      )}

      {/* Table State */}
      {calls.length > 0 && (
        <div className="table-responsive-wrapper">
          <table className="staff-table" aria-label="Recorded Calls Table">
            <thead>
              <tr>
                <th scope="col">Started</th>
                <th scope="col">Duration</th>
                <th scope="col">Outcome</th>
                <th scope="col">Caller Phone</th>
                <th scope="col" className="text-center">Turns</th>
                <th scope="col" className="text-right">Median Latency</th>
                <th scope="col" className="text-center">Action</th>
              </tr>
            </thead>
            <tbody>
              {calls.map((call) => {
                const duration = formatCallDuration(call.started_at, call.ended_at);
                const maskedPhone = maskPhoneNumber(call.caller_phone);
                const turnCount = Array.isArray(call.turns) ? call.turns.length : 0;
                const medianLatency = calculateCallMedianLatency(call.turns);
                const outcomeStr = call.outcome || 'OTHER';

                return (
                  <tr key={call.id} className="table-row">
                    <td className="cell-started">
                      <span className="time-primary">{formatStartedTime(call.started_at)}</span>
                      <span className="room-secondary">{call.room_name}</span>
                    </td>
                    <td className="cell-duration">{duration}</td>
                    <td className="cell-outcome">
                      <span className={`outcome-chip outcome-${outcomeStr.toLowerCase()}`}>
                        {outcomeStr}
                      </span>
                    </td>
                    <td className="cell-phone">
                      <code>{maskedPhone}</code>
                    </td>
                    <td className="cell-turns text-center">{turnCount}</td>
                    <td className="cell-latency text-right">
                      {medianLatency != null ? `${medianLatency} ms` : '-'}
                    </td>
                    <td className="cell-action text-center">
                      <Link
                        to={`/staff/calls/${call.id}`}
                        className="btn-link-action"
                        aria-label={`View call details for room ${call.room_name}`}
                      >
                        Inspect →
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
