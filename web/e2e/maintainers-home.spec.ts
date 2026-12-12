import { expect, MOBILE, test } from './fixtures';
import { maintainerOverview, n, tryReadData } from './data';
import type { MaintainerCountryCount } from '../src/lib/countries';

const overview = maintainerOverview();
const { stats } = overview;

test.describe('maintainer statistics page', () => {
	test('shows the heading and introduction', async ({ page }) => {
		await page.goto('/');
		await expect(page.getByRole('heading', { name: 'Maintainer statistics', level: 2 })).toBeVisible();
		await expect(page.getByText('Who keeps conda-forge running')).toBeVisible();
	});

	test('shows the headline numbers as cards on wide screens', async ({ page }) => {
		await page.goto('/');
		const cards = page.locator('.d-none.d-md-flex');
		await expect(cards).toBeVisible();
		await expect(cards).toContainText(n(stats.maintainer_count));
		await expect(cards).toContainText(`Across ${n(stats.feedstock_count)} feedstocks`);
		await expect(cards).toContainText(n(stats.feedstock_count));
		await expect(cards).toContainText('Live feedstocks on conda-forge');
		await expect(cards).toContainText(n(stats.avg_maintainers_per_feedstock));
		await expect(cards).toContainText(`Median is ${n(stats.median_maintainers_per_feedstock)}`);
		await expect(cards).toContainText(n(stats.single_maintainer_feedstock_count));
		await expect(cards).toContainText(`${n(stats.single_maintainer_feedstock_pct)}% of all feedstocks`);
		await expect(page.locator('.card.d-md-none')).toBeHidden();
	});

	test.describe('on a phone', () => {
		test.use({ viewport: MOBILE });

		test('condenses the headline numbers into a table', async ({ page }) => {
			await page.goto('/');
			const table = page.locator('.card.d-md-none');
			await expect(table).toBeVisible();
			await expect(table).toContainText('Maintainers');
			await expect(table).toContainText(n(stats.maintainer_count));
			await expect(table).toContainText('Single maintainer feedstocks');
			await expect(table).toContainText(`${n(stats.single_maintainer_feedstock_pct)}% of all feedstocks`);
			await expect(page.locator('.d-none.d-md-flex')).toBeHidden();
		});
	});

	test('lists the top maintainers in rank order with their feedstock counts', async ({ page }) => {
		await page.goto('/');
		const card = page.locator('.card', { hasText: 'Top maintainers by feedstocks managed' });
		const rows = card.locator('tbody tr');
		await expect(rows).toHaveCount(overview.top_maintainers.length);
		for (const [i, maintainer] of overview.top_maintainers.entries()) {
			const row = rows.nth(i);
			await expect(row.locator('.badge').first()).toHaveText(String(i + 1));
			await expect(row).toContainText(`@${maintainer.login}`);
			await expect(row.locator('td').last()).toHaveText(n(maintainer.feedstock_count));
		}
	});

	test('links named top maintainers to their profile', async ({ page }) => {
		const named = overview.top_maintainers.find((m) => m.name);
		test.skip(!named, 'no named maintainer in the top list of this dataset');
		await page.goto('/');
		await page.getByRole('link', { name: `@${named!.login}`, exact: true }).first().click();
		await expect(page).toHaveURL(new RegExp(`/maintainers/${encodeURIComponent(named!.login)}$`));
		await expect(page.getByRole('heading', { name: `@${named!.login}` })).toBeVisible();
	});

	test('lists the most popular packages with downloads, maintainers and top maintainer', async ({
		page
	}) => {
		await page.goto('/');
		const card = page.locator('.card', { hasText: 'Most popular packages' });
		const rows = card.locator('tbody tr');
		await expect(rows).toHaveCount(overview.popular_packages.length);
		for (const [i, pkg] of overview.popular_packages.entries()) {
			const row = rows.nth(i);
			await expect(row.getByRole('link', { name: pkg.name, exact: true })).toHaveAttribute(
				'href',
				`/packages/${encodeURIComponent(pkg.name)}`
			);
			await expect(row).toContainText(n(pkg.downloads_last_month));
			if (pkg.top_maintainer_login) {
				await expect(row.getByRole('link', { name: `@${pkg.top_maintainer_login}` })).toHaveAttribute(
					'href',
					`/maintainers/${encodeURIComponent(pkg.top_maintainer_login)}`
				);
			} else {
				await expect(row.locator('td').last()).toHaveText('—');
			}
		}
	});

	test('links a popular package to its profile page', async ({ page }) => {
		const [{ name }] = overview.popular_packages;
		await page.goto('/');
		await page.locator('.card', { hasText: 'Most popular packages' }).getByRole('link', { name, exact: true }).click();
		await expect(page).toHaveURL(new RegExp(`/packages/${encodeURIComponent(name)}$`));
		await expect(page.getByRole('heading', { name, level: 2 })).toBeVisible();
	});

	test('shows the maintainers-by-country section', async ({ page }) => {
		const countries = tryReadData<MaintainerCountryCount[]>('maintainer-countries.json');
		test.skip(!countries?.length, 'this dataset has no maintainer-countries.json');
		await page.goto('/');
		await expect(page.getByRole('heading', { name: 'Maintainers by country*' })).toBeVisible();
		await expect(page.getByText('Countries represented')).toBeVisible();
		await expect(page.getByText('Outside U.S.', { exact: true })).toBeVisible();
		await expect(page.getByText('Outside U.S./Europe')).toBeVisible();
		await expect(page.getByText(String(countries!.length), { exact: true }).first()).toBeVisible();
	});

	test('draws the maintainer growth chart', async ({ page }) => {
		await page.goto('/');
		await expect(page.getByRole('heading', { name: 'Maintainer growth since 2016' })).toBeVisible();
		const chart = page.locator('canvas').last();
		await expect(chart).toBeVisible();
		await expect.poll(async () => (await chart.boundingBox())?.height ?? 0).toBeGreaterThan(50);
	});

	test('shows an error when the overview data cannot be loaded', async ({ page }) => {
		await page.route('**/data/maintainer-overview.json', (route) => route.fulfill({ status: 500 }));
		await page.goto('/');
		await expect(page.getByText('Failed to load maintainer-overview.json (500)')).toBeVisible();
	});
});
