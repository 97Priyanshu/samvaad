import { Link, useLocation, useNavigate } from 'react-router-dom';
import { logoutStaff } from '../../lib/staffAuth';

interface StaffLayoutProps {
  children: React.ReactNode;
}

export function StaffLayout({ children }: StaffLayoutProps) {
  const navigate = useNavigate();
  const location = useLocation();

  const handleLogout = () => {
    logoutStaff();
    navigate('/staff/login', { replace: true });
  };

  return (
    <div className="staff-portal-layout">
      {/* Top Navbar */}
      <header className="staff-navbar">
        <div className="staff-nav-brand">
          <Link to="/staff/calls" className="brand-link">
            <span className="nav-logo" aria-hidden="true">🩺</span>
            <span className="nav-title">संवाद Staff Portal</span>
          </Link>
        </div>

        <nav className="staff-nav-actions">
          <Link
            to="/staff/calls"
            className={`nav-link ${location.pathname.startsWith('/staff/calls') ? 'nav-link-active' : ''}`}
          >
            Calls
          </Link>
          <Link
            to="/staff/tickets"
            className={`nav-link ${location.pathname.startsWith('/staff/tickets') ? 'nav-link-active' : ''}`}
          >
            Tickets
          </Link>
          <Link to="/" className="nav-link nav-link-external" title="Open patient voice receptionist">
            Voice Page ↗
          </Link>
          <button
            type="button"
            className="btn btn-logout"
            onClick={handleLogout}
            aria-label="Log out of staff portal"
          >
            Logout
          </button>
        </nav>
      </header>

      {/* Main Content */}
      <main className="staff-main-content">
        {children}
      </main>
    </div>
  );
}
