/**
 * Session state (Zustand — CLAUDE.md state stack).
 * Session data lives in httpOnly cookies server-side; this store holds only the
 * non-sensitive user profile for UI decisions. Nothing sensitive touches
 * localStorage (forbidden action #10).
 */

import { hasPermission, permissionsLoaded, setEffectivePermissions } from '@pharmaos/shared';
import { create } from 'zustand';

import type { SessionUser } from './api';

interface AuthState {
  user: SessionUser | null;
  setUser: (user: SessionUser | null) => void;
  hasPermission: (permission: string) => boolean;
  /** False means the server has not told us what this user may do - the shell must say so, not go blank. */
  permissionsLoaded: () => boolean;
}

export const useAuth = create<AuthState>((set, get) => ({
  user: null,
  // THE SET ARRIVES WITH THE SESSION AND IS INSTALLED WITH IT. /auth/login and /auth/me carry the user's
  // effective permission codes; dropping them here would leave hasPermission() failing closed for a user who
  // is signed in and permitted, which is the silent-empty-screen failure this change exists to end.
  setUser: (user) => {
    setEffectivePermissions(user?.permissions ?? null);
    set({ user });
  },
  hasPermission: (permission) => hasPermission(get().user?.role, permission),
  permissionsLoaded: () => permissionsLoaded(),
}));
