import { useContext } from 'react';
import { StaffCallsContext } from './StaffCallsContext';

export function useStaffCalls() {
  const context = useContext(StaffCallsContext);
  if (!context) {
    throw new Error('useStaffCalls must be used within a StaffCallsProvider');
  }
  return context;
}
