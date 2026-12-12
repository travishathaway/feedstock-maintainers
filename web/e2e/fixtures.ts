import { test as base, expect } from '@playwright/test';

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]']);

/**
 * Every test blocks requests to anything but the preview server, so results never depend on
 * third parties (GitHub avatars, the prefix.dev conda repodata the package page queries, ...) and
 * pages must cope with those failing. Uncaught page exceptions fail the test they happen in.
 */
export const test = base.extend<{ pageErrors: Error[] }>({
	pageErrors: [
		async ({ page }, use) => {
			const errors: Error[] = [];
			page.on('pageerror', (error) => errors.push(error));
			await page.route(
				(url) => !LOCAL_HOSTS.has(url.hostname),
				(route) => route.abort()
			);
			await use(errors);
			expect(errors, 'uncaught exceptions in the page').toEqual([]);
		},
		{ auto: true }
	]
});

export { expect };

/** Phone-sized viewport, below Bootstrap's `md` (768px) and `lg` (992px) breakpoints. */
export const MOBILE = { width: 390, height: 844 };
