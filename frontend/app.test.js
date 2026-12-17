import { describe, it, expect } from 'vitest';
import fs from 'fs';

const code = fs.readFileSync(new URL('./app.js', import.meta.url), 'utf8');
const parseJwtMatch = code.match(/function parseJwt[\s\S]*?\n\}/)[0];
const avatarMatch = code.match(/function getAvatarColor[\s\S]*?\n\}/)[0];
const { parseJwt, getAvatarColor } = new Function(`${parseJwtMatch}\n${avatarMatch}\nreturn { parseJwt, getAvatarColor };`)();

describe('Frontend Chat Utils', () => {
  it('parses valid JWT payload correctly', () => {
    const payload = Buffer.from(JSON.stringify({ sub: 'admin', role: 'admin' })).toString('base64');
    const token = `header.${payload}.sig`;
    expect(parseJwt(token)).toEqual({ sub: 'admin', role: 'admin' });
  });

  it('returns null for invalid JWT', () => {
    expect(parseJwt('invalid.token')).toBeNull();
  });

  it('generates consistent hex color for username', () => {
    const c1 = getAvatarColor('admin');
    const c2 = getAvatarColor('admin');
    expect(c1).toMatch(/^#[0-9a-f]{6}$/i);
    expect(c1).toBe(c2);
  });
});
