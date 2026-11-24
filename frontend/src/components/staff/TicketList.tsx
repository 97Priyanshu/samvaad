import { useEffect, useState, useCallback, useMemo } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useStaffCalls } from '../../context/useStaffCalls';
import {
  fetchStaffTickets,
  updateStaffTicket,
  filterAndSortTickets,
  isUrgentTicket,
  isOpenUrgentTicket,
  formatTicketCategory,
  formatTicketPriority,
  formatTicketStatus,
  formatTicketDate,
  type TicketData,
} from '../../lib/tickets';

export function TicketList() {
  const navigate = useNavigate();
  const { calls, refreshCalls, getCallById } = useStaffCalls();

  const [tickets, setTickets] = useState<TicketData[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [statusFilter, setStatusFilter] = useState<'ALL' | 'OPEN' | 'IN_PROGRESS' | 'CLOSED'>('ALL');
  const [priorityFilter, setPriorityFilter] = useState<'ALL' | 'URGENT' | 'NORMAL' | 'LOW'>('ALL');

  // Expanded row
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [staffNotesDraft, setStaffNotesDraft] = useState<Record<number, string>>({});

  // Action status
  const [savingId, setSavingId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<{ ticketId: number; message: string } | null>(null);
  const [actionSuccess, setActionSuccess] = useState<{ ticketId: number; message: string } | null>(null);

  const handleUnauthorized = useCallback(() => {
    navigate('/staff/login', { replace: true });
  }, [navigate]);

  const loadTickets = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await fetchStaffTickets(handleUnauthorized);
      setTickets(data);
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Failed to fetch tickets.';
      setError(message);
    } finally {
      setIsLoading(false);
    }
  }, [handleUnauthorized]);

  // Load tickets on mount; also ensure calls are fetched so room names resolve
  useEffect(() => {
    let ignore = false;
    async function fetchInitial() {
      try {
        const data = await fetchStaffTickets(handleUnauthorized);
        if (!ignore) {
          setTickets(data);
        }
      } catch (err: unknown) {
        if (!ignore) {
          setError(err instanceof Error ? err.message : 'Failed to fetch tickets.');
        }
      } finally {
        if (!ignore) {
          setIsLoading(false);
        }
      }
    }
    void fetchInitial();
    if (calls.length === 0) {
      void refreshCalls().catch(() => {});
    }
    return () => {
      ignore = true;
    };
  }, [handleUnauthorized, refreshCalls, calls.length]);

  // Apply pure filtering and sorting
  const displayedTickets = useMemo(() => {
    return filterAndSortTickets(tickets, {
      status: statusFilter,
      priority: priorityFilter,
    });
  }, [tickets, statusFilter, priorityFilter]);

  const toggleExpand = (id: number, initialNotes?: string) => {
    if (expandedId === id) {
      setExpandedId(null);
    } else {
      setExpandedId(id);
      setActionError(null);
      setActionSuccess(null);
      if (staffNotesDraft[id] === undefined) {
        setStaffNotesDraft((prev) => ({ ...prev, [id]: initialNotes || '' }));
      }
    }
  };

  const handleNotesChange = (id: number, val: string) => {
    setStaffNotesDraft((prev) => ({ ...prev, [id]: val }));
  };

  const handleUpdateStatus = async (
    ticket: TicketData,
    newStatus: 'IN_PROGRESS' | 'CLOSED'
  ) => {
    setSavingId(ticket.id);
    setActionError(null);
    setActionSuccess(null);

    const notes =
      staffNotesDraft[ticket.id] !== undefined
        ? staffNotesDraft[ticket.id]
        : ticket.staff_notes || '';

    try {
      const updated = await updateStaffTicket(
        ticket.id,
        {
          status: newStatus,
          staff_notes: notes,
        },
        handleUnauthorized
      );

      setTickets((prev) => prev.map((t) => (t.id === ticket.id ? updated : t)));
      setStaffNotesDraft((prev) => ({ ...prev, [ticket.id]: updated.staff_notes || '' }));
      setActionSuccess({
        ticketId: ticket.id,
        message: `Ticket #${ticket.id} marked as ${formatTicketStatus(newStatus)}.`,
      });
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Failed to update ticket.';
      setActionError({ ticketId: ticket.id, message });
    } finally {
      setSavingId(null);
    }
  };

  const openUrgentCount = useMemo(() => {
    return tickets.filter(isOpenUrgentTicket).length;
  }, [tickets]);

  return (
    <div className="ticket-list-container">
      {/* Header */}
      <div className="ticket-list-header">
        <div>
          <div className="title-with-badge">
            <h2 className="section-title">Staff Tickets</h2>
            {openUrgentCount > 0 && (
              <span className="urgent-attention-badge" title="Open urgent or emergency tickets requiring staff attention">
                🚨 {openUrgentCount} Urgent Open
              </span>
            )}
          </div>
          <p className="section-subtitle">
            Escalations, callback requests, complaints, and emergency tickets from callers
          </p>
        </div>

        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => loadTickets()}
          disabled={isLoading}
          aria-label="Refresh tickets"
        >
          {isLoading ? <span className="spinner-small" /> : '↻ Refresh'}
        </button>
      </div>

      {/* Filter Bar */}
      <div className="ticket-filter-bar">
        <div className="filter-group">
          <label htmlFor="filter-status" className="filter-label">
            Status:
          </label>
          <select
            id="filter-status"
            className="filter-select"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as any)}
          >
            <option value="ALL">All Statuses</option>
            <option value="OPEN">Open</option>
            <option value="IN_PROGRESS">In Progress</option>
            <option value="CLOSED">Closed</option>
          </select>
        </div>

        <div className="filter-group">
          <label htmlFor="filter-priority" className="filter-label">
            Priority:
          </label>
          <select
            id="filter-priority"
            className="filter-select"
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value as any)}
          >
            <option value="ALL">All Priorities</option>
            <option value="URGENT">Urgent</option>
            <option value="NORMAL">Normal</option>
            <option value="LOW">Low</option>
          </select>
        </div>

        <div className="filter-stats">
          <span className="stats-text">
            Showing <strong>{displayedTickets.length}</strong> of {tickets.length} tickets
          </span>
        </div>
      </div>

      {/* Error State */}
      {error && (
        <div className="alert-banner alert-error" role="alert">
          <span className="alert-icon">⚠️</span>
          <div className="alert-content">
            <strong>Error loading tickets:</strong> {error}
            <button
              type="button"
              className="btn-retry"
              onClick={() => loadTickets()}
            >
              Retry
            </button>
          </div>
        </div>
      )}

      {/* Loading State */}
      {isLoading && tickets.length === 0 && (
        <div className="staff-loading-card">
          <span className="spinner" />
          <p>Loading clinic tickets...</p>
        </div>
      )}

      {/* Empty State */}
      {!isLoading && !error && displayedTickets.length === 0 && (
        <div className="staff-empty-card">
          <span className="empty-icon" aria-hidden="true">📋</span>
          <h3>No Tickets Found</h3>
          <p>
            {tickets.length === 0
              ? 'No tickets have been created yet. When callers ask for human assistance or report emergencies, tickets will appear here.'
              : 'No tickets match the selected filters. Try changing your status or priority filter.'}
          </p>
          {tickets.length > 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setStatusFilter('ALL');
                setPriorityFilter('ALL');
              }}
            >
              Reset Filters
            </button>
          )}
        </div>
      )}

      {/* Tickets List / Table */}
      {displayedTickets.length > 0 && (
        <div className="tickets-wrapper">
          {displayedTickets.map((ticket) => {
            const isUrgent = isUrgentTicket(ticket);
            const isOpenUrgent = isOpenUrgentTicket(ticket);
            const isExpanded = expandedId === ticket.id;
            const matchingCall = ticket.call != null ? getCallById(ticket.call) : undefined;
            const isSaving = savingId === ticket.id;
            const itemError = actionError?.ticketId === ticket.id ? actionError.message : null;
            const itemSuccess = actionSuccess?.ticketId === ticket.id ? actionSuccess.message : null;
            const currentDraftNotes =
              staffNotesDraft[ticket.id] !== undefined
                ? staffNotesDraft[ticket.id]
                : ticket.staff_notes || '';

            return (
              <div
                key={ticket.id}
                className={`ticket-card ${isUrgent ? 'ticket-card-urgent' : ''} ${
                  isOpenUrgent ? 'ticket-card-open-urgent' : ''
                } ${isExpanded ? 'ticket-card-expanded' : ''}`}
              >
                {/* Main Row / Card Summary */}
                <div
                  className="ticket-header-row"
                  onClick={() => toggleExpand(ticket.id, ticket.staff_notes)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      toggleExpand(ticket.id, ticket.staff_notes);
                    }
                  }}
                  aria-expanded={isExpanded}
                  aria-label={`Ticket #${ticket.id} - ${ticket.reason}`}
                >
                  <div className="ticket-primary-col">
                    <div className="ticket-id-tags">
                      <span className="ticket-id-badge">#{ticket.id}</span>

                      {/* Category Badge */}
                      <span className={`badge-category badge-cat-${(ticket.category || 'OTHER').toLowerCase()}`}>
                        {formatTicketCategory(ticket.category)}
                      </span>

                      {/* Priority Badge */}
                      <span className={`badge-priority badge-prio-${(ticket.priority || 'NORMAL').toLowerCase()}`}>
                        {formatTicketPriority(ticket.priority)}
                      </span>

                      {/* Status Badge */}
                      <span className={`badge-status badge-status-${(ticket.status || 'OPEN').toLowerCase()}`}>
                        {formatTicketStatus(ticket.status)}
                      </span>

                      {isOpenUrgent && (
                        <span className="urgent-indicator-pill">
                          ⚡ Action Required
                        </span>
                      )}
                    </div>

                    {/* Caller Reason */}
                    <div className="ticket-reason-text">
                      <strong>Reason:</strong> {ticket.reason}
                    </div>
                  </div>

                  <div className="ticket-meta-col">
                    {/* Caller Name */}
                    <div className="ticket-meta-item">
                      <span className="meta-sub">Caller:</span>
                      <span className="meta-main">
                        {ticket.caller_name ? ticket.caller_name : <span className="text-dim">Unknown</span>}
                      </span>
                    </div>

                    {/* Caller Phone - Full number with tel: link */}
                    <div
                      className="ticket-meta-item"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <span className="meta-sub">Phone:</span>
                      {ticket.caller_phone ? (
                        <a
                          href={`tel:${ticket.caller_phone}`}
                          className="caller-tel-link"
                          title="Call back patient directly"
                        >
                          📞 {ticket.caller_phone}
                        </a>
                      ) : (
                        <span className="text-dim">-</span>
                      )}
                    </div>

                    {/* Created Date */}
                    <div className="ticket-meta-item">
                      <span className="meta-sub">Created:</span>
                      <span className="meta-time">{formatTicketDate(ticket.created_at)}</span>
                    </div>

                    {/* Expand Toggle Chevron */}
                    <div className="ticket-expand-btn">
                      <span className="chevron-icon">{isExpanded ? '▲' : '▼'}</span>
                    </div>
                  </div>
                </div>

                {/* Detail Panel / Expandable Row */}
                {isExpanded && (
                  <div className="ticket-detail-panel">
                    <div className="detail-panel-divider" />

                    <div className="detail-panel-grid">
                      {/* Full Reason */}
                      <div className="detail-field full-width">
                        <label className="field-label">Full Reason / Caller Message</label>
                        <div className="field-value-box">{ticket.reason}</div>
                      </div>

                      {/* Room Name Link */}
                      <div className="detail-field">
                        <label className="field-label">Linked Call Session</label>
                        <div className="field-value">
                          {matchingCall ? (
                            <Link
                              to={`/staff/calls/${matchingCall.id}`}
                              className="room-name-link"
                              title="View full call transcript and latency metrics"
                            >
                              🔗 {matchingCall.room_name}
                            </Link>
                          ) : ticket.call ? (
                            <Link
                              to="/staff/calls"
                              className="room-name-link"
                              title="Go to staff call logs"
                            >
                              🔗 Call #{ticket.call}
                            </Link>
                          ) : (
                            <span className="text-dim">No linked call</span>
                          )}
                        </div>
                      </div>

                      {/* Ticket Timestamps */}
                      <div className="detail-field">
                        <label className="field-label">Timeline</label>
                        <div className="field-value text-muted">
                          Created: {new Date(ticket.created_at).toLocaleString()}
                          {ticket.closed_at && (
                            <div>Closed: {new Date(ticket.closed_at).toLocaleString()}</div>
                          )}
                        </div>
                      </div>

                      {/* Staff Notes Textarea */}
                      <div className="detail-field full-width">
                        <label htmlFor={`staff-notes-${ticket.id}`} className="field-label">
                          Staff Notes
                        </label>
                        <textarea
                          id={`staff-notes-${ticket.id}`}
                          className="staff-notes-textarea"
                          rows={3}
                          placeholder="Add internal notes about callback, patient condition, doctor assignment, etc."
                          value={currentDraftNotes}
                          onChange={(e) => handleNotesChange(ticket.id, e.target.value)}
                          disabled={isSaving}
                        />
                      </div>
                    </div>

                    {/* Action Messages */}
                    {itemError && (
                      <div className="alert-banner alert-error alert-compact" role="alert">
                        <span>⚠️ {itemError}</span>
                      </div>
                    )}
                    {itemSuccess && (
                      <div className="alert-banner alert-success alert-compact" role="status">
                        <span>✓ {itemSuccess}</span>
                      </div>
                    )}

                    {/* Action Buttons */}
                    <div className="ticket-action-bar">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={isSaving || ticket.status === 'IN_PROGRESS'}
                        onClick={() => handleUpdateStatus(ticket, 'IN_PROGRESS')}
                      >
                        {isSaving ? (
                          <span className="spinner-small" />
                        ) : ticket.status === 'IN_PROGRESS' ? (
                          'Already In Progress'
                        ) : (
                          'Mark in progress'
                        )}
                      </button>

                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        disabled={isSaving || ticket.status === 'CLOSED'}
                        onClick={() => handleUpdateStatus(ticket, 'CLOSED')}
                      >
                        {isSaving ? (
                          <span className="spinner-small" />
                        ) : ticket.status === 'CLOSED' ? (
                          'Already Closed'
                        ) : (
                          'Close'
                        )}
                      </button>

                      {/* Save Notes button for in-progress or closed tickets */}
                      {(ticket.status === 'IN_PROGRESS' || ticket.status === 'CLOSED') && (
                        <button
                          type="button"
                          className="btn btn-outline btn-sm"
                          disabled={isSaving}
                          onClick={() => handleUpdateStatus(ticket, ticket.status as any)}
                        >
                          {isSaving ? <span className="spinner-small" /> : 'Save Notes'}
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
