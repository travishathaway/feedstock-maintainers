import { expect, MOBILE, test } from './fixtures';
import { fetchedMaintainers, searchIndex } from './data';

const index = searchIndex();
const popularPackage = index.packages[0];
// The index is sorted by popularity and the CLI always fetches the top profiles, so these
// resolve to real, prerendered pages.
const [popularLogin, popularName] = index.maintainers.find(([login]) =>
	fetchedMaintainers().includes(login)
)!;

test.describe('search (wide screens)', () => {
	test.beforeEach(async ({ page }) => {
		await page.goto('/');
	});

	const box = (page: import('@playwright/test').Page) =>
		page.getByRole('combobox', { name: 'Search maintainers or packages' });

	test('finds packages as you type', async ({ page }) => {
		await box(page).fill(popularPackage);
		const option = page.getByRole('option').filter({ hasText: popularPackage }).first();
		await expect(option).toBeVisible();
		await expect(page.getByRole('listbox')).toBeVisible();
	});

	test('finds maintainers by login and shows the kind of result', async ({ page }) => {
		await box(page).fill(popularLogin);
		const option = page.getByRole('option').filter({ hasText: popularLogin });
		await expect(option.first()).toBeVisible();
		await expect(option.first()).toContainText('Maintainer');
	});

	test('finds maintainers by display name', async ({ page }) => {
		test.skip(!popularName, 'top maintainer has no display name');
		await box(page).fill(popularName.toLowerCase());
		await expect(
			page.getByRole('option').filter({ hasText: `@${popularLogin}` }).first()
		).toBeVisible();
	});

	test('shows no more than five results per kind', async ({ page }) => {
		await box(page).fill('a');
		await expect(page.getByRole('option').first()).toBeVisible();
		expect(await page.getByRole('option').count()).toBeLessThanOrEqual(10);
	});

	test('reports when nothing matches', async ({ page }) => {
		await box(page).fill('zzzz-no-such-thing-zzzz');
		await expect(page.getByText('No matches for “zzzz-no-such-thing-zzzz”.')).toBeVisible();
	});

	test('clicking a package result opens its page', async ({ page }) => {
		await box(page).fill(popularPackage);
		await page.getByRole('option').filter({ hasText: popularPackage }).filter({ hasText: 'Package' }).first().click();
		await expect(page).toHaveURL(/\/packages\//);
	});

	test('keyboard: arrows move the highlight, Enter opens the result', async ({ page }) => {
		const input = box(page);
		await input.fill(popularLogin);
		const options = page.getByRole('option');
		await expect(options.first()).toHaveAttribute('aria-selected', 'true');
		if ((await options.count()) > 1) {
			await input.press('ArrowDown');
			await expect(options.nth(1)).toHaveAttribute('aria-selected', 'true');
			await input.press('ArrowUp');
			await expect(options.first()).toHaveAttribute('aria-selected', 'true');
		}
		await input.press('Enter');
		await expect(page).toHaveURL(/\/(maintainers|packages)\//);
	});

	test('picking a maintainer result opens their profile and clears the search', async ({ page }) => {
		const input = box(page);
		await input.fill(popularLogin);
		await page.getByRole('option').filter({ hasText: 'Maintainer' }).filter({ hasText: popularLogin }).first().click();
		await expect(page).toHaveURL(new RegExp(`/maintainers/${encodeURIComponent(popularLogin)}$`));
		await expect(page.getByRole('heading', { name: `@${popularLogin}` })).toBeVisible();
		await expect(input).toHaveValue('');
	});

	test('the clear button empties the field and hides results', async ({ page }) => {
		const input = box(page);
		await input.fill(popularPackage);
		await expect(page.getByRole('listbox')).toBeVisible();
		await page.getByRole('button', { name: 'Clear search' }).click();
		await expect(input).toHaveValue('');
		await expect(page.getByRole('listbox')).toBeHidden();
	});

	test('the search index is only fetched once the field is used', async ({ page }) => {
		const requests: string[] = [];
		page.on('request', (r) => r.url().includes('search-index.json') && requests.push(r.url()));
		await page.goto('/packages');
		await page.waitForLoadState('networkidle');
		expect(requests).toHaveLength(0);
		await box(page).focus();
		await expect.poll(() => requests.length).toBe(1);
	});

	test('says so when the search index cannot be loaded', async ({ page }) => {
		await page.route('**/data/search-index.json', (route) => route.fulfill({ status: 500 }));
		await page.goto('/');
		await box(page).fill('numpy');
		await expect(page.getByText('Search is unavailable right now.')).toBeVisible();
	});
});

test.describe('search (phones)', () => {
	test.use({ viewport: MOBILE });

	test('the inline field is replaced by a button that opens a modal', async ({ page }) => {
		await page.goto('/');
		await expect(page.getByRole('combobox')).toHaveCount(0);
		await page.getByRole('button', { name: 'Search', exact: true }).click();
		const dialog = page.getByRole('dialog', { name: 'Search' });
		await expect(dialog).toBeVisible();
		await expect(dialog.getByRole('combobox')).toBeFocused();
	});

	test('searching in the modal and picking a result navigates', async ({ page }) => {
		await page.goto('/');
		await page.getByRole('button', { name: 'Search', exact: true }).click();
		const dialog = page.getByRole('dialog', { name: 'Search' });
		await dialog.getByRole('combobox').fill(popularPackage);
		await dialog.getByRole('option').filter({ hasText: popularPackage }).filter({ hasText: 'Package' }).first().click();
		await expect(page).toHaveURL(/\/packages\//);
		await expect(dialog).toBeHidden();
	});

	test('Cancel and Escape close the modal', async ({ page }) => {
		await page.goto('/');
		const open = () => page.getByRole('button', { name: 'Search', exact: true }).click();
		const dialog = page.getByRole('dialog', { name: 'Search' });

		await open();
		await dialog.getByRole('button', { name: 'Cancel' }).click();
		await expect(dialog).toBeHidden();

		await open();
		await dialog.getByRole('combobox').press('Escape');
		await expect(dialog).toBeHidden();
	});
});
