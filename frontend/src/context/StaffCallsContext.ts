import { createContext } from 'react';
import type { CallData } from '../lib/metrics';

export interface StaffCallsContextType {
  calls: CallData[];
  isLoading: boolean;
  error: string | null;
  refreshCalls: () => Promise<void>;
  getCallById: (id: string | number) => CallData | undefined;
}

export const StaffCallsContext = createContext<StaffCallsContextType | undefined>(undefined);
