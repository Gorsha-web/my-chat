import { describe, it, expect } from 'vitest';
import fs from 'fs';

const code = fs.readFileSync(new URL('./app.js', import.meta.url), 'utf8');
const mentionsMatch = code.match(/function formatMentions[\s\S]*?\n\}/)[0];
const saveDraftMatch = code.match(/function saveDraft[\s\S]*?\n\}/)[0];
const loadDraftMatch = code.match(/function loadDraft[\s\S]*?\n\}/)[0];
const parseJwtMatch = code.match(/function parseJwt[\s\S]*?\n\}/)[0];
const avatarMatch = code.match(/function getAvatarColor[\s\S]*?\n\}/)[0];

const store = {};
const localStorageMock = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
  removeItem: (k) => { delete store[k]; },
};

const { formatMentions, saveDraft, loadDraft, parseJwt, getAvatarColor } = new Function(
  'localStorage',
  `${mentionsMatch}\n${saveDraftMatch}\n${loadDraftMatch}\n${parseJwtMatch}\n${avatarMatch}\nreturn { formatMentions, saveDraft, loadDraft, parseJwt, getAvatarColor };`
)(localStorageMock);

describe('Frontend Chat Utils', () => {
  it('parses valid JWT payload correctly', () => {
    const payload = Buffer.from(JSON.stringify({ sub: 'admin', role: 'admin' })).toString('base64');
    expect(parseJwt(`header.${payload}.sig`)).toEqual({ sub: 'admin', role: 'admin' });
  });

  it('returns null for invalid JWT', () => {
    expect(parseJwt('invalid.token')).toBeNull();
  });

  it('generates consistent hex color for username', () => {
    expect(getAvatarColor('admin')).toMatch(/^#[0-9a-f]{6}$/i);
    expect(getAvatarColor('admin')).toBe(getAvatarColor('admin'));
  });

  it('highlights @mentions in messages', () => {
    const res = formatMentions('Привет, @admin! Посмотри задачу');
    expect(res).toContain('>@admin</span>');
  });

  it('saves, loads, and clears room drafts in localStorage', () => {
    saveDraft(7, 'Черновик отчёта');
    expect(loadDraft(7)).toBe('Черновик отчёта');
    saveDraft(7, '<br>');
    expect(loadDraft(7)).toBe('');
  });
});
