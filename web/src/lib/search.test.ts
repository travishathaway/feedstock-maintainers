import { describe, expect, it } from 'vitest';
import { avatarUrlFromId, scoreText, search } from './search';
import type { SearchIndex } from './site-data';

const index: SearchIndex = {
	maintainers: [
		['numpy-fan', 'Alice Numeric', 11],
		['bob', 'Bob', null],
		['carol-numpy', '', 33],
		['dave', 'Dave Num', 44]
	],
	packages: ['numpy', 'scipy', 'numpydoc', 'my-numpy-thing', 'pandas']
};

describe('scoreText', () => {
	it('ranks exact < prefix < word-prefix < substring', () => {
		expect(scoreText('numpy', 'numpy')).toBe(0);
		expect(scoreText('numpydoc', 'numpy')).toBe(1);
		expect(scoreText('my-numpy', 'numpy')).toBe(2);
		expect(scoreText('xnumpyx', 'numpy')).toBe(3);
		expect(scoreText('scipy', 'numpy')).toBeNull();
	});

	it('is case-insensitive on the text', () => {
		expect(scoreText('NumPy', 'numpy')).toBe(0);
	});

	it('treats spaces, dashes, underscores and dots as word separators', () => {
		expect(scoreText('foo_numpy', 'numpy')).toBe(2);
		expect(scoreText('foo.numpy', 'numpy')).toBe(2);
		expect(scoreText('Alice Numeric', 'num')).toBe(2);
	});
});

describe('avatarUrlFromId', () => {
	it('builds a GitHub avatar URL, or null without an id', () => {
		expect(avatarUrlFromId(42)).toBe('https://avatars.githubusercontent.com/u/42?v=4');
		expect(avatarUrlFromId(null)).toBeNull();
	});
});

describe('search', () => {
	it('returns nothing for an empty or whitespace query', () => {
		expect(search(index, '')).toEqual([]);
		expect(search(index, '   ')).toEqual([]);
	});

	it('returns maintainers first, then packages', () => {
		const kinds = search(index, 'numpy').map((r) => r.kind);
		expect(kinds).toEqual([...kinds].sort((a, b) => (a === b ? 0 : a === 'maintainer' ? -1 : 1)));
		expect(kinds).toContain('maintainer');
		expect(kinds).toContain('package');
	});

	it('orders packages by match quality, then index (popularity) order', () => {
		const names = search(index, 'numpy')
			.filter((r) => r.kind === 'package')
			.map((r) => (r.kind === 'package' ? r.name : ''));
		expect(names).toEqual(['numpy', 'numpydoc', 'my-numpy-thing']);
	});

	it('matches maintainers by login or display name', () => {
		const logins = search(index, 'alice')
			.filter((r) => r.kind === 'maintainer')
			.map((r) => (r.kind === 'maintainer' ? r.login : ''));
		expect(logins).toEqual(['numpy-fan']);
	});

	it('carries the display name and avatar URL on maintainer results', () => {
		const [first] = search(index, 'carol');
		expect(first).toEqual({
			kind: 'maintainer',
			login: 'carol-numpy',
			name: '',
			avatarUrl: 'https://avatars.githubusercontent.com/u/33?v=4'
		});
	});

	it('caps results at `limit` per kind', () => {
		const results = search(index, 'num', 1);
		expect(results.filter((r) => r.kind === 'maintainer')).toHaveLength(1);
		expect(results.filter((r) => r.kind === 'package')).toHaveLength(1);
	});

	it('trims and lowercases the query', () => {
		expect(search(index, '  NUMPY  ')).toEqual(search(index, 'numpy'));
	});

	it('returns nothing when nothing matches', () => {
		expect(search(index, 'zzzzzz')).toEqual([]);
	});
});
