import React, { createContext, useContext, useState, useEffect, ReactNode } from 'react';
import { authApi, User } from '@/lib/api';
import { initializeSocket, disconnectSocket } from '@/lib/socket';
import { toast } from 'sonner';

interface AuthContextType {
  user: User | null;
  token: string | null;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, name?: string) => Promise<{ verificationRequired: boolean }>;
  logout: () => void;
  /** Revoke every session of this user (all browsers and the extension), then log out here. */
  logoutEverywhere: () => Promise<void>;
  connectGoogle: () => Promise<void>;
  /** Delete the account server-side (re-auth in `body`), then clear local state. */
  deleteAccount: (body: { password?: string; confirm?: string }) => Promise<void>;
  /** Re-fetch /me (e.g. after disconnecting Google). */
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  // Load auth state from localStorage on mount, then fetch fresh user from /me
  useEffect(() => {
    const storedToken = localStorage.getItem('auth_token');

    if (storedToken) {
      setToken(storedToken);
      initializeSocket(storedToken);

      // Fetch fresh user data (includes hasGoogleConnected)
      authApi.getMe().then((userData) => {
        setUser(userData);
        localStorage.setItem('user', JSON.stringify(userData));
      }).catch(() => {
        // Fall back to stored user if /me fails
        const storedUser = localStorage.getItem('user');
        if (storedUser) {
          try { setUser(JSON.parse(storedUser)); } catch { /* corrupt cached user; ignore and rely on /me */ }
        }
      }).finally(() => {
        setIsLoading(false);
      });
    } else {
      setIsLoading(false);
    }
  }, []);

  const login = async (email: string, password: string) => {
    try {
      const data = await authApi.login(email, password);
      setUser(data.user);
      setToken(data.token);
      localStorage.setItem('auth_token', data.token);
      localStorage.setItem('user', JSON.stringify(data.user));
      initializeSocket(data.token);
      toast.success('Welcome back!');
    } catch (error) {
      throw error;
    }
  };

  // Registering does not sign in (same answer for new and existing emails): the user signs in
  // afterwards, or verifies their email first when the server requires it.
  const register = async (email: string, password: string, name?: string) => {
    const data = await authApi.register(email, password, name);
    return { verificationRequired: data.verificationRequired };
  };

  const clearLocal = () => {
    setUser(null);
    setToken(null);
    localStorage.removeItem('auth_token');
    localStorage.removeItem('user');
    disconnectSocket();
  };

  const logout = () => {
    // Revoke this device's session server-side; the local state goes either way.
    authApi.logout().catch(() => {});
    clearLocal();
    toast.info('Logged out successfully');
  };

  const logoutEverywhere = async () => {
    await authApi.logoutAll();
    clearLocal();
    toast.info('Signed out on all devices');
  };

  const deleteAccount = async (body: { password?: string; confirm?: string }) => {
    await authApi.deleteAccount(body);
    clearLocal();
    toast.info('Your account and data were deleted');
  };

  const refreshUser = async () => {
    const userData = await authApi.getMe();
    setUser(userData);
    localStorage.setItem('user', JSON.stringify(userData));
  };

  const connectGoogle = async () => {
    try {
      const { url } = await authApi.getGoogleAuthUrl();
      window.location.href = url;
    } catch (error) {
      toast.error('Failed to connect Google account');
      throw error;
    }
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        logoutEverywhere,
        token,
        isLoading,
        login,
        register,
        logout,
        connectGoogle,
        deleteAccount,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
