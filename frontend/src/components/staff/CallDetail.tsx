import { useEffect, useRef } from 'react';
import { useParams, Link } from 'react-router-dom';
import { useStaffCalls } from '../../context/useStaffCalls';
import {
  formatCallDuration,
  maskPhoneNumber,
  type CallData,
  type CallTurnData,
} from '../../lib/metrics';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from 'recharts';

export function CallDetail() {
  const { id } = useParams<{ id: string }>();
  const { isLoading, error, refreshCalls, getCallById } = useStaffCalls();
  const hasFetchedRef = useRef(false);

  // If call not found in memory on direct page load, refresh calls once
  useEffect(() => {
    if (!id) return;
    const existing = getCallById(id);
    if (!existing && !hasFetchedRef.current && !isLoading) {
      hasFetchedRef.current = true;
      refreshCalls();
    }
  }, [id, getCallById, isLoading, refreshCalls]);

  const call: CallData | undefined = id ? getCallById(id) : undefined;

  if (isLoading && !call) {
    return (
      <div className="staff-loading-card">
        <span className="spinner" />
        <p>Loading call details...</p>
      </div>
    );
  }

  if (!call) {
    return (
      <div className="staff-empty-card">
        <span className="empty-icon" aria-hidden="true">🔍</span>
        <h3>Call Not Found</h3>
        <p>Could not locate recorded call #{id}. It may have been removed or never synced.</p>
        {error && <p className="text-danger">{error}</p>}
        <Link to="/staff/calls" className="btn btn-secondary btn-sm">
          ← Back to Call List
        </Link>
      </div>
    );
  }

  // Prepare chart data for agent turns with latency metrics
  const agentTurnsWithLatency = (call.turns || [])
    .filter((t: CallTurnData) => t.role === 'agent')
    .map((turn: CallTurnData, index: number) => ({
      turnName: `Turn ${index + 1}`,
      turnNumber: index + 1,
      total_latency_ms: turn.total_latency_ms ?? 0,
      stt_ms: turn.stt_ms ?? 0,
      llm_ttft_ms: turn.llm_ttft_ms ?? 0,
      tts_ttfb_ms: turn.tts_ttfb_ms ?? 0,
      textSnippet: turn.text ? (turn.text.length > 40 ? `${turn.text.slice(0, 40)}...` : turn.text) : '',
    }));

  const hasLatencyData = agentTurnsWithLatency.some((t) => t.total_latency_ms > 0);

  return (
    <div className="call-detail-wrapper">
      {/* Back Link & Header */}
      <div className="detail-top-nav">
        <Link to="/staff/calls" className="btn-back">
          ← Back to Call List
        </Link>
      </div>

      <header className="detail-header-card">
        <div className="detail-title-row">
          <div>
            <span className="room-id-chip">Call #{call.id}</span>
            <h2 className="detail-title">{call.room_name}</h2>
          </div>
          <div className="detail-badges">
            <span className={`outcome-chip outcome-${(call.outcome || 'OTHER').toLowerCase()}`}>
              {call.outcome || 'OTHER'}
            </span>
            {call.sentiment && (
              <span className="sentiment-chip">
                Sentiment: {call.sentiment}
              </span>
            )}
          </div>
        </div>

        <div className="detail-meta-grid">
          <div className="meta-item">
            <span className="meta-label">Caller Phone</span>
            <span className="meta-value"><code>{maskPhoneNumber(call.caller_phone)}</code></span>
          </div>
          <div className="meta-item">
            <span className="meta-label">Duration</span>
            <span className="meta-value">{formatCallDuration(call.started_at, call.ended_at)}</span>
          </div>
          <div className="meta-item">
            <span className="meta-label">Started At</span>
            <span className="meta-value">
              {call.started_at ? new Date(call.started_at).toLocaleString() : '-'}
            </span>
          </div>
          <div className="meta-item">
            <span className="meta-label">Total Turns</span>
            <span className="meta-value">{call.turns?.length || 0}</span>
          </div>
        </div>
      </header>

      {/* Summary Section */}
      <section className="detail-section" aria-label="Staff Summary">
        <h3 className="section-heading">Call Summary</h3>
        <div className="summary-box">
          {call.summary && call.summary.trim() ? (
            <p className="summary-text">{call.summary}</p>
          ) : (
            <p className="summary-placeholder">
              <em>No staff summary was generated for this session.</em>
            </p>
          )}
        </div>
      </section>

      {/* Latency Bar Chart Section */}
      <section className="detail-section" aria-label="Agent Turn Latency Chart">
        <div className="section-header-row">
          <h3 className="section-heading">Agent Turn Latency (ms)</h3>
          <span className="chart-info-note">Total response latency per receptionist turn</span>
        </div>

        <div className="chart-card">
          {hasLatencyData ? (
            <div className="chart-wrapper">
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={agentTurnsWithLatency} margin={{ top: 20, right: 20, left: 0, bottom: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243247" vertical={false} />
                  <XAxis dataKey="turnName" stroke="#94a3b8" tick={{ fontSize: 12 }} />
                  <YAxis unit="ms" stroke="#94a3b8" tick={{ fontSize: 12 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      borderColor: '#38bdf8',
                      borderRadius: 8,
                      color: '#f8fafc',
                      fontSize: 13,
                    }}
                    formatter={(value: any, name: any) => [`${value} ms`, name]}
                    labelFormatter={(label: any) => `${label}`}
                  />
                  <Bar
                    dataKey="total_latency_ms"
                    name="Total Latency"
                    fill="#38bdf8"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="chart-placeholder">
              <p>No turn latency telemetry recorded for this call.</p>
              <em>(Latency metrics are recorded when speech events report STT, LLM TTFT, or TTS TTFB).</em>
            </div>
          )}
        </div>
      </section>

      {/* Transcript with Latency Breakdown */}
      <section className="detail-section" aria-label="Call Transcript and Turn Latencies">
        <h3 className="section-heading">
          Transcript &amp; Turn Latencies ({call.turns?.length || 0})
        </h3>

        {!call.turns || call.turns.length === 0 ? (
          <div className="transcript-empty">
            <p>No turns recorded for this call.</p>
          </div>
        ) : (
          <div className="detail-turns-list">
            {call.turns.map((turn: CallTurnData, idx: number) => {
              const isAgent = turn.role === 'agent';
              return (
                <div
                  key={turn.id || idx}
                  className={`turn-card ${isAgent ? 'turn-agent' : 'turn-user'}`}
                >
                  <div className="turn-header">
                    <span className="turn-author">
                      {isAgent ? '🩺 Samvaad (Agent)' : '👤 Caller / User'}
                    </span>
                  </div>

                  <div className="turn-text">{turn.text || <em>[No speech or text content]</em>}</div>

                  {/* Latency Values Strip */}
                  <div className="turn-latency-metrics">
                    <span className="latency-chip" title="Speech to Text Latency">
                      <span className="latency-label">STT:</span>
                      <span className="latency-val">
                        {turn.stt_ms != null ? `${turn.stt_ms} ms` : '-'}
                      </span>
                    </span>
                    <span className="latency-chip" title="LLM Time to First Token">
                      <span className="latency-label">LLM TTFT:</span>
                      <span className="latency-val">
                        {turn.llm_ttft_ms != null ? `${turn.llm_ttft_ms} ms` : '-'}
                      </span>
                    </span>
                    <span className="latency-chip" title="Text to Speech Time to First Byte">
                      <span className="latency-label">TTS TTFB:</span>
                      <span className="latency-val">
                        {turn.tts_ttfb_ms != null ? `${turn.tts_ttfb_ms} ms` : '-'}
                      </span>
                    </span>
                    <span className="latency-chip latency-chip-total" title="Total Turn Latency">
                      <span className="latency-label">Total:</span>
                      <span className="latency-val">
                        {turn.total_latency_ms != null ? `${turn.total_latency_ms} ms` : '-'}
                      </span>
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
