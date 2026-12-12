import { expect, MOBILE, test } from './fixtures';
import { findMaintainer, maintainerOverview, maintainerProfile, n } from './data';
import type { MaintainerOpenPr, MaintainerProfile } from '../src/lib/site-data';

const VISIBLE_PACKAGES = 8;

// Top maintainers are always fetched, so they have a prerendered page.
const [{ login }] = maintainerOverview().top_maintainers;
const profile = maintainerProfile(login);

const url = (l: string) => `/maintainers/${encodeURIComponent(l)}`;

test.describe('maintainer profile page', () => {
	test.beforeEach(async ({ page }) => {
		await page.goto(url(login));
		await expect(page.getByRole('heading', { name: `@${login}` })).toBeVisible();
	});

	test('links back to the maintainer statistics', async ({ page }) => {
		await page.getByRole('link', { name: /Maintainer statistics/ }).click();
		await expect(page).toHaveURL(/\/$/);
		await expect(page.getByRole('heading', { name: 'Maintainer statistics' })).toBeVisible();
	});

	test('shows the header and the key numbers', async ({ page }) => {
		await expect(page.getByText('Maintains conda-forge feedstocks')).toBeVisible();
		const cards = page.locator('.d-none.d-md-flex');
		await expect(cards).toContainText(n(profile.feedstock_count));
		await expect(cards).toContainText('Feedstocks maintained');
		await expect(cards).toContainText(n(profile.co_maintainer_count));
		await expect(cards).toContainText('Co-maintainers');
	});

	test('shows who they share the most feedstocks with', async ({ page }) => {
		const cards = page.locator('.d-none.d-md-flex');
		if (profile.most_shared_with) {
			await expect(cards).toContainText(`@${profile.most_shared_with.login}`);
			await expect(cards).toContainText(n(profile.most_shared_with.shared_feedstocks));
		} else {
			await expect(cards).toContainText('Most shared with');
		}
	});

	test('lists the feedstocks they maintain, collapsed to the first few', async ({ page }) => {
		const card = page.locator('.card', { has: page.getByRole('heading', { name: 'Feedstocks maintained' }) });
		const links = card.locator('a.badge');
		await expect(links).toHaveCount(Math.min(VISIBLE_PACKAGES, profile.packages.length));
		await expect(links.first()).toHaveText(profile.packages[0]);
		await expect(links.first()).toHaveAttribute('href', `/packages/${encodeURIComponent(profile.packages[0])}`);
	});

	test('expands and collapses the feedstock list', async ({ page }) => {
		test.skip(profile.packages.length <= VISIBLE_PACKAGES, 'few enough feedstocks to need no toggle');
		const card = page.locator('.card', { has: page.getByRole('heading', { name: 'Feedstocks maintained' }) });
		await card.getByRole('button', { name: `+${profile.packages.length - VISIBLE_PACKAGES} more feedstocks` }).click();
		await expect(card.locator('a.badge')).toHaveCount(profile.packages.length);
		await card.getByRole('button', { name: 'Show fewer' }).click();
		await expect(card.locator('a.badge')).toHaveCount(VISIBLE_PACKAGES);
	});

	test('lists co-maintainers with their shared feedstock counts', async ({ page }) => {
		const card = page.locator('.card', { has: page.getByRole('heading', { name: 'Co-maintainers' }) });
		if (profile.co_maintainers.length === 0) {
			await expect(card).toContainText('No co-maintainers yet.');
			return;
		}
		const badges = card.locator('.badge');
		await expect(badges).toHaveCount(profile.co_maintainers.length);
		const first = profile.co_maintainers[0];
		await expect(badges.first()).toContainText(`@${first.login}`);
		await expect(badges.first()).toContainText(n(first.shared_feedstocks));
	});

	test('co-maintainers with a profile link to it', async ({ page }) => {
		const named = profile.co_maintainers.find((c) => c.name);
		test.skip(!named, 'no co-maintainer with a profile');
		await expect(page.locator(`a.badge[href="${url(named!.login)}"]`)).toHaveCount(1);
	});

	test('draws the collaboration network when there are co-maintainers', async ({ page }) => {
		test.skip(profile.co_maintainers.length === 0, 'no co-maintainers');
		await expect(page.getByRole('heading', { name: 'Collaboration network' })).toBeVisible();
		await expect(page.getByText(`People who co-maintain at least one feedstock with @${login}`)).toBeVisible();
		await expect(page.locator('canvas').first()).toBeAttached();
	});

	test('navigating between profiles loads the new one', async ({ page }) => {
		const other = profile.co_maintainers.find((c) => c.name && c.login !== login);
		test.skip(!other, 'no linked co-maintainer to navigate to');
		await page.locator(`a.badge[href="${url(other!.login)}"]`).click();
		await expect(page).toHaveURL(new RegExp(`${url(other!.login)}$`));
		await expect(page.getByRole('heading', { name: `@${other!.login}` })).toBeVisible();
	});
});

test.describe('maintainer profile variants', () => {
	test('a maintainer with no co-maintainers has no network section', async ({ page }) => {
		const solo = findMaintainer((p) => p.co_maintainer_count === 0);
		test.skip(!solo, 'every fetched maintainer has co-maintainers');
		await page.goto(url(solo!.login));
		await expect(page.getByText('No co-maintainers yet.')).toBeVisible();
		await expect(page.getByRole('heading', { name: 'Collaboration network' })).toHaveCount(0);
		await expect(page.locator('.d-none.d-md-flex')).toContainText('Most shared with');
	});

	test('shows an error when the profile cannot be loaded', async ({ page }) => {
		await page.route(`**/data/maintainers/${encodeURIComponent(login)}.json`, (route) =>
			route.fulfill({ status: 500 })
		);
		await page.goto(url(login));
		await expect(page.getByText(/Failed to load maintainers\/.* \(500\)/)).toBeVisible();
	});

	test('pages that were not generated 404', async ({ page }) => {
		const response = await page.goto('/maintainers/definitely-not-a-real-login');
		expect(response?.status()).toBe(404);
	});

	test.describe('on a phone', () => {
		test.use({ viewport: MOBILE });

		test('condenses the key numbers into a table', async ({ page }) => {
			await page.goto(url(login));
			const table = page.locator('.card.d-md-none');
			await expect(table).toBeVisible();
			await expect(table).toContainText('Feedstocks maintained');
			await expect(table).toContainText(n(profile.feedstock_count));
			await expect(page.locator('.d-none.d-md-flex')).toBeHidden();
		});
	});
});

// ── Open pull requests ───────────────────────────────────────────────────────
// The live dataset may not carry an open-PR snapshot (it is a recent addition), so these tests
// take the real profile and overlay a PR list on it, exercising the real component and page.

const NOW = Date.now();
const iso = (daysAgo: number) => new Date(NOW - daysAgo * 86_400_000).toISOString();
const pr = (over: Partial<MaintainerOpenPr> & Pick<MaintainerOpenPr, 'feedstock' | 'number'>): MaintainerOpenPr => ({
	title: `Update ${over.feedstock}`,
	author: 'some-contributor',
	author_is_bot: false,
	kind: 'human',
	created_at: iso(10),
	updated_at: iso(2),
	ci_status: 'success',
	downloads_last_month: 1000,
	dependent_feedstock_count: 5,
	...over
});

const PRS: MaintainerOpenPr[] = [
	pr({ feedstock: 'alpha', number: 1, downloads_last_month: 5000, dependent_feedstock_count: 1, updated_at: iso(1) }),
	pr({ feedstock: 'beta', number: 2, kind: 'version_update', author: 'regro-cf-autotick-bot', author_is_bot: true, downloads_last_month: 9000, dependent_feedstock_count: 50, ci_status: 'failure', updated_at: iso(30), created_at: iso(40) }),
	pr({ feedstock: 'gamma', number: 3, kind: 'migration', author: 'regro-cf-autotick-bot', author_is_bot: true, downloads_last_month: 100, dependent_feedstock_count: null, ci_status: null, updated_at: iso(5) }),
	pr({ feedstock: 'alpha', number: 4, kind: 'draft', downloads_last_month: 5000, dependent_feedstock_count: 1, ci_status: 'pending', title: 'WIP: rework build', updated_at: iso(3) }),
	pr({ feedstock: 'delta', number: 5, author: null, ci_status: 'failure', downloads_last_month: 20, dependent_feedstock_count: 0, updated_at: iso(60), created_at: iso(90) })
];

async function openWithPrs(
	page: import('@playwright/test').Page,
	prs: MaintainerOpenPr[] | null,
	fetchedAt: string | null = iso(0)
) {
	await page.route(`**/data/maintainers/${encodeURIComponent(login)}.json`, async (route) => {
		const body: MaintainerProfile = { ...profile, open_prs: prs, open_prs_fetched_at: fetchedAt };
		await route.fulfill({ json: body });
	});
	await page.goto(url(login));
	await expect(page.getByRole('heading', { name: `@${login}` })).toBeVisible();
}

test.describe('open pull requests', () => {
	const card = (page: import('@playwright/test').Page) =>
		page.locator('.card', { has: page.getByRole('heading', { name: 'Open pull requests' }) });
	const rows = (page: import('@playwright/test').Page) => card(page).locator('tbody tr');

	test('is absent when no snapshot has been collected', async ({ page }) => {
		await openWithPrs(page, null, null);
		await expect(page.getByRole('heading', { name: 'Open pull requests' })).toHaveCount(0);
	});

	test('says so when nothing is open', async ({ page }) => {
		await openWithPrs(page, []);
		await expect(card(page)).toContainText(`No open pull requests on the feedstocks @${login} maintains.`);
	});

	test('summarises the snapshot', async ({ page }) => {
		await openWithPrs(page, PRS);
		await expect(card(page)).toContainText('Snapshot taken today');
		await expect(card(page)).toContainText(`5 open across 4 of @${login}'s feedstocks`);
		await expect(card(page)).toContainText('2 from contributors');
		await expect(card(page)).toContainText('2 with failing CI');
	});

	test('lists every PR with links to GitHub, kind badges, CI status and numbers', async ({ page }) => {
		await openWithPrs(page, PRS);
		await expect(rows(page)).toHaveCount(5);
		// Default order: most downloaded feedstock first.
		await expect(rows(page).first()).toContainText('beta');
		await expect(rows(page).first().getByRole('link', { name: /#2/ })).toHaveAttribute(
			'href',
			'https://github.com/conda-forge/beta-feedstock/pull/2'
		);
		await expect(rows(page).first()).toContainText('Version update');
		await expect(rows(page).first()).toContainText('Failing');
		await expect(rows(page).first()).toContainText('9,000');
		await expect(rows(page).first().getByRole('link', { name: '@regro-cf-autotick-bot' })).toHaveAttribute(
			'href',
			'https://github.com/regro-cf-autotick-bot'
		);
		await expect(card(page).getByText('deleted account')).toBeVisible();
	});

	test('shows a dash for PRs without checks or dependency data', async ({ page }) => {
		await openWithPrs(page, PRS);
		const gamma = rows(page).filter({ hasText: 'gamma' });
		await expect(gamma.locator('td').nth(5)).toHaveText('—');
		await expect(gamma.locator('td').nth(7)).toHaveText('—');
	});

	test('filters by text (feedstock or title)', async ({ page }) => {
		await openWithPrs(page, PRS);
		await card(page).getByLabel('Filter').fill('alpha');
		await expect(rows(page)).toHaveCount(2);
		await card(page).getByLabel('Filter').fill('rework');
		await expect(rows(page)).toHaveCount(1);
		await card(page).getByLabel('Filter').fill('nothing-matches-this');
		await expect(card(page)).toContainText('No pull requests match these filters.');
	});

	test('filters by kind', async ({ page }) => {
		await openWithPrs(page, PRS);
		await card(page).getByLabel('Kind').selectOption({ label: 'Draft' });
		await expect(rows(page)).toHaveCount(1);
		await expect(rows(page).first()).toContainText('alpha');
	});

	test('filters by CI status', async ({ page }) => {
		await openWithPrs(page, PRS);
		await card(page).getByLabel('CI').selectOption({ label: 'Failing' });
		await expect(rows(page)).toHaveCount(2);
		await card(page).getByLabel('CI').selectOption({ label: 'No checks' });
		await expect(rows(page)).toHaveCount(1);
		await expect(rows(page).first()).toContainText('gamma');
	});

	test('sorts by dependents, name and age', async ({ page }) => {
		await openWithPrs(page, PRS);
		const sort = card(page).getByLabel('Sort by');

		await sort.selectOption({ label: 'Most dependents first' });
		await expect(rows(page).first()).toContainText('beta');
		await expect(rows(page).last()).toContainText('gamma'); // missing values sort last

		await sort.selectOption({ label: 'Feedstock name (A–Z)' });
		await expect(rows(page).first()).toContainText('alpha');
		await expect(rows(page).last()).toContainText('gamma');

		await sort.selectOption({ label: 'Least recently updated' });
		await expect(rows(page).first()).toContainText('delta');

		await sort.selectOption({ label: 'Oldest first' });
		await expect(rows(page).first()).toContainText('delta');

		await sort.selectOption({ label: 'Recently updated' });
		await expect(rows(page).first().getByRole('link', { name: /#1/ })).toBeVisible();
	});

	test('pages through long lists', async ({ page }) => {
		const many = Array.from({ length: 120 }, (_, i) => pr({ feedstock: `feedstock-${i}`, number: i + 1 }));
		await openWithPrs(page, many);
		await expect(rows(page)).toHaveCount(25);
		await card(page).getByRole('button', { name: /Show more \(95 remaining\)/ }).click();
		await expect(rows(page)).toHaveCount(50);
		await card(page).getByRole('button', { name: /Show more \(70 remaining\)/ }).click();
		await expect(rows(page)).toHaveCount(75);
		await card(page).getByRole('button', { name: /Show more \(45 remaining\)/ }).click();
		await card(page).getByRole('button', { name: /Show more \(20 remaining\)/ }).click();
		await expect(rows(page)).toHaveCount(120);
		await expect(card(page).getByRole('button', { name: /Show more/ })).toHaveCount(0);
	});

	test('renders the real open PRs when the live profile has them', async ({ page }) => {
		const live = findMaintainer((p) => (p.open_prs?.length ?? 0) > 0);
		test.skip(!live, 'no fetched maintainer has an open-PR snapshot yet');
		await page.goto(url(live!.login));
		await expect(card(page)).toContainText(`${n(live!.open_prs!.length)} open across`);
		await expect(rows(page)).toHaveCount(Math.min(25, live!.open_prs!.length));
	});
});
