import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation, Link } from 'react-router-dom';
import { isStaffAuthenticated, loginStaff } from '../../lib/staffAuth';

export function StaffLogin() {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const navigate = useNavigate();
  const location = useLocation();

  // If already logged in, redirect to calls list
  useEffect(() => {
    if (isStaffAuthenticated()) {
      navigate('/staff/calls', { replace: true });
    }
  }, [navigate]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanUser = username.trim();
    const cleanPass = password;

    if (!cleanUser || !cleanPass) {
      setErrorMessage('Please enter both username and password.');
      return;
    }

    try {
      setIsLoading(true);
      setErrorMessage(null);
      await loginStaff(cleanUser, cleanPass);
      
      const fromPath = (location.state as { from?: { pathname?: string } })?.from?.pathname || '/staff/calls';
      navigate(fromPath, { replace: true });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Login failed. Please check credentials.';
      setErrorMessage(msg);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="talk-page-wrapper staff-login-wrapper">
      <div className="talk-card staff-login-card">
        <header className="talk-header">
          <div className="brand-row">
            <div className="brand-logo" aria-hidden="true">🔒</div>
            <div>
              <h1 className="brand-title">Staff Login</h1>
              <p className="brand-subtitle">संवाद Receptionist Dashboard</p>
            </div>
          </div>
          <p className="brand-description">
            Sign in with your clinic staff credentials to view call logs, patient interaction transcripts, and latency analytics.
          </p>
        </header>

        {errorMessage && (
          <div className="alert-banner alert-error" role="alert">
            <span className="alert-icon">⚠️</span>
            <div className="alert-content">
              <strong>Authentication Error:</strong> {errorMessage}
            </div>
          </div>
        )}

        <form className="staff-form" onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="staff-username" className="form-label">Username</label>
            <input
              id="staff-username"
              type="text"
              className="chat-input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="Staff username"
              autoComplete="username"
              required
              disabled={isLoading}
            />
          </div>

          <div className="form-group">
            <label htmlFor="staff-password" className="form-label">Password</label>
            <input
              id="staff-password"
              type="password"
              className="chat-input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              autoComplete="current-password"
              required
              disabled={isLoading}
            />
          </div>

          <button
            type="submit"
            className="btn btn-primary btn-large"
            disabled={isLoading || !username.trim() || !password}
          >
            {isLoading ? (
              <>
                <span className="spinner" /> Signing in...
              </>
            ) : (
              'Sign In to Staff Area'
            )}
          </button>
        </form>

        <div className="login-footer">
          <Link to="/" className="btn-clear">← Back to Receptionist Talk Page</Link>
        </div>
      </div>
    </div>
  );
}
