import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { initializeSocket } from '@/lib/socket';
import { authApi } from '@/lib/api';

export default function AuthCallback() {
  const navigate = useNavigate();

  useEffect(() => {
    // The backend puts the JWT in the URL fragment: never sent to a server, logged, or
    // leaked via Referer. navigate(..., { replace }) drops it from history.
    const token = new URLSearchParams(window.location.hash.slice(1)).get('token');

    if (token) {
      localStorage.setItem('auth_token', token);
      initializeSocket(token);

      // Fetch and store fresh user data so hasGoogleConnected is available
      authApi.getMe().then((userData) => {
        localStorage.setItem('user', JSON.stringify(userData));
      }).catch(() => {});

      navigate('/', { replace: true });
    } else {
      navigate('/login', { replace: true });
    }
  }, [navigate]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-togi-violet/10 via-background to-togi-sky/10">
      <div className="text-center">
        <div className="w-16 h-16 border-4 border-togi-violet border-t-transparent rounded-full animate-spin mx-auto mb-4"></div>
        <p className="text-lg text-muted-foreground">Completing authentication...</p>
      </div>
    </div>
  );
}
