import { describe, expect, it, vi } from 'vitest';

vi.mock('$app/navigation', () => ({ replaceState: vi.fn() }));
vi.mock('$app/state', () => ({ page: {} }));

const { parseParams, withParams } = await import('./url-state');

const DEFAULTS = { q: '', health: 'all', sole: false };
const CHOICES = { health: ['all', 'active', 'quiet'] };

describe('parseParams', () => {
	it('returns the defaults without parameters', () => {
		expect(parseParams('', DEFAULTS, CHOICES)).toEqual(DEFAULTS);
	});

	it('reads strings and booleans', () => {
		expect(parseParams('?q=numpy&health=quiet&sole=1', DEFAULTS, CHOICES)).toEqual({
			q: 'numpy',
			health: 'quiet',
			sole: true
		});
	});

	it('falls back to the default for values outside the choices', () => {
		expect(parseParams('?health=bogus', DEFAULTS, CHOICES).health).toBe('all');
	});

	it('treats anything but 1 or true as false', () => {
		expect(parseParams('?sole=0', DEFAULTS, CHOICES).sole).toBe(false);
		expect(parseParams('?sole=true', DEFAULTS, CHOICES).sole).toBe(true);
	});

	it('ignores parameters it does not know', () => {
		expect(parseParams('?tab=prs&other=x', DEFAULTS, CHOICES)).toEqual(DEFAULTS);
	});
});

describe('withParams', () => {
	it('sets non-default values and keeps other parameters', () => {
		const url = withParams(new URL('https://x.test/m/a?tab=feedstocks'), { q: 'np', health: 'active', sole: true }, DEFAULTS);
		expect(url.search).toBe('?tab=feedstocks&q=np&health=active&sole=1');
	});

	it('drops values equal to their default', () => {
		const url = withParams(new URL('https://x.test/m/a?tab=feedstocks&q=np&sole=1'), DEFAULTS, DEFAULTS);
		expect(url.search).toBe('?tab=feedstocks');
	});

	it('keeps commas literal, so list values stay readable', () => {
		const url = withParams(new URL('https://x.test/m/a?tab=prs'), { q: 'a,b', health: 'all', sole: false }, DEFAULTS);
		expect(url.search).toBe('?tab=prs&q=a,b');
		expect(parseParams(url.search, DEFAULTS, CHOICES).q).toBe('a,b');
	});

	it('round-trips through parseParams', () => {
		const values = { q: 'a b&c,d', health: 'quiet', sole: true };
		const url = withParams(new URL('https://x.test/'), values, DEFAULTS);
		expect(parseParams(url.search, DEFAULTS, CHOICES)).toEqual(values);
	});
});
