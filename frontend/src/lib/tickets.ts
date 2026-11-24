import { apiUrl } from './api';
import { staffFetch, type UnauthorizedCallback } from './staffAuth';

export type TicketCategory =
  | 'HUMAN_REQUESTED'
  | 'EMERGENCY'
  | 'COMPLAINT'
  | 'UNANSWERED'
  | 'OTHER';

export type TicketPriority = 'LOW' | 'NORMAL' | 'URGENT';

export type TicketStatus = 'OPEN' | 'IN_PROGRESS' | 'CLOSED';

export interface TicketData {
  id: number;
  call?: number | null;
  caller_name?: string;
  caller_phone?: string;
  reason: string;
  category: TicketCategory | string;
  priority: TicketPriority | string;
  status: TicketStatus | string;
  assigned_to?: number | null;
  staff_notes?: string;
  created_at: string;
  closed_at?: string | null;
}

export interface TicketFilterOptions {
  status?: string; // 'ALL' | 'OPEN' | 'IN_PROGRESS' | 'CLOSED'
  priority?: string; // 'ALL' | 'LOW' | 'NORMAL' | 'URGENT'
}

/**
 * Checks whether a ticket is considered urgent.
 * Tickets with priority 'URGENT' or category 'EMERGENCY' are urgent.
 */
export function isUrgentTicket(ticket: TicketData): boolean {
  const priority = (ticket.priority || '').toUpperCase();
  const category = (ticket.category || '').toUpperCase();
  return priority === 'URGENT' || category === 'EMERGENCY';
}

/**
 * Checks whether a ticket is an open urgent ticket.
 * Requires status to be 'OPEN' and priority 'URGENT' or category 'EMERGENCY'.
 */
export function isOpenUrgentTicket(ticket: TicketData): boolean {
  const status = (ticket.status || '').toUpperCase();
  return status === 'OPEN' && isUrgentTicket(ticket);
}

/**
 * Sorts tickets so open urgent tickets appear first, then by newest (created_at desc).
 * Does not mutate the input array.
 */
export function sortTickets(tickets: TicketData[]): TicketData[] {
  return [...tickets].sort((a, b) => {
    const aUrgent = isOpenUrgentTicket(a);
    const bUrgent = isOpenUrgentTicket(b);

    if (aUrgent && !bUrgent) return -1;
    if (!aUrgent && bUrgent) return 1;

    const timeA = a.created_at ? new Date(a.created_at).getTime() : 0;
    const timeB = b.created_at ? new Date(b.created_at).getTime() : 0;

    const validA = Number.isNaN(timeA) ? 0 : timeA;
    const validB = Number.isNaN(timeB) ? 0 : timeB;

    return validB - validA;
  });
}

/**
 * Filters tickets by status and/or priority.
 * Does not mutate the input array.
 */
export function filterTickets(
  tickets: TicketData[],
  filters: TicketFilterOptions
): TicketData[] {
  const statusFilter = filters.status?.trim().toUpperCase();
  const priorityFilter = filters.priority?.trim().toUpperCase();

  return tickets.filter((ticket) => {
    if (statusFilter && statusFilter !== 'ALL') {
      const ticketStatus = (ticket.status || '').toUpperCase();
      if (ticketStatus !== statusFilter) {
        return false;
      }
    }

    if (priorityFilter && priorityFilter !== 'ALL') {
      const ticketPriority = (ticket.priority || '').toUpperCase();
      if (ticketPriority !== priorityFilter) {
        return false;
      }
    }

    return true;
  });
}

/**
 * Combines filtering and sorting for tickets.
 */
export function filterAndSortTickets(
  tickets: TicketData[],
  filters: TicketFilterOptions
): TicketData[] {
  const filtered = filterTickets(tickets, filters);
  return sortTickets(filtered);
}

/**
 * Formats ticket category enum string to a human-readable display string.
 */
export function formatTicketCategory(category?: string | null): string {
  if (!category) return 'Other';
  switch (category.toUpperCase()) {
    case 'HUMAN_REQUESTED':
      return 'Human Requested';
    case 'EMERGENCY':
      return 'Emergency';
    case 'COMPLAINT':
      return 'Complaint';
    case 'UNANSWERED':
      return 'Unanswered';
    case 'OTHER':
      return 'Other';
    default:
      return category;
  }
}

/**
 * Formats ticket status enum string to a human-readable display string.
 */
export function formatTicketStatus(status?: string | null): string {
  if (!status) return 'Open';
  switch (status.toUpperCase()) {
    case 'OPEN':
      return 'Open';
    case 'IN_PROGRESS':
      return 'In Progress';
    case 'CLOSED':
      return 'Closed';
    default:
      return status;
  }
}

/**
 * Formats ticket priority enum string to a human-readable display string.
 */
export function formatTicketPriority(priority?: string | null): string {
  if (!priority) return 'Normal';
  switch (priority.toUpperCase()) {
    case 'URGENT':
      return 'Urgent';
    case 'NORMAL':
      return 'Normal';
    case 'LOW':
      return 'Low';
    default:
      return priority;
  }
}

/**
 * Formats ISO timestamp to human-friendly date string.
 */
export function formatTicketDate(iso?: string | null): string {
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
}

/**
 * Fetches all clinic tickets from GET /api/tickets/.
 */
export async function fetchStaffTickets(
  onUnauthorized?: UnauthorizedCallback
): Promise<TicketData[]> {
  const response = await staffFetch(apiUrl('/api/tickets/'), undefined, onUnauthorized);
  if (!response.ok) {
    throw new Error(`Failed to load tickets (HTTP ${response.status})`);
  }
  return await response.json();
}

export interface UpdateTicketPayload {
  status?: 'OPEN' | 'IN_PROGRESS' | 'CLOSED' | string;
  staff_notes?: string;
}

/**
 * Updates a ticket via PATCH /api/tickets/<id>/.
 */
export async function updateStaffTicket(
  id: number,
  payload: UpdateTicketPayload,
  onUnauthorized?: UnauthorizedCallback
): Promise<TicketData> {
  const response = await staffFetch(
    apiUrl(`/api/tickets/${id}/`),
    {
      method: 'PATCH',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    },
    onUnauthorized
  );

  if (!response.ok) {
    let errorDetail = `Failed to update ticket #${id} (HTTP ${response.status})`;
    try {
      const errJson = await response.json();
      if (typeof errJson.detail === 'string') {
        errorDetail = errJson.detail;
      } else if (typeof errJson.error === 'string') {
        errorDetail = errJson.error;
      }
    } catch {
      // Use fallback errorDetail
    }
    throw new Error(errorDetail);
  }

  return await response.json();
}
