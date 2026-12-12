import { describe, expect, it, vi } from 'vitest';

vi.mock('$app/navigation', () => ({ pushState: vi.fn() }));
vi.mock('$app/state', () => ({ page: {} }));

const { parseTab, tabHref } = await import('./tabs');

const TABS = ['overview', 'feedstocks', 'prs'] as const;

describe('parseTab', () => {
	it('defaults to the first tab without a parameter', () => {
		expect(parseTab('', TABS)).toBe('overview');
	});

	it('reads a known tab', () => {
		expect(parseTab('?tab=prs', TABS)).toBe('prs');
	});

	it('ignores unknown tabs', () => {
		expect(parseTab('?tab=nope', TABS)).toBe('overview');
	});
});

describe('tabHref', () => {
	it('sets the parameter for a non-default tab, keeping others', () => {
		const url = tabHref(new URL('https://x.test/m/a?q=1'), 'feedstocks', TABS);
		expect(url.search).toBe('?q=1&tab=feedstocks');
	});

	it('drops the parameter for the default tab', () => {
		const url = tabHref(new URL('https://x.test/m/a?tab=prs'), 'overview', TABS);
		expect(url.search).toBe('');
	});
});
