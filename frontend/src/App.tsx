import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { TalkPage } from './components/TalkPage';
import { StaffLogin } from './components/staff/StaffLogin';
import { CallList } from './components/staff/CallList';
import { CallDetail } from './components/staff/CallDetail';
import { TicketList } from './components/staff/TicketList';
import { ProtectedRoute } from './components/staff/ProtectedRoute';
import { StaffLayout } from './components/staff/StaffLayout';
import { StaffCallsProvider } from './context/StaffCallsProvider';
import './App.css';

export default function App() {
  return (
    <BrowserRouter>
      <StaffCallsProvider>
        <Routes>
          {/* Public Patient Voice Receptionist */}
          <Route
            path="/"
            element={
              <main className="app-container">
                <TalkPage />
              </main>
            }
          />

          {/* Staff Login */}
          <Route
            path="/staff/login"
            element={
              <main className="app-container">
                <StaffLogin />
              </main>
            }
          />

          {/* Protected Staff Area */}
          <Route
            path="/staff"
            element={<Navigate to="/staff/calls" replace />}
          />
          <Route
            path="/staff/calls"
            element={
              <ProtectedRoute>
                <StaffLayout>
                  <CallList />
                </StaffLayout>
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/calls/:id"
            element={
              <ProtectedRoute>
                <StaffLayout>
                  <CallDetail />
                </StaffLayout>
              </ProtectedRoute>
            }
          />
          <Route
            path="/staff/tickets"
            element={
              <ProtectedRoute>
                <StaffLayout>
                  <TicketList />
                </StaffLayout>
              </ProtectedRoute>
            }
          />

          {/* Fallback to home */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </StaffCallsProvider>
    </BrowserRouter>
  );
}
