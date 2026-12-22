// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The login page sends both fields to /api/auth/login and shows the server's message on a
// failure. The E2E anchors (#loginUser, #loginPass, .login-card, .login-error) stay.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, cleanup, fireEvent, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { tick } from 'svelte';

import Login from './Login.svelte';
import { auth, isAuthenticated } from '$lib/stores/auth';
import { language } from '$lib/i18n';

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

let loginOk: boolean;
let bootstrapStatus: number;
let fetchMock: ReturnType<typeof vi.fn>;

function fetchStub(input: RequestInfo | URL): Promise<Response> {
  const path = String(input).split('?')[0];
  if (path === '/api/auth/login') {
    return Promise.resolve(
      loginOk ? json({ access_token: 'a2' }) : json({ detail: 'Invalid credentials' }, 401),
    );
  }
  if (path === '/api/auth/bootstrap') {
    if (bootstrapStatus !== 201) return Promise.resolve(json({ detail: 'nope' }, bootstrapStatus));
    return Promise.resolve(json({ access_token: 'a3' }, 201));
  }
  if (path === '/api/auth/me')
    return Promise.resolve(json({ id: 1, username: 'admin', is_admin: true }));
  if (path === '/api/auth/logout') return Promise.resolve(json({ detail: 'ok' }));
  return Promise.resolve(json({ detail: 'no session' }, 401));
}

function loginBody(): unknown {
  const call = fetchMock.mock.calls.find(([input]) => String(input) === '/api/auth/login');
  return call ? JSON.parse(String((call[1] as RequestInit).body)) : undefined;
}

function bootstrapBody(): unknown {
  const call = fetchMock.mock.calls.find(([input]) => String(input) === '/api/auth/bootstrap');
  return call ? JSON.parse(String((call[1] as RequestInit).body)) : undefined;
}

async function fillSetup(container: HTMLElement, token: string, pass: string, repeat: string) {
  await fireEvent.click(within(container).getByRole('button', { name: 'Ersteinrichtung' }));
  const field = (id: string) => container.querySelector<HTMLInputElement>(`#${id}`)!;
  await fireEvent.input(field('setupToken'), { target: { value: token } });
  await fireEvent.input(field('setupUser'), { target: { value: 'chef' } });
  await fireEvent.input(field('setupPass'), { target: { value: pass } });
  await fireEvent.input(field('setupRepeat'), { target: { value: repeat } });
  await fireEvent.click(within(container).getByRole('button', { name: 'Administrator anlegen' }));
}

async function fillAndSubmit(container: HTMLElement, user: string, pass: string) {
  const u = container.querySelector<HTMLInputElement>('#loginUser')!;
  const p = container.querySelector<HTMLInputElement>('#loginPass')!;
  await fireEvent.input(u, { target: { value: user } });
  await fireEvent.input(p, { target: { value: pass } });
  await fireEvent.click(within(container).getByRole('button', { name: 'Anmelden' }));
}

describe('Login', () => {
  beforeEach(() => {
    language.set('de');
    fetchMock = vi.fn(fetchStub);
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(async () => {
    cleanup();
    await auth.logout();
    vi.unstubAllGlobals();
  });

  it('labels both fields and keeps the E2E anchors', () => {
    const view = render(Login);
    expect(view.container.querySelector('.login-card')).not.toBeNull();
    expect(view.getByLabelText('Benutzername').id).toBe('loginUser');
    expect(view.getByLabelText('Passwort').id).toBe('loginPass');
    expect((view.getByLabelText('Passwort') as HTMLInputElement).type).toBe('password');
    expect((view.getByLabelText('Benutzername') as HTMLInputElement).required).toBe(true);
  });

  it('names the page in a heading and in the tab', async () => {
    const view = render(Login);
    expect(view.getByRole('heading', { level: 1 }).textContent).toBe('AdminHelper');
    expect(document.title).toBe('Anmelden · AdminHelper');
    language.set('en');
    await tick();
    expect(document.title).toBe('Sign in · AdminHelper');
  });

  it('signs in with the entered credentials', async () => {
    loginOk = true;
    const view = render(Login);
    await fillAndSubmit(view.container, 'admin', 'secret123');
    await vi.waitFor(() => expect(get(isAuthenticated)).toBe(true));
    expect(loginBody()).toEqual(
      expect.objectContaining({ username: 'admin', password: 'secret123' }),
    );
    expect(view.container.querySelector('.login-error')).toBeNull();
  });

  it("shows the server's message and stays signed out on bad credentials", async () => {
    loginOk = false;
    const view = render(Login);
    await fillAndSubmit(view.container, 'admin', 'falsch');
    const err = await view.findByRole('alert');
    expect(err.classList.contains('login-error')).toBe(true);
    expect(err.textContent).toBe('Invalid credentials');
    expect(get(isAuthenticated)).toBe(false);
    // The button is usable again for the next try.
    expect((view.getByRole('button', { name: 'Anmelden' }) as HTMLButtonElement).disabled).toBe(
      false,
    );
  });

  describe('first-time setup (R-2219)', () => {
    it('creates the first admin with the token and is signed in', async () => {
      bootstrapStatus = 201;
      const view = render(Login);
      await fillSetup(view.container, 'tok-123', 'secret123', 'secret123');
      await vi.waitFor(() => expect(get(isAuthenticated)).toBe(true));
      expect(bootstrapBody()).toEqual({
        token: 'tok-123',
        username: 'chef',
        password: 'secret123',
      });
    });

    it('sends nothing while the passwords differ', async () => {
      bootstrapStatus = 201;
      const view = render(Login);
      await fillSetup(view.container, 'tok-123', 'secret123', 'secret124');
      expect((await view.findByRole('alert')).textContent).toBe(
        'Die Passwörter stimmen nicht überein',
      );
      expect(bootstrapBody()).toBeUndefined();
    });

    it.each([
      [409, 'Der Server ist bereits eingerichtet. Bitte anmelden.'],
      [401, 'Der Einrichtungs-Token ist ungültig'],
    ])('names the answer %i and stays signed out', async (status, message) => {
      bootstrapStatus = status;
      const view = render(Login);
      await fillSetup(view.container, 'tok-123', 'secret123', 'secret123');
      expect((await view.findByRole('alert')).textContent).toBe(message);
      expect(get(isAuthenticated)).toBe(false);
    });

    it('forgets the token on the way back to sign in', async () => {
      const view = render(Login);
      await fireEvent.click(view.getByRole('button', { name: 'Ersteinrichtung' }));
      const token = view.container.querySelector<HTMLInputElement>('#setupToken')!;
      await fireEvent.input(token, { target: { value: 'tok-123' } });
      await fireEvent.click(view.getByRole('button', { name: 'Zurück zur Anmeldung' }));
      expect(view.container.querySelector('#loginUser')).not.toBeNull();
      await fireEvent.click(view.getByRole('button', { name: 'Ersteinrichtung' }));
      expect(view.container.querySelector<HTMLInputElement>('#setupToken')!.value).toBe('');
    });
  });
});
