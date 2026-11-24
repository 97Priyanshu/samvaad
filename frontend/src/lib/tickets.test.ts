import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  isUrgentTicket,
  isOpenUrgentTicket,
  sortTickets,
  filterTickets,
  filterAndSortTickets,
  formatTicketCategory,
  formatTicketPriority,
  formatTicketStatus,
  formatTicketDate,
  fetchStaffTickets,
  updateStaffTicket,
  type TicketData,
} from './tickets';
import { setStaffToken, clearStaffToken } from './staffAuth';

describe('isUrgentTicket', () => {
  it('identifies URGENT priority as urgent', () => {
    const ticket: TicketData = {
      id: 1,
      reason: 'Urgent assistance needed',
      category: 'HUMAN_REQUESTED',
      priority: 'URGENT',
      status: 'OPEN',
      created_at: '2026-03-01T10:00:00Z',
    };
    expect(isUrgentTicket(ticket)).toBe(true);
  });

  it('identifies EMERGENCY category as urgent regardless of priority', () => {
    const ticket: TicketData = {
      id: 2,
      reason: 'Chest pain reported',
      category: 'EMERGENCY',
      priority: 'NORMAL',
      status: 'OPEN',
      created_at: '2026-03-01T10:00:00Z',
    };
    expect(isUrgentTicket(ticket)).toBe(true);
  });

  it('returns false for normal priority non-emergency tickets', () => {
    const ticket: TicketData = {
      id: 3,
      reason: 'General inquiry',
      category: 'HUMAN_REQUESTED',
      priority: 'NORMAL',
      status: 'OPEN',
      created_at: '2026-03-01T10:00:00Z',
    };
    expect(isUrgentTicket(ticket)).toBe(false);
  });
});

describe('isOpenUrgentTicket', () => {
  it('returns true when status is OPEN and priority is URGENT', () => {
    const ticket: TicketData = {
      id: 1,
      reason: 'Doctor needed ASAP',
      category: 'HUMAN_REQUESTED',
      priority: 'URGENT',
      status: 'OPEN',
      created_at: '2026-03-01T10:00:00Z',
    };
    expect(isOpenUrgentTicket(ticket)).toBe(true);
  });

  it('returns true when status is OPEN and category is EMERGENCY', () => {
    const ticket: TicketData = {
      id: 2,
      reason: 'Bleeding heavily',
      category: 'EMERGENCY',
      priority: 'LOW',
      status: 'OPEN',
      created_at: '2026-03-01T10:00:00Z',
    };
    expect(isOpenUrgentTicket(ticket)).toBe(true);
  });

  it('returns false when status is CLOSED even if priority is URGENT', () => {
    const ticket: TicketData = {
      id: 3,
      reason: 'Resolved issue',
      category: 'EMERGENCY',
      priority: 'URGENT',
      status: 'CLOSED',
      created_at: '2026-03-01T10:00:00Z',
    };
    expect(isOpenUrgentTicket(ticket)).toBe(false);
  });

  it('returns false when status is IN_PROGRESS even if priority is URGENT', () => {
    const ticket: TicketData = {
      id: 4,
      reason: 'Being handled',
      category: 'EMERGENCY',
      priority: 'URGENT',
      status: 'IN_PROGRESS',
      created_at: '2026-03-01T10:00:00Z',
    };
    expect(isOpenUrgentTicket(ticket)).toBe(false);
  });

  it('returns false when status is OPEN but priority is NORMAL', () => {
    const ticket: TicketData = {
      id: 5,
      reason: 'Regular callback',
      category: 'HUMAN_REQUESTED',
      priority: 'NORMAL',
      status: 'OPEN',
      created_at: '2026-03-01T10:00:00Z',
    };
    expect(isOpenUrgentTicket(ticket)).toBe(false);
  });
});

describe('sortTickets', () => {
  const sampleTickets: TicketData[] = [
    {
      id: 1,
      reason: 'Routine question',
      category: 'OTHER',
      priority: 'LOW',
      status: 'OPEN',
      created_at: '2026-03-01T09:00:00Z',
    },
    {
      id: 2,
      reason: 'Urgent open ticket',
      category: 'HUMAN_REQUESTED',
      priority: 'URGENT',
      status: 'OPEN',
      created_at: '2026-03-01T08:00:00Z', // older than #1, but open urgent
    },
    {
      id: 3,
      reason: 'Emergency open ticket, newest',
      category: 'EMERGENCY',
      priority: 'URGENT',
      status: 'OPEN',
      created_at: '2026-03-01T11:00:00Z', // newest open urgent
    },
    {
      id: 4,
      reason: 'Closed urgent ticket',
      category: 'EMERGENCY',
      priority: 'URGENT',
      status: 'CLOSED',
      created_at: '2026-03-01T12:00:00Z', // newest overall, but closed
    },
    {
      id: 5,
      reason: 'Newest normal question',
      category: 'OTHER',
      priority: 'NORMAL',
      status: 'OPEN',
      created_at: '2026-03-01T10:30:00Z',
    },
  ];

  it('sorts open urgent tickets first, then newest among all remaining tickets', () => {
    const sorted = sortTickets(sampleTickets);
    const sortedIds = sorted.map((t) => t.id);

    // Open urgent tickets are #3 (11:00) and #2 (08:00). #3 is newer, so #3 then #2.
    // Non-open-urgent tickets are #4 (12:00), #5 (10:30), and #1 (09:00). Sorted by newest: #4, #5, #1.
    expect(sortedIds).toEqual([3, 2, 4, 5, 1]);
  });

  it('does not mutate original array', () => {
    const original = [...sampleTickets];
    sortTickets(original);
    expect(original.map((t) => t.id)).toEqual([1, 2, 3, 4, 5]);
  });

  it('handles empty ticket list', () => {
    expect(sortTickets([])).toEqual([]);
  });

  it('handles tickets with missing or invalid created_at dates gracefully', () => {
    const ticketsWithBadDates: TicketData[] = [
      {
        id: 1,
        reason: 'Missing date',
        category: 'OTHER',
        priority: 'NORMAL',
        status: 'OPEN',
        created_at: '',
      },
      {
        id: 2,
        reason: 'Open urgent with bad date',
        category: 'EMERGENCY',
        priority: 'URGENT',
        status: 'OPEN',
        created_at: 'invalid-date',
      },
      {
        id: 3,
        reason: 'Valid date normal',
        category: 'OTHER',
        priority: 'NORMAL',
        status: 'OPEN',
        created_at: '2026-03-01T10:00:00Z',
      },
    ];

    const sorted = sortTickets(ticketsWithBadDates);
    // Open urgent #2 should still be first
    expect(sorted[0].id).toBe(2);
    // #3 has valid date > #1
    expect(sorted[1].id).toBe(3);
    expect(sorted[2].id).toBe(1);
  });
});

describe('filterTickets', () => {
  const sampleTickets: TicketData[] = [
    {
      id: 1,
      reason: 'Open urgent',
      category: 'EMERGENCY',
      priority: 'URGENT',
      status: 'OPEN',
      created_at: '2026-03-01T10:00:00Z',
    },
    {
      id: 2,
      reason: 'In progress normal',
      category: 'HUMAN_REQUESTED',
      priority: 'NORMAL',
      status: 'IN_PROGRESS',
      created_at: '2026-03-01T11:00:00Z',
    },
    {
      id: 3,
      reason: 'Closed low priority',
      category: 'OTHER',
      priority: 'LOW',
      status: 'CLOSED',
      created_at: '2026-03-01T12:00:00Z',
    },
    {
      id: 4,
      reason: 'Open normal',
      category: 'COMPLAINT',
      priority: 'NORMAL',
      status: 'OPEN',
      created_at: '2026-03-01T13:00:00Z',
    },
  ];

  it('filters by status correctly', () => {
    expect(filterTickets(sampleTickets, { status: 'OPEN' }).map((t) => t.id)).toEqual([1, 4]);
    expect(filterTickets(sampleTickets, { status: 'IN_PROGRESS' }).map((t) => t.id)).toEqual([2]);
    expect(filterTickets(sampleTickets, { status: 'CLOSED' }).map((t) => t.id)).toEqual([3]);
    expect(filterTickets(sampleTickets, { status: 'ALL' }).map((t) => t.id)).toEqual([1, 2, 3, 4]);
  });

  it('filters by priority correctly', () => {
    expect(filterTickets(sampleTickets, { priority: 'URGENT' }).map((t) => t.id)).toEqual([1]);
    expect(filterTickets(sampleTickets, { priority: 'NORMAL' }).map((t) => t.id)).toEqual([2, 4]);
    expect(filterTickets(sampleTickets, { priority: 'LOW' }).map((t) => t.id)).toEqual([3]);
    expect(filterTickets(sampleTickets, { priority: 'ALL' }).map((t) => t.id)).toEqual([1, 2, 3, 4]);
  });

  it('filters by both status and priority simultaneously', () => {
    expect(
      filterTickets(sampleTickets, { status: 'OPEN', priority: 'NORMAL' }).map((t) => t.id)
    ).toEqual([4]);
    expect(
      filterTickets(sampleTickets, { status: 'IN_PROGRESS', priority: 'URGENT' }).map((t) => t.id)
    ).toEqual([]);
  });
});

describe('filterAndSortTickets', () => {
  const sampleTickets: TicketData[] = [
    {
      id: 1,
      reason: 'Older open urgent',
      category: 'HUMAN_REQUESTED',
      priority: 'URGENT',
      status: 'OPEN',
      created_at: '2026-03-01T08:00:00Z',
    },
    {
      id: 2,
      reason: 'Newer open normal',
      category: 'OTHER',
      priority: 'NORMAL',
      status: 'OPEN',
      created_at: '2026-03-01T10:00:00Z',
    },
    {
      id: 3,
      reason: 'Newest open urgent',
      category: 'EMERGENCY',
      priority: 'URGENT',
      status: 'OPEN',
      created_at: '2026-03-01T12:00:00Z',
    },
    {
      id: 4,
      reason: 'Closed ticket',
      category: 'OTHER',
      priority: 'LOW',
      status: 'CLOSED',
      created_at: '2026-03-01T14:00:00Z',
    },
  ];

  it('filters for OPEN tickets and sorts open urgent first, then newest', () => {
    const result = filterAndSortTickets(sampleTickets, { status: 'OPEN' });
    expect(result.map((t) => t.id)).toEqual([3, 1, 2]);
  });
});

describe('formatting helpers', () => {
  it('formats categories accurately', () => {
    expect(formatTicketCategory('HUMAN_REQUESTED')).toBe('Human Requested');
    expect(formatTicketCategory('EMERGENCY')).toBe('Emergency');
    expect(formatTicketCategory('COMPLAINT')).toBe('Complaint');
    expect(formatTicketCategory('UNANSWERED')).toBe('Unanswered');
    expect(formatTicketCategory('OTHER')).toBe('Other');
    expect(formatTicketCategory('CUSTOM_VAL')).toBe('CUSTOM_VAL');
    expect(formatTicketCategory(undefined)).toBe('Other');
  });

  it('formats priorities accurately', () => {
    expect(formatTicketPriority('URGENT')).toBe('Urgent');
    expect(formatTicketPriority('NORMAL')).toBe('Normal');
    expect(formatTicketPriority('LOW')).toBe('Low');
    expect(formatTicketPriority(undefined)).toBe('Normal');
  });

  it('formats statuses accurately', () => {
    expect(formatTicketStatus('OPEN')).toBe('Open');
    expect(formatTicketStatus('IN_PROGRESS')).toBe('In Progress');
    expect(formatTicketStatus('CLOSED')).toBe('Closed');
    expect(formatTicketStatus(undefined)).toBe('Open');
  });

  it('formats dates without crashing on null or invalid dates', () => {
    expect(formatTicketDate(null)).toBe('-');
    expect(formatTicketDate(undefined)).toBe('-');
    expect(formatTicketDate('invalid')).toBe('-');
    expect(formatTicketDate('2026-03-01T12:00:00Z')).toBeTruthy();
  });
});

describe('fetchStaffTickets and updateStaffTicket API', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    clearStaffToken();
  });

  it('fetchStaffTickets calls GET /api/tickets/ and parses response', async () => {
    setStaffToken('test-token');
    const mockTickets: TicketData[] = [
      {
        id: 10,
        reason: 'Emergency inquiry',
        category: 'EMERGENCY',
        priority: 'URGENT',
        status: 'OPEN',
        created_at: '2026-03-01T10:00:00Z',
      },
    ];

    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => mockTickets,
    });
    vi.stubGlobal('fetch', mockFetch);

    const result = await fetchStaffTickets();
    expect(result).toEqual(mockTickets);
    expect(mockFetch).toHaveBeenCalledWith(
      '/api/tickets/',
      expect.objectContaining({
        headers: expect.any(Headers),
      })
    );
  });

  it('fetchStaffTickets throws descriptive error on HTTP failure', async () => {
    setStaffToken('test-token');
    const mockFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
    });
    vi.stubGlobal('fetch', mockFetch);

    await expect(fetchStaffTickets()).rejects.toThrow('Failed to load tickets (HTTP 500)');
  });

  it('updateStaffTicket sends PATCH request with status and staff_notes', async () => {
    setStaffToken('test-token');
    const updatedTicket: TicketData = {
      id: 5,
      reason: 'General inquiry',
      category: 'OTHER',
      priority: 'NORMAL',
      status: 'IN_PROGRESS',
      staff_notes: 'Spoke with patient, doctor informed.',
      created_at: '2026-03-01T10:00:00Z',
    };

    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => updatedTicket,
    });
    vi.stubGlobal('fetch', mockFetch);

    const result = await updateStaffTicket(5, {
      status: 'IN_PROGRESS',
      staff_notes: 'Spoke with patient, doctor informed.',
    });

    expect(result).toEqual(updatedTicket);
    expect(mockFetch).toHaveBeenCalledWith(
      '/api/tickets/5/',
      expect.objectContaining({
        method: 'PATCH',
        headers: expect.any(Headers),
        body: JSON.stringify({
          status: 'IN_PROGRESS',
          staff_notes: 'Spoke with patient, doctor informed.',
        }),
      })
    );
  });

  it('updateStaffTicket parses backend error detail on failure', async () => {
    setStaffToken('test-token');
    const mockFetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 400,
      json: async () => ({ detail: 'Invalid status transition.' }),
    });
    vi.stubGlobal('fetch', mockFetch);

    await expect(
      updateStaffTicket(5, { status: 'INVALID' })
    ).rejects.toThrow('Invalid status transition.');
  });
});

