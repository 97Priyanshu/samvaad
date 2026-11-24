import React, { useEffect, useState, useCallback } from 'react';
import type { CallData } from '../lib/metrics';
import { fetchStaffCalls, isStaffAuthenticated, setGlobalUnauthorizedHandler } from '../lib/staffAuth';
import { useNavigate } from 'react-router-dom';
import { StaffCallsContext } from './StaffCallsContext';

export function StaffCallsProvider({ children }: { children: React.ReactNode }) {
  const [calls, setCalls] = useState<CallData[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  const handleUnauthorized = useCallback(() => {
    navigate('/staff/login', { replace: true });
  }, [navigate]);

  useEffect(() => {
    setGlobalUnauthorizedHandler(handleUnauthorized);
    return () => {
      setGlobalUnauthorizedHandler(null);
    };
  }, [handleUnauthorized]);

  const refreshCalls = useCallback(async () => {
    if (!isStaffAuthenticated()) return;
    setIsLoading(true);
    setError(null);
    try {
      const data = await fetchStaffCalls(handleUnauthorized);
      setCalls(data);
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Failed to fetch call logs.';
      setError(message);
    } finally {
      setIsLoading(false);
    }
  }, [handleUnauthorized]);

  const getCallById = useCallback(
    (id: string | number) => {
      const numId = Number(id);
      return calls.find((c) => c.id === numId || String(c.id) === String(id) || c.room_name === String(id));
    },
    [calls]
  );

  return (
    <StaffCallsContext.Provider
      value={{
        calls,
        isLoading,
        error,
        refreshCalls,
        getCallById,
      }}
    >
      {children}
    </StaffCallsContext.Provider>
  );
}
