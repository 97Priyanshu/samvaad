/**
 * Metrics and statistics helpers for Samvaad staff analytics.
 */

/**
 * Calculates a percentile (0 to 100) from a list of numbers using linear interpolation.
 * Filters out null, undefined, and NaN values.
 * Returns null if the filtered array is empty.
 */
export function calculatePercentile(
  values: (number | null | undefined)[],
  p: number
): number | null {
  if (p < 0 || p > 100) {
    throw new Error(`Percentile must be between 0 and 100, received ${p}`);
  }

  const validNumbers = values.filter(
    (v): v is number => typeof v === 'number' && !Number.isNaN(v)
  );

  if (validNumbers.length === 0) {
    return null;
  }

  const sorted = [...validNumbers].sort((a, b) => a - b);
  if (sorted.length === 1) {
    return sorted[0];
  }

  const index = (p / 100) * (sorted.length - 1);
  const lower = Math.floor(index);
  const upper = Math.ceil(index);

  if (lower === upper) {
    return sorted[lower];
  }

  const weight = index - lower;
  return Math.round(sorted[lower] * (1 - weight) + sorted[upper] * weight);
}

/**
 * Calculates the median (50th percentile) of a numeric list.
 */
export function calculateMedian(values: (number | null | undefined)[]): number | null {
  return calculatePercentile(values, 50);
}

/**
 * Calculates the 95th percentile of a numeric list.
 */
export function calculateP95(values: (number | null | undefined)[]): number | null {
  return calculatePercentile(values, 95);
}

export interface CallTurnData {
  id?: number;
  role: 'user' | 'agent' | string;
  text?: string;
  created_at?: string;
  stt_ms?: number | null;
  llm_ttft_ms?: number | null;
  tts_ttfb_ms?: number | null;
  total_latency_ms?: number | null;
}

export interface CallData {
  id: number;
  room_name: string;
  caller_phone?: string | null;
  started_at?: string | null;
  ended_at?: string | null;
  summary?: string | null;
  outcome?: string | null;
  sentiment?: string | null;
  turns: CallTurnData[];
}

export interface SummaryStripMetrics {
  totalCalls: number;
  medianLatencyMs: number | null;
  p95LatencyMs: number | null;
  outcomeCounts: Record<string, number>;
}

/**
 * Computes high-level summary metrics across a collection of calls:
 * - Total calls count
 * - Median & P95 total latency across all agent turns with recorded latency
 * - Breakdown count of calls by outcome
 */
export function calculateSummaryStripMetrics(calls: CallData[]): SummaryStripMetrics {
  const outcomeCounts: Record<string, number> = {};
  const agentLatencies: number[] = [];

  for (const call of calls) {
    // Tally outcome
    const outcome = call.outcome ? call.outcome.trim() : 'OTHER';
    outcomeCounts[outcome] = (outcomeCounts[outcome] || 0) + 1;

    // Collect agent turn latencies
    if (Array.isArray(call.turns)) {
      for (const turn of call.turns) {
        if (
          turn.role === 'agent' &&
          typeof turn.total_latency_ms === 'number' &&
          !Number.isNaN(turn.total_latency_ms)
        ) {
          agentLatencies.push(turn.total_latency_ms);
        }
      }
    }
  }

  return {
    totalCalls: calls.length,
    medianLatencyMs: calculateMedian(agentLatencies),
    p95LatencyMs: calculateP95(agentLatencies),
    outcomeCounts,
  };
}

/**
 * Masks a caller phone number, preserving only the last 4 digits.
 * e.g., "+919876543210" -> "•••••••3210" or "9876543210" -> "••••••3210".
 */
export function maskPhoneNumber(phone?: string | null): string {
  if (!phone || !phone.trim()) {
    return 'Anonymous';
  }
  const trimmed = phone.trim();
  // Strip non-digits to find the last 4 digits
  const digitsOnly = trimmed.replace(/\D/g, '');
  if (digitsOnly.length <= 4) {
    return trimmed;
  }

  const last4 = digitsOnly.slice(-4);
  const maskedPrefix = '•'.repeat(Math.max(4, trimmed.length - 4));
  return `${maskedPrefix}${last4}`;
}

/**
 * Calculates human-readable call duration between two ISO timestamp strings.
 * e.g., "1m 24s", "45s", or "-" if not available.
 */
export function formatCallDuration(startedAt?: string | null, endedAt?: string | null): string {
  if (!startedAt) return '-';
  if (!endedAt) return 'Active';

  const start = new Date(startedAt).getTime();
  const end = new Date(endedAt).getTime();

  if (Number.isNaN(start) || Number.isNaN(end) || end < start) {
    return '-';
  }

  const diffSec = Math.round((end - start) / 1000);
  const minutes = Math.floor(diffSec / 60);
  const seconds = diffSec % 60;

  if (minutes === 0) {
    return `${seconds}s`;
  }
  return `${minutes}m ${seconds}s`;
}

/**
 * Calculates median total latency for a single call across its turns with latency.
 */
export function calculateCallMedianLatency(turns?: CallTurnData[] | null): number | null {
  if (!turns || !Array.isArray(turns)) return null;
  const latencies = turns
    .map((t) => t.total_latency_ms)
    .filter((v): v is number => typeof v === 'number' && !Number.isNaN(v));
  return calculateMedian(latencies);
}
