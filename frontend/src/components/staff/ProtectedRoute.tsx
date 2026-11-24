import { Navigate, useLocation } from 'react-router-dom';
import { isStaffAuthenticated } from '../../lib/staffAuth';

interface ProtectedRouteProps {
  children: React.ReactElement;
}

export function ProtectedRoute({ children }: ProtectedRouteProps) {
  const location = useLocation();

  if (!isStaffAuthenticated()) {
    return <Navigate to="/staff/login" state={{ from: location }} replace />;
  }

  return children;
}
