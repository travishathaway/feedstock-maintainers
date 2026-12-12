import { expect, test } from './fixtures';
import { maintainerOverview } from './data';

test.describe('site chrome', () => {
	test('has the site title and favicon', async ({ page }) => {
		await page.goto('/');
		await expect(page).toHaveTitle('conda-forge/feedstock-maintainers');
		await expect(page.locator('link[rel="icon"]')).toHaveCount(1);
	});

	test('navbar links to the two sections and the logo links home', async ({ page }) => {
		await page.goto('/');
		const nav = page.locator('nav.navbar');
		await expect(nav.getByRole('link', { name: 'Maintainers', exact: true })).toHaveAttribute('href', '/');
		await expect(nav.getByRole('link', { name: 'Packages' })).toHaveAttribute('href', '/packages');
		await expect(nav.locator('a.navbar-brand')).toHaveAttribute('href', '/');
		await expect(nav.getByAltText('conda-forge')).toBeVisible();
	});

	test('navbar has external links that open in a new tab', async ({ page }) => {
		await page.goto('/');
		const github = page.getByRole('link', { name: /View on GitHub/ });
		await expect(github).toHaveAttribute('href', /^https:\/\/github\.com\//);
		await expect(github).toHaveAttribute('target', '_blank');
		const forge = page.getByRole('link', { name: /conda-forge\.org/ }).first();
		await expect(forge).toHaveAttribute('href', 'https://conda-forge.org');
		await expect(forge).toHaveAttribute('target', '_blank');
	});

	test('the active section is highlighted', async ({ page }) => {
		const nav = page.locator('nav.navbar');
		const maintainers = nav.getByRole('link', { name: 'Maintainers', exact: true });
		const packages = nav.getByRole('link', { name: 'Packages' });

		await page.goto('/');
		await expect(maintainers).toHaveClass(/text-primary/);
		await expect(packages).not.toHaveClass(/text-primary/);

		await page.goto('/packages');
		await expect(packages).toHaveClass(/text-primary/);
		await expect(maintainers).not.toHaveClass(/text-primary/);
	});

	test('maintainer profiles keep the Maintainers section highlighted', async ({ page }) => {
		const [{ login }] = maintainerOverview().top_maintainers;
		await page.goto(`/maintainers/${login}`);
		await expect(
			page.locator('nav.navbar').getByRole('link', { name: 'Maintainers', exact: true })
		).toHaveClass(/text-primary/);
	});

	test('navigating with the navbar works client-side', async ({ page }) => {
		await page.goto('/');
		await page.locator('nav.navbar').getByRole('link', { name: 'Packages' }).click();
		await expect(page).toHaveURL(/\/packages$/);
		await expect(page.getByRole('heading', { name: 'Package statistics' })).toBeVisible();
		await page.locator('nav.navbar').getByRole('link', { name: 'Maintainers', exact: true }).click();
		await expect(page).toHaveURL(/\/$/);
		await expect(page.getByRole('heading', { name: 'Maintainer statistics' })).toBeVisible();
	});

	test('footer shows conda-forge links', async ({ page }) => {
		await page.goto('/');
		const footer = page.locator('footer');
		await expect(footer).toBeVisible();
		await expect(footer.locator('a[href^="https://conda-forge.org/"]').first()).toBeVisible();
		await expect(footer.locator('a[href="https://github.com/conda-forge"]')).toBeVisible();
	});

	test('unknown routes 404', async ({ page }) => {
		const response = await page.goto('/this/route/does/not/exist');
		expect(response?.status()).toBe(404);
	});
});
