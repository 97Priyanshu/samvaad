import { describe, expect, it } from 'vitest';
import {
  calculatePercentile,
  calculateMedian,
  calculateP95,
  calculateSummaryStripMetrics,
  maskPhoneNumber,
  formatCallDuration,
  calculateCallMedianLatency,
  type CallData,
  type CallTurnData,
} from './metrics';

describe('Percentile calculations', () => {
  it('returns null for empty arrays and arrays with only null/undefined/NaN', () => {
    expect(calculatePercentile([], 50)).toBeNull();
    expect(calculatePercentile([null, undefined, NaN], 50)).toBeNull();
    expect(calculateMedian([])).toBeNull();
    expect(calculateP95([])).toBeNull();
  });

  it('handles single value array correctly', () => {
    expect(calculatePercentile([450], 0)).toBe(450);
    expect(calculatePercentile([450], 50)).toBe(450);
    expect(calculatePercentile([450], 95)).toBe(450);
    expect(calculatePercentile([450], 100)).toBe(450);
  });

  it('calculates median and p95 correctly on known sample set', () => {
    // 10 sorted values: 100, 200, 300, 400, 500, 600, 700, 800, 900, 1000
    const values = [1000, 200, 700, 100, 500, 400, 300, 800, 600, 900];
    
    // Median (50th percentile) of 10 items: index 4.5 -> avg of 500 & 600 = 550
    expect(calculateMedian(values)).toBe(550);

    // P95 of 10 items: index = 0.95 * 9 = 8.55 -> between 900 (idx 8) and 1000 (idx 9) -> 900 + 0.55 * 100 = 955
    expect(calculateP95(values)).toBe(955);
  });

  it('filters out null, undefined, and NaN gracefully', () => {
    const valuesWithNulls = [null, 100, undefined, 200, NaN, 300, null];
    // valid: [100, 200, 300] -> median is 200
    expect(calculateMedian(valuesWithNulls)).toBe(200);
  });

  it('throws an error for invalid percentile values', () => {
    expect(() => calculatePercentile([100, 200], -5)).toThrowError();
    expect(() => calculatePercentile([100, 200], 105)).toThrowError();
  });
});

describe('calculateSummaryStripMetrics', () => {
  it('handles empty call list', () => {
    const result = calculateSummaryStripMetrics([]);
    expect(result.totalCalls).toBe(0);
    expect(result.medianLatencyMs).toBeNull();
    expect(result.p95LatencyMs).toBeNull();
    expect(result.outcomeCounts).toEqual({});
  });

  it('correctly aggregates calls, outcome counts, and only agent turns latency', () => {
    const mockCalls: CallData[] = [
      {
        id: 1,
        room_name: 'call-1',
        caller_phone: '+919876543210',
        outcome: 'BOOKED',
        turns: [
          { role: 'user', text: 'Namaste', total_latency_ms: 100 }, // user turn latency ignored
          { role: 'agent', text: 'Hello', total_latency_ms: 600 },
          { role: 'agent', text: 'What slot?', total_latency_ms: 800 },
        ],
      },
      {
        id: 2,
        room_name: 'call-2',
        caller_phone: '+919876543211',
        outcome: 'BOOKED',
        turns: [
          { role: 'agent', text: 'Can I help?', total_latency_ms: 1000 },
          { role: 'agent', text: 'Bye', total_latency_ms: null }, // missing latency ignored
        ],
      },
      {
        id: 3,
        room_name: 'call-3',
        caller_phone: null,
        outcome: 'INFO',
        turns: [],
      },
    ];

    const result = calculateSummaryStripMetrics(mockCalls);
    expect(result.totalCalls).toBe(3);
    expect(result.outcomeCounts).toEqual({
      BOOKED: 2,
      INFO: 1,
    });
    // Agent latencies: [600, 800, 1000] -> median = 800
    expect(result.medianLatencyMs).toBe(800);
    expect(result.p95LatencyMs).toBe(980); // 0.95 * 2 = 1.9 -> between 800 and 1000
  });

  it('defaults blank or undefined outcomes to OTHER', () => {
    const mockCalls: CallData[] = [
      { id: 1, room_name: 'call-1', outcome: '', turns: [] },
      { id: 2, room_name: 'call-2', outcome: undefined, turns: [] },
    ];
    const result = calculateSummaryStripMetrics(mockCalls);
    expect(result.outcomeCounts).toEqual({ OTHER: 2 });
  });
});

describe('maskPhoneNumber', () => {
  it('masks caller numbers except last 4 digits', () => {
    expect(maskPhoneNumber('+919876543210')).toBe('•••••••••3210');
    expect(maskPhoneNumber('9876543210')).toBe('••••••3210');
  });

  it('handles empty, null or short numbers gracefully', () => {
    expect(maskPhoneNumber(null)).toBe('Anonymous');
    expect(maskPhoneNumber('')).toBe('Anonymous');
    expect(maskPhoneNumber('   ')).toBe('Anonymous');
    expect(maskPhoneNumber('123')).toBe('123');
  });
});

describe('formatCallDuration', () => {
  it('formats duration between start and end timestamps', () => {
    const start = '2026-11-23T10:00:00Z';
    const end = '2026-11-23T10:01:25Z';
    expect(formatCallDuration(start, end)).toBe('1m 25s');
  });

  it('formats sub-minute durations in seconds', () => {
    const start = '2026-11-23T10:00:00Z';
    const end = '2026-11-23T10:00:42Z';
    expect(formatCallDuration(start, end)).toBe('42s');
  });

  it('returns Active when ended_at is missing', () => {
    expect(formatCallDuration('2026-11-23T10:00:00Z', null)).toBe('Active');
  });

  it('returns - when start time is invalid or missing', () => {
    expect(formatCallDuration(null, null)).toBe('-');
    expect(formatCallDuration('invalid', 'invalid')).toBe('-');
  });
});

describe('calculateCallMedianLatency', () => {
  it('returns median latency for call turns', () => {
    const turns: CallTurnData[] = [
      { role: 'agent', total_latency_ms: 500 },
      { role: 'agent', total_latency_ms: 700 },
      { role: 'user', total_latency_ms: null },
    ];
    expect(calculateCallMedianLatency(turns)).toBe(600);
  });

  it('returns null if no turns have latency', () => {
    expect(calculateCallMedianLatency([])).toBeNull();
    expect(calculateCallMedianLatency(null)).toBeNull();
  });
});
