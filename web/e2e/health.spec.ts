import { expect, test } from './fixtures';
import { packageList } from './data';

test.describe('health score explainer', () => {
	test('explains the score, its components and the tiers', async ({ page }) => {
		await page.goto('/health');
		await expect(page.getByRole('heading', { name: 'How the health score works' })).toBeVisible();
		await expect(page.getByRole('heading', { name: 'What goes into the score' })).toBeVisible();
		await expect(page.getByRole('heading', { name: 'Dependency exposure' })).toBeVisible();
		await expect(page.getByRole('heading', { name: 'Tiers' })).toBeVisible();
		await expect(page.getByRole('heading', { name: 'Known limitations' })).toBeVisible();
		await expect(page.getByRole('note')).toContainText('an indication, not a verdict');
	});

	test('lists each tier with its badge', async ({ page }) => {
		await page.goto('/health');
		for (const label of ['Active', 'Quiet', 'Could use attention', 'Not scored']) {
			await expect(page.locator('.badge', { hasText: label }).first()).toBeVisible();
		}
	});

	test('fills in the live scoring weights from the data', async ({ page }) => {
		const config = packageList()?.config;
		test.skip(!config, 'this dataset has no scoring config yet');
		await page.goto('/health');
		const table = page.locator('table').first();
		await expect(table.locator('thead')).toContainText('Weight');
		for (const weight of Object.values(config!.weights)) {
			await expect(table).toContainText(`${Math.round(weight * 100)}%`);
		}
	});

	test('is reachable from the question-mark links on other pages', async ({ page }) => {
		test.skip(!packageList(), 'the package list (and its health link) needs health data');
		await page.goto('/packages');
		await page.getByRole('link', { name: 'How is this health score calculated?' }).click();
		await expect(page).toHaveURL(/\/health$/);
		await expect(page.getByRole('heading', { name: 'How the health score works' })).toBeVisible();
	});
});
