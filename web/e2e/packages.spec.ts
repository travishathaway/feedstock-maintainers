import { expect, MOBILE, test } from './fixtures';
import { n, packageList, packageOverview } from './data';
import { scoreText } from '../src/lib/search';
import type { PackageListRow } from '../src/lib/site-data';

const overview = packageOverview();
const list = packageList();
const rows: PackageListRow[] = list?.packages ?? [];

const PAGE_SIZE = 50;

/** The page's default "Needs attention" order: lowest health first, then most dependents. */
function defaultOrder(input: PackageListRow[]): PackageListRow[] {
	return [...input].sort(
		(a, b) =>
			a.health_score - b.health_score ||
			(b.dependent_feedstock_count ?? -1) - (a.dependent_feedstock_count ?? -1) ||
			a.name.localeCompare(b.name)
	);
}

test.describe('package statistics page', () => {
	test('shows the heading and introduction', async ({ page }) => {
		await page.goto('/packages');
		await expect(page.getByRole('heading', { name: 'Package statistics', level: 2 })).toBeVisible();
		await expect(page.getByText('Where usage and maintenance capacity are furthest apart')).toBeVisible();
	});

	test('shows the headline numbers as cards on wide screens', async ({ page }) => {
		await page.goto('/packages');
		const cards = page.locator('.d-none.d-md-flex');
		await expect(cards).toContainText(n(overview.stats.package_count));
		await expect(cards).toContainText('Total packages');
		await expect(cards).toContainText(n(overview.stats.packages_le2_maintainers_count));
		await expect(cards).toContainText(`${n(overview.stats.packages_le2_maintainers_pct)}% of all packages`);
		await expect(cards).toContainText('Most depended-on package');
	});

	test('links the most depended-on package to its page', async ({ page }) => {
		const top = overview.stats.most_depended_on;
		test.skip(!top, 'no most-depended-on package in this dataset');
		await page.goto('/packages');
		const card = page.locator('.d-none.d-md-flex .card', { hasText: 'Most depended-on package' });
		await expect(card).toContainText(`${n(top!.transitive_dependents)} feedstocks`);
		await expect(card).toContainText(`${n(top!.maintainer_count)} maintainers`);
		await card.getByRole('link', { name: top!.name }).click();
		await expect(page).toHaveURL(new RegExp(`/packages/${encodeURIComponent(top!.name)}$`));
		await expect(page.getByRole('heading', { name: top!.name, level: 2 })).toBeVisible();
	});

	test.describe('on a phone', () => {
		test.use({ viewport: MOBILE });

		test('condenses the headline numbers into a table', async ({ page }) => {
			await page.goto('/packages');
			const table = page.locator('.card.d-md-none');
			await expect(table).toBeVisible();
			await expect(table).toContainText(n(overview.stats.package_count));
			await expect(table).toContainText('Packages with ≤2 maintainers');
		});
	});

	test('shows an error when the overview data cannot be loaded', async ({ page }) => {
		await page.route('**/data/package-overview.json', (route) => route.fulfill({ status: 500 }));
		await page.goto('/packages');
		await expect(page.getByText('Failed to load package-overview.json (500)')).toBeVisible();
	});

	test('explains that health data is missing when there is none', async ({ page }) => {
		await page.route('**/data/package-list.json', (route) => route.fulfill({ status: 404 }));
		await page.goto('/packages');
		await expect(page.getByText('Package list unavailable')).toBeVisible();
		// The overview cards must survive the list being absent.
		await expect(page.locator('.d-none.d-md-flex')).toContainText(n(overview.stats.package_count));
	});
});

test.describe('tabs', () => {
	test('"All" is selected by default and Inspect is reachable via the tab', async ({ page }) => {
		await page.goto('/packages');
		const all = page.getByRole('button', { name: 'All', exact: true });
		const inspect = page.getByRole('button', { name: 'Inspect', exact: true });
		await expect(all).toHaveClass(/active/);
		await expect(inspect).not.toHaveClass(/active/);

		await inspect.click();
		await expect(inspect).toHaveClass(/active/);
		await expect(page).toHaveURL(/\/packages\?tab=inspect$/);
		await expect(page.getByText('Solve your own environment')).toBeVisible();

		await all.click();
		await expect(all).toHaveClass(/active/);
		await expect(page).toHaveURL(/\/packages$/);
		await expect(page.getByRole('heading', { name: 'Browse packages' })).toBeVisible();
	});

	test('Back and Forward move between tabs', async ({ page }) => {
		await page.goto('/packages');
		const all = page.getByRole('button', { name: 'All', exact: true });
		const inspect = page.getByRole('button', { name: 'Inspect', exact: true });
		await inspect.click();
		await expect(page).toHaveURL(/\/packages\?tab=inspect$/);

		await page.goBack();
		await expect(page).toHaveURL(/\/packages$/);
		await expect(all).toHaveClass(/active/);
		await expect(page.getByRole('heading', { name: 'Browse packages' })).toBeVisible();

		await page.goForward();
		await expect(inspect).toHaveClass(/active/);
		await expect(page.getByText('Solve your own environment')).toBeVisible();
	});

	test('?tab=inspect opens the environment inspector directly', async ({ page }) => {
		test.skip(!list, 'the inspector needs health data');
		await page.goto('/packages?tab=inspect');
		await expect(page.getByRole('button', { name: 'Inspect', exact: true })).toHaveClass(/active/);
		await expect(page.getByText('Solve your own environment')).toBeVisible();
		await expect(page.getByLabel('Match specs or file contents')).toBeVisible();
		await expect(page.getByLabel('Platform')).toBeVisible();
	});

	test('the inspector offers paste, upload and link inputs', async ({ page }) => {
		test.skip(!list, 'the inspector needs health data');
		await page.goto('/packages?tab=inspect');
		await page.getByRole('button', { name: 'Upload' }).click();
		await expect(page.getByLabel('environment.yml or pixi.toml')).toBeAttached();
		await page.getByRole('button', { name: 'Link' }).click();
		await expect(page.getByLabel('Link to a file')).toBeVisible();
		await expect(page.getByText('GitHub file links are converted to raw links.')).toBeVisible();
		await page.getByRole('button', { name: 'Paste' }).click();
		await expect(page.getByLabel('Match specs or file contents')).toBeVisible();
	});
});

test.describe('package list', () => {
	test.skip(!list, 'this dataset has no health data (package-list.json) yet');

	type Page = import('@playwright/test').Page;
	// Scoped to the list's card: the headline-number table for phones is also a (hidden) table.
	const list_ = (page: Page) => page.locator('.card', { has: page.locator('#package-filter-query') });
	const status = (page: Page) => list_(page).locator('p.small', { hasText: /\d+ of [\d,]+ packages/ });
	const bodyRows = (page: Page) => list_(page).locator('tbody tr');

	test.beforeEach(async ({ page }) => {
		await page.goto('/packages');
		await expect(page.getByRole('heading', { name: 'Browse packages' })).toBeVisible();
	});

	test('counts every package and shows the first page', async ({ page }) => {
		await expect(status(page)).toContainText(`${n(rows.length)} of ${n(rows.length)} packages`);
		await expect(bodyRows(page)).toHaveCount(Math.min(PAGE_SIZE, rows.length));
	});

	test('has the expected columns', async ({ page }) => {
		const headers = list_(page).locator('thead th');
		await expect(headers).toContainText([
			'Package',
			'Last updated',
			'Active maint.',
			'Listed maint.',
			'Dependents',
			'Health'
		]);
		await expect(page.getByRole('link', { name: 'How is this health score calculated?' })).toHaveAttribute(
			'href',
			'/health'
		);
	});

	test('defaults to the "needs attention" order', async ({ page }) => {
		const expected = defaultOrder(rows).slice(0, 3).map((r) => r.name);
		for (const [i, name] of expected.entries()) {
			await expect(bodyRows(page).nth(i).locator('td').first()).toContainText(name);
		}
	});

	test('each row shows its health score and status label', async ({ page }) => {
		const [first] = defaultOrder(rows);
		const row = bodyRows(page).first();
		await expect(row).toContainText(first.health_score.toFixed(0));
		await expect(row.locator('.badge')).toHaveCount(1);
		await expect(row).toContainText(n(first.maintainer_count));
		await expect(row.getByRole('link', { name: first.name, exact: true })).toHaveAttribute(
			'href',
			`/packages/${encodeURIComponent(first.name)}`
		);
	});

	test('filters by name', async ({ page }) => {
		const query = rows[0].name.slice(0, 3).toLowerCase();
		const expected = rows.filter((r) => scoreText(r.name, query) !== null);
		await page.getByLabel('Filter by name').fill(query);
		await expect(status(page)).toContainText(`${n(expected.length)} of ${n(rows.length)} packages`);
		await expect(bodyRows(page)).toHaveCount(Math.min(PAGE_SIZE, expected.length));
	});

	test('says so when no package matches', async ({ page }) => {
		await page.getByLabel('Filter by name').fill('zzzz-no-such-package-zzzz');
		await expect(page.getByText('No packages match these filters.')).toBeVisible();
		await expect(status(page)).toContainText(`0 of ${n(rows.length)} packages`);
	});

	test('filters by status', async ({ page }) => {
		const tiers = [...new Set(rows.map((r) => r.health_tier))];
		for (const tier of tiers) {
			const label = { active: 'Active', quiet: 'Quiet', needs_attention: 'Could use attention', exempt: 'Not scored' }[tier];
			const expected = rows.filter((r) => r.health_tier === tier).length;
			await page.getByLabel('Status').selectOption({ label });
			await expect(status(page)).toContainText(`${n(expected)} of ${n(rows.length)} packages`);
			await expect(bodyRows(page).first().locator('.badge')).toHaveText(label);
		}
	});

	test('filters to transitive-only dependencies', async ({ page }) => {
		const expected = rows.filter((r) => r.transitive_only_ratio !== null && r.transitive_only_ratio >= 0.9);
		await page.getByLabel('Transitive dependencies only').check();
		await expect(status(page)).toContainText(`${n(expected.length)} of ${n(rows.length)} packages`);
		await expect(status(page)).toContainText('at least 90% of dependents reach them only indirectly');
		await page.getByLabel('Transitive dependencies only').uncheck();
		await expect(status(page)).toContainText(`${n(rows.length)} of ${n(rows.length)} packages`);
	});

	test('sorts by downloads', async ({ page }) => {
		const top = [...rows].sort((a, b) => b.downloads_last_month - a.downloads_last_month)[0];
		await page.getByLabel('Sort by').selectOption({ label: 'Downloads (most first)' });
		await expect(bodyRows(page).first().locator('td').first()).toContainText(top.name);
	});

	test('sorts by listed maintainers, fewest first', async ({ page }) => {
		const fewest = Math.min(...rows.map((r) => r.maintainer_count));
		await page.getByLabel('Sort by').selectOption({ label: 'Listed maintainers (fewest first)' });
		await expect(bodyRows(page).first().locator('td').nth(3)).toHaveText(n(fewest));
	});

	test('"Show more" reveals the next page and resets when filters change', async ({ page }) => {
		test.skip(rows.length <= PAGE_SIZE, 'the list fits on one page');
		const more = page.getByRole('button', { name: /^Show more/ });
		await expect(more).toContainText(`${n(rows.length - PAGE_SIZE)} remaining`);
		await more.click();
		await expect(bodyRows(page)).toHaveCount(Math.min(2 * PAGE_SIZE, rows.length));

		await page.getByLabel('Sort by').selectOption({ label: 'Downloads (most first)' });
		await expect(bodyRows(page)).toHaveCount(PAGE_SIZE);
	});
});
