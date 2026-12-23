// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { http, setAccessToken, clearTokens, withAuthLock } from './client';
import type { LoginResponse, User } from './types';

export async function login(username: string, password: string): Promise<User> {
  const tokens = await http.post<LoginResponse>('/api/auth/login', { username, password });
  // The refresh token is set by the server as an HttpOnly cookie; only the
  // short-lived access token is kept client-side.
  setAccessToken(tokens.access_token);
  return me();
}

// The first admin, with the setup token the server wrote to data/.bootstrap_setup on its first start. Signed in like after
// a login; the token goes no further than this request.
export async function bootstrap(token: string, username: string, password: string): Promise<User> {
  const tokens = await http.post<LoginResponse>('/api/auth/bootstrap', {
    token,
    username,
    password,
  });
  setAccessToken(tokens.access_token);
  return me();
}

// True once the server answered: its answer blocks the refresh token and clears the cookie, which
// JavaScript cannot do (HttpOnly). False leaves the cookie as it was.
export async function logout(): Promise<boolean> {
  try {
    // The refresh cookie is sent automatically and cleared by the server. Under the lock of the
    // refreshes, so no other tab sends the cookie this logout blocks. No deadlock: the logout is an
    // /auth/ path and never calls tryRefresh, which would wait for the lock held here (only the
    // password change, /api/auth/password, refreshes on a 401).
    await withAuthLock(() => http.post('/api/auth/logout'));
    return true;
  } catch {
    // The local clear must happen in any case (e.g. if the server is unreachable).
    return false;
  } finally {
    clearTokens();
  }
}

// The own password; the server answers 400 to a wrong current one and ends every session of the
// account on success (R-2112).
export async function changePassword(current: string, next: string): Promise<void> {
  await http.post('/api/auth/password', { current_password: current, new_password: next });
}

export function me(): Promise<User> {
  return http.get<User>('/api/auth/me');
}
