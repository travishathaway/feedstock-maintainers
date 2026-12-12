import { expect, MOBILE, test } from './fixtures';
import { findPackage, maintainerOverview, n, packageProfile } from './data';
import { spdxLicenseUrl } from '../src/lib/format';
import { HEALTH_COMPONENT_LABELS, HEALTH_TIER_LABELS } from '../src/lib/health';

// Popular packages are always fetched, so they have a prerendered page.
const [{ name }] = maintainerOverview().popular_packages;
const pkg = packageProfile(name);

test.describe('package profile page', () => {
	test.beforeEach(async ({ page }) => {
		await page.goto(`/packages/${encodeURIComponent(name)}`);
		await expect(page.getByRole('heading', { name, level: 2 })).toBeVisible();
	});

	test('links back to the package statistics', async ({ page }) => {
		await page.getByRole('link', { name: /Package statistics/ }).click();
		await expect(page).toHaveURL(/\/packages$/);
	});

	test('shows the key numbers', async ({ page }) => {
		const cards = page.locator('.d-none.d-md-flex');
		await expect(cards).toContainText(n(pkg.maintainer_count));
		await expect(cards).toContainText('Maintainers');
		await expect(cards).toContainText('Dependent feedstocks');
		await expect(cards).toContainText(
			pkg.dependent_feedstock_count === null ? '—' : n(pkg.dependent_feedstock_count)
		);
		await expect(cards).toContainText(n(pkg.direct_dependencies.length));
		await expect(cards).toContainText('Direct dependencies');
		await expect(cards).toContainText(n(pkg.downloads_last_month));
		await expect(cards).toContainText('Downloads / month');
	});

	test('shows active maintainers and managing teams when known', async ({ page }) => {
		const cards = page.locator('.d-none.d-md-flex');
		if (pkg.active_maintainer_count !== null) {
			await expect(cards).toContainText(`${n(pkg.active_maintainer_count)} active (12mo)`);
		} else {
			await expect(cards).not.toContainText('active (12mo)');
		}
		if (pkg.teams.length > 0) {
			await expect(cards).toContainText(`managed by ${pkg.teams.join(', ')}`);
		}
	});

	test('links to each feedstock on GitHub', async ({ page }) => {
		for (const feedstock of pkg.feedstocks) {
			const link = page.getByRole('link', { name: `${feedstock.name}-feedstock` });
			await expect(link).toHaveAttribute('href', feedstock.url);
			await expect(link).toHaveAttribute('target', '_blank');
		}
	});

	test('shows the license, linked to SPDX only when it is a single identifier', async ({ page }) => {
		test.skip(!pkg.license, 'package has no license');
		const url = spdxLicenseUrl(pkg.license!);
		if (url) {
			await expect(page.getByRole('link', { name: pkg.license! })).toHaveAttribute('href', url);
		} else {
			await expect(page.locator('.badge', { hasText: pkg.license! })).toBeVisible();
		}
	});

	test('shows the health score, tier and every component', async ({ page }) => {
		const card = page.locator('.card', { has: page.getByRole('heading', { name: /^Health/ }) });
		if (!pkg.health) {
			await expect(card).toContainText('there is no score for this package');
			return;
		}
		await expect(card).toContainText(new RegExp(`${pkg.health.score.toFixed(0)}\\s*/\\s*100`));
		await expect(card.locator('.badge').first()).toHaveText(HEALTH_TIER_LABELS[pkg.health.tier]);
		for (const label of Object.values(HEALTH_COMPONENT_LABELS)) {
			await expect(card).toContainText(label);
		}
		await expect(card.locator('.progress')).toHaveCount(4);
		await expect(card.getByRole('link', { name: 'How is this health score calculated?' })).toHaveAttribute(
			'href',
			'/health'
		);
	});

	test('shows when the package was last active', async ({ page }) => {
		await expect(
			page.getByText(pkg.health?.last_activity_at ? 'Last activity' : 'Last updated unknown').first()
		).toBeVisible();
	});

	test('shows the version and platform selectors', async ({ page }) => {
		await expect(page.locator('#package-version-select')).toBeVisible();
		await expect(page.locator('#package-platform-select')).toBeVisible();
	});

	test('shows the About card and the downloads chart', async ({ page }) => {
		await expect(page.getByRole('heading', { name: 'About', exact: true })).toBeVisible();
		await expect(page.getByRole('heading', { name: 'Downloads, last 12 months' })).toBeVisible();
		if (pkg.downloads_monthly.length > 0) {
			await expect(page.locator('canvas').first()).toBeVisible();
		} else {
			await expect(page.getByText('No download data available yet.')).toBeVisible();
		}
	});

	test('lists notable dependents as links', async ({ page }) => {
		const card = page.locator('.card', { has: page.getByRole('heading', { name: 'Notable dependents' }) });
		if (pkg.notable_dependents.length === 0) {
			await expect(card).toContainText('No known notable dependents.');
			return;
		}
		await expect(card.getByRole('link')).toHaveCount(pkg.notable_dependents.length);
		await expect(card.getByRole('link').first()).toHaveAttribute(
			'href',
			`/packages/${encodeURIComponent(pkg.notable_dependents[0])}`
		);
	});

	test('shows the dependency tree card', async ({ page }) => {
		await expect(page.getByRole('heading', { name: 'Dependency tree' })).toBeVisible();
	});
});

test.describe('package profile variants', () => {
	test('a package without health data explains why there is no score', async ({ page }) => {
		const unscored = findPackage((p) => p.health === null);
		test.skip(!unscored, 'every fetched package has health data');
		await page.goto(`/packages/${encodeURIComponent(unscored!.name)}`);
		await expect(page.getByText('there is no score for this package')).toBeVisible();
		await expect(page.getByText('Last updated unknown')).toBeVisible();
	});

	test('a package with several feedstocks says which one was scored', async ({ page }) => {
		const multi = findPackage((p) => p.feedstocks.length > 1 && p.health !== null);
		test.skip(!multi, 'no multi-feedstock package in the fetched sample');
		await page.goto(`/packages/${encodeURIComponent(multi!.name)}`);
		await expect(page.getByText(`scored from ${multi!.health!.feedstock}-feedstock`)).toBeVisible();
	});

	test('a package managed by a team shows the team, not its members', async ({ page }) => {
		const teamed = findPackage((p) => p.teams.length > 0);
		test.skip(!teamed, 'no team-managed package in the fetched sample');
		await page.goto(`/packages/${encodeURIComponent(teamed!.name)}`);
		await expect(page.locator('.d-none.d-md-flex')).toContainText(`managed by ${teamed!.teams.join(', ')}`);
	});

	test('shows an error when the profile cannot be loaded', async ({ page }) => {
		await page.route(`**/data/packages/${encodeURIComponent(name)}.json`, (route) =>
			route.fulfill({ status: 500 })
		);
		await page.goto(`/packages/${encodeURIComponent(name)}`);
		await expect(page.getByText(/Failed to load packages\/.* \(500\)/)).toBeVisible();
	});

	test('pages that were not generated 404', async ({ page }) => {
		const response = await page.goto('/packages/definitely-not-a-real-package-name');
		expect(response?.status()).toBe(404);
	});

	test.describe('on a phone', () => {
		test.use({ viewport: MOBILE });

		test('condenses the key numbers into a table', async ({ page }) => {
			await page.goto(`/packages/${encodeURIComponent(name)}`);
			const table = page.locator('.card.d-md-none');
			await expect(table).toBeVisible();
			await expect(table).toContainText('Dependent feedstocks');
			await expect(table).toContainText(n(pkg.downloads_last_month));
			await expect(page.locator('.d-none.d-md-flex')).toBeHidden();
		});
	});
});
