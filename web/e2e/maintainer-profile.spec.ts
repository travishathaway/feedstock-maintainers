import { readFile } from 'node:fs/promises';
import { expect, MOBILE, test } from './fixtures';
import { findMaintainer, maintainerOverview, maintainerProfile, n } from './data';
import type {
	FailingMainCiRow,
	MaintainerFeedstockRow,
	MaintainerOpenPr,
	MaintainerProfile,
	MaintainerStats
} from '../src/lib/site-data';

type Page = import('@playwright/test').Page;

// Top maintainers are always fetched, so they have a prerendered page.
const [{ login }] = maintainerOverview().top_maintainers;
const profile = maintainerProfile(login);

const url = (l: string) => `/maintainers/${encodeURIComponent(l)}`;
const profileRoute = (l: string) => `**/data/maintainers/${encodeURIComponent(l)}.json`;

// The live dataset may predate per-feedstock rows and stats, so tests that need them overlay
// these onto the real profile -- exercising the real page and components.
const row = (over: Partial<MaintainerFeedstockRow> & Pick<MaintainerFeedstockRow, 'name'>): MaintainerFeedstockRow => ({
	packages: [over.name],
	maintainer_count: 2,
	downloads_last_month: 100,
	dependent_feedstock_count: 3,
	open_pr_count: 0,
	health_score: null,
	health_tier: null,
	last_activity_at: null,
	activity_events: null,
	...over
});

const FEEDSTOCKS: MaintainerFeedstockRow[] = [
	row({ name: 'alpha', packages: ['alpha', 'libalpha', 'alpha-devel'], downloads_last_month: 9000, dependent_feedstock_count: 40, open_pr_count: 2, health_score: 92, health_tier: 'active', activity_events: 7, last_activity_at: '2026-01-01T00:00:00Z' }),
	row({ name: 'beta', maintainer_count: 1, downloads_last_month: 5000, dependent_feedstock_count: null, health_score: 31, health_tier: 'needs_attention', activity_events: 0 }),
	row({ name: 'gamma', maintainer_count: 1, downloads_last_month: 50 }),
	row({ name: 'blas', packages: ['libblas', 'libcblas'], maintainer_count: 6, downloads_last_month: 10 })
];

const STATS: MaintainerStats = {
	downloads_last_month_total: 14060,
	downloads_monthly: [
		{ month: '2026-08', downloads: 12000 },
		{ month: '2026-09', downloads: 14060 }
	],
	activity_monthly: [
		{ month: '2026-08', events: 3 },
		{ month: '2026-09', events: 4 }
	],
	tracked_feedstock_count: 2,
	active_feedstock_count: 1,
	sole_maintainer_count: 2,
	health_tier_counts: { active: 1, quiet: 0, needs_attention: 1, exempt: 0, not_scored: 2 },
	maintainer_count_buckets: [
		{ label: '1', count: 2 },
		{ label: '2', count: 1 },
		{ label: '3', count: 0 },
		{ label: '4-5', count: 0 },
		{ label: '6+', count: 1 }
	],
	feedstock_count_percentile: 99.6
};

async function openWith(page: Page, overlay: Partial<MaintainerProfile>, query = '') {
	await page.route(profileRoute(login), (route) => route.fulfill({ json: { ...profile, ...overlay } }));
	await page.goto(url(login) + query);
	await expect(page.getByRole('heading', { name: `@${login}` })).toBeVisible();
}

const tabs = (page: Page) => page.locator('.nav-tabs');
const tabLink = (page: Page, name: string | RegExp) => tabs(page).getByRole('link', { name });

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

	test('exports the whole profile as a JSON file', async ({ page }) => {
		const downloading = page.waitForEvent('download');
		await page.getByRole('button', { name: 'Export JSON' }).click();
		const download = await downloading;
		expect(download.suggestedFilename()).toBe(`${login}.json`);
		const text = await readFile(await download.path(), 'utf8');
		expect(JSON.parse(text)).toEqual(profile);
		expect(text).toContain('\n  "login": '); // pretty-printed, for reading as well as parsing
	});

	test('shows the header and the key numbers', async ({ page }) => {
		await expect(page.getByText(/Maintains [\d,]+ conda-forge feedstock/)).toBeVisible();
		const cards = page.locator('.d-none.d-md-flex');
		await expect(cards).toContainText(n(profile.feedstock_count));
		await expect(cards).toContainText('Feedstocks maintained');
		await expect(cards).toContainText(n(profile.co_maintainer_count));
		await expect(cards).toContainText('Co-maintainers');
	});

	test('shows who they share the most feedstocks with', async ({ page }) => {
		test.skip(!profile.most_shared_with, 'no co-maintainers');
		await expect(page.locator('.d-none.d-md-flex')).toContainText(`most with @${profile.most_shared_with!.login}`);
	});

	test('opens on the overview tab', async ({ page }) => {
		await expect(tabLink(page, 'Overview')).toHaveClass(/active/);
		await expect(tabLink(page, /Feedstocks/)).toContainText(n(profile.feedstock_count));
		await expect(tabLink(page, /Collaborators/)).toContainText(n(profile.co_maintainer_count));
	});

	test('switching tabs updates the address, and the address opens the tab', async ({ page }) => {
		await tabLink(page, /Collaborators/).click();
		await expect(page).toHaveURL(new RegExp(`${url(login)}\\?tab=collaborators$`));
		await expect(tabLink(page, /Collaborators/)).toHaveClass(/active/);
		await tabLink(page, 'Overview').click();
		await expect(page).toHaveURL(new RegExp(`${url(login)}$`));

		await page.goto(`${url(login)}?tab=prs`);
		await expect(tabLink(page, /Pull requests/)).toHaveClass(/active/);
	});

	test('Back and Forward move between tabs', async ({ page }) => {
		await tabLink(page, /Collaborators/).click();
		await tabLink(page, /Pull requests/).click();
		await expect(page).toHaveURL(new RegExp(`${url(login)}\\?tab=prs$`));

		await page.goBack();
		await expect(page).toHaveURL(new RegExp(`${url(login)}\\?tab=collaborators$`));
		await expect(tabLink(page, /Collaborators/)).toHaveClass(/active/);
		await page.goBack();
		await expect(page).toHaveURL(new RegExp(`${url(login)}$`));
		await expect(tabLink(page, 'Overview')).toHaveClass(/active/);
		await page.goForward();
		await expect(tabLink(page, /Collaborators/)).toHaveClass(/active/);
	});

	test('tabs are real links', async ({ page }) => {
		await expect(tabLink(page, /Feedstocks/)).toHaveAttribute('href', `${url(login)}?tab=feedstocks`);
		await expect(tabLink(page, 'Overview')).toHaveAttribute('href', url(login));
	});

	test('an unknown tab falls back to the overview', async ({ page }) => {
		await page.goto(`${url(login)}?tab=nope`);
		await expect(tabLink(page, 'Overview')).toHaveClass(/active/);
	});
});

test.describe('collaborators tab', () => {
	test.beforeEach(async ({ page }) => {
		await page.goto(`${url(login)}?tab=collaborators`);
		await expect(page.getByRole('heading', { name: `@${login}` })).toBeVisible();
	});

	test('lists co-maintainers with their shared feedstock counts', async ({ page }) => {
		test.skip(profile.co_maintainers.length === 0, 'no co-maintainers');
		const card = page.locator('.card', { has: page.getByRole('heading', { name: 'Co-maintainers' }) });
		const rows = card.locator('tbody tr');
		await expect(rows).toHaveCount(profile.co_maintainers.length);
		const first = profile.co_maintainers[0];
		await expect(rows.first()).toContainText(`@${first.login}`);
		await expect(rows.first()).toContainText(n(first.shared_feedstocks));
	});

	test('co-maintainers with a profile link to their collaborators tab', async ({ page }) => {
		const named = profile.co_maintainers.find((c) => c.name);
		test.skip(!named, 'no co-maintainer with a profile');
		await expect(page.locator(`a[href="${url(named!.login)}?tab=collaborators"]`)).toHaveCount(1);
	});

	test('draws the collaboration network when there are co-maintainers', async ({ page }) => {
		test.skip(profile.co_maintainers.length === 0, 'no co-maintainers');
		await expect(page.getByRole('heading', { name: 'Collaboration network' })).toBeVisible();
		await expect(page.getByText(`People who co-maintain at least one feedstock with @${login}`)).toBeVisible();
		await expect(page.locator('canvas').first()).toBeAttached();
	});

	test('navigating to a co-maintainer loads their profile on the same tab', async ({ page }) => {
		const other = profile.co_maintainers.find((c) => c.name && c.login !== login);
		test.skip(!other, 'no linked co-maintainer to navigate to');
		await page.locator(`a[href="${url(other!.login)}?tab=collaborators"]`).click();
		await expect(page.getByRole('heading', { name: `@${other!.login}` })).toBeVisible();
		await expect(tabLink(page, /Collaborators/)).toHaveClass(/active/);
	});
});

test.describe('overview tab', () => {
	test('shows the new headline numbers and charts', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS });
		const cards = page.locator('.d-none.d-md-flex');
		await expect(cards).toContainText('in the top 1% of maintainers');
		await expect(cards).toContainText('14,060');
		await expect(cards).toContainText('Sole maintainer');
		for (const name of [
			'Downloads, last 12 months',
			'Pull request activity, last 12 months',
			'Health of their feedstocks',
			'Maintainers per feedstock'
		]) {
			const card = page.locator('.card', { has: page.getByRole('heading', { name }) });
			await expect(card.locator('canvas')).toBeAttached();
		}
		await expect(page.getByText('Active on 1 of the 2 feedstocks')).toBeVisible();
	});

	test('the monthly charts show everything combined until feedstocks are picked to compare', async ({ page }) => {
		await openWith(page, {
			feedstocks: FEEDSTOCKS,
			stats: {
				...STATS,
				downloads_by_feedstock: [
					{ feedstock: 'alpha', monthly: [9000, 9000] },
					{ feedstock: 'beta', monthly: [1000, 2000] },
					{ feedstock: 'gamma', monthly: [2000, 3060] }
				],
				activity_by_feedstock: [
					{ feedstock: 'beta', monthly: [1, 2] },
					{ feedstock: 'alpha', monthly: [2, 2] }
				]
			}
		});
		const downloads = page.locator('.card', { has: page.getByRole('heading', { name: 'Downloads, last 12 months' }) });
		const picker = downloads.getByLabel('Compare feedstocks');
		// The picker's chips are the legend: colour, name and total.
		const chips = downloads.locator('ul.selected > li');
		const combined = downloads.getByRole('img', { name: 'Combined monthly downloads over the last 12 months' });

		await expect(combined).toBeVisible();
		await expect(chips).toHaveCount(0);

		// Every feedstock is offered, matched by name, not scattered letters.
		await picker.click();
		await expect(page.getByRole('option')).toHaveCount(3);
		// "aa" would fuzzily match alpha and gamma; as a substring it matches nothing.
		await picker.fill('aa');
		await expect(page.getByRole('option', { name: /alpha|gamma/ })).toHaveCount(0);

		// A package name finds the feedstock that builds it.
		await picker.fill('libal');
		await expect(page.getByRole('option')).toHaveText([/alpha\s*\(libalpha\)\s*18K/]);
		await page.getByRole('option').click();
		await picker.fill('gam');
		await page.getByRole('option', { name: /gamma/ }).click();
		await expect(downloads.getByRole('img', { name: /by feedstock/ })).toBeVisible();
		await expect(chips).toHaveText([/alpha\s*18K/, /gamma\s*5\.1K/]);
		await expect(downloads.locator('ul.list-unstyled')).toHaveCount(0); // no separate legend
		const alphaColor = await chips.filter({ hasText: 'alpha' }).locator('.swatch').getAttribute('style');

		// Removing one keeps the other's colour; removing both goes back to the combined view.
		await downloads.getByRole('button', { name: /Remove gamma/i }).click();
		await expect(chips).toHaveText([/alpha/]);
		expect(await chips.filter({ hasText: 'alpha' }).locator('.swatch').getAttribute('style')).toBe(alphaColor);
		await downloads.getByRole('button', { name: /Remove alpha/i }).click();
		await expect(chips).toHaveCount(0);
		await expect(combined).toBeVisible();

		// The activity chart has its own picker.
		const activity = page.locator('.card', { has: page.getByRole('heading', { name: 'Pull request activity, last 12 months' }) });
		await expect(activity.getByLabel('Compare feedstocks')).toBeVisible();
	});

	test('the Feedstocks tab opens after using a feedstock picker', async ({ page }) => {
		await openWith(page, {
			feedstocks: FEEDSTOCKS,
			stats: { ...STATS, downloads_by_feedstock: [{ feedstock: 'alpha', monthly: [9000, 9000] }, { feedstock: 'beta', monthly: [1000, 2000] }] }
		});
		const picker = page.getByLabel('Compare feedstocks');
		await picker.fill('beta');
		await page.getByRole('option', { name: /beta/ }).click();
		// Straight to the tab, with the dropdown possibly still open.
		await tabLink(page, /Feedstocks/).click();
		await expect(page).toHaveURL(/\?tab=feedstocks$/);
		await expect(tabLink(page, /Feedstocks/)).toHaveClass(/active/);
		await expect(page.getByLabel('Filter')).toBeVisible();
	});

	test('no feedstock picker without per-feedstock data', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS });
		await expect(page.getByLabel('Compare feedstocks')).toHaveCount(0);
	});

	test('leaves unscored feedstocks out of the health donut and notes them below', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS });
		const health = page.locator('.card', { has: page.getByRole('heading', { name: 'Health of their feedstocks' }) });
		await expect(health.locator('li')).toHaveCount(4);
		await expect(health.locator('li', { hasText: 'Active' })).toContainText('50%');
		await expect(health).not.toContainText('No health data');
		await expect(health).toContainText('2 feedstocks with no health data not shown');

		const maintainers = page.locator('.card', { has: page.getByRole('heading', { name: 'Maintainers per feedstock' }) });
		await expect(maintainers.locator('li')).toHaveCount(5);
		await expect(maintainers.locator('li', { hasText: '1 (sole)' })).toContainText('50%');
	});

	test('health categories open the feedstocks tab filtered to that status', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS });
		const health = page.locator('.card', { has: page.getByRole('heading', { name: 'Health of their feedstocks' }) });
		// Empty categories have nothing to list, so they aren't linked.
		await expect(health.getByRole('link', { name: 'Quiet' })).toHaveCount(0);
		await health.getByRole('link', { name: 'Could use attention' }).click();
		await expect(page).toHaveURL(new RegExp(`${url(login)}\\?tab=feedstocks&health=needs_attention$`));
		await expect(tabLink(page, /Feedstocks/)).toHaveClass(/active/);
		await expect(page.getByLabel('Health', { exact: true })).toHaveValue('needs_attention');
		const rows = page.locator('.card', { has: page.getByLabel('Filter') }).locator('tbody tr');
		await expect(rows).toHaveCount(1);
		await expect(rows.first()).toContainText('beta');
	});

	test('Back from a health category returns to the overview, and Forward to the filtered list', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS });
		const health = page.locator('.card', { has: page.getByRole('heading', { name: 'Health of their feedstocks' }) });
		await health.getByRole('link', { name: 'Active' }).click();
		await expect(page.getByLabel('Health', { exact: true })).toHaveValue('active');

		await page.goBack();
		await expect(page).toHaveURL(new RegExp(`${url(login)}$`));
		await expect(tabLink(page, 'Overview')).toHaveClass(/active/);
		await expect(page.getByRole('heading', { name: 'Health of their feedstocks' })).toBeVisible();

		await page.goForward();
		await expect(page).toHaveURL(/\?tab=feedstocks&health=active$/);
		await expect(page.getByLabel('Health', { exact: true })).toHaveValue('active');
	});

	test('the no-health-data note opens the feedstocks tab filtered to unscored ones', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS });
		await page.getByRole('link', { name: '2 feedstocks with no health data' }).click();
		await expect(page).toHaveURL(/\?tab=feedstocks&health=none$/);
		await expect(page.getByLabel('Health', { exact: true })).toHaveValue('none');
		await expect(page.locator('.card', { has: page.getByLabel('Filter') }).locator('tbody tr')).toHaveCount(2);
	});

	test('lists the most downloaded feedstocks and links to the full table', async ({ page }) => {
		await openWith(page, { feedstock_count: FEEDSTOCKS.length + 10, feedstocks: FEEDSTOCKS, stats: STATS });
		const card = page.locator('.card', { has: page.getByRole('heading', { name: 'Most downloaded feedstocks' }) });
		await expect(card.locator('tbody tr')).toHaveCount(FEEDSTOCKS.length);
		await expect(card.locator('tbody tr').first()).toContainText('alpha');
		await card.getByRole('link', { name: /See all/ }).click();
		await expect(page).toHaveURL(/\?tab=feedstocks$/);
		await expect(page.getByLabel('Filter')).toBeVisible();
	});

	test('skips the distribution charts for one or two feedstocks', async ({ page }) => {
		await openWith(page, { feedstock_count: 2, feedstocks: FEEDSTOCKS.slice(0, 2), stats: STATS });
		await expect(page.getByRole('heading', { name: 'Downloads, last 12 months' })).toBeVisible();
		await expect(page.getByRole('heading', { name: 'Health of their feedstocks' })).toHaveCount(0);
		await expect(page.getByRole('heading', { name: 'Maintainers per feedstock' })).toHaveCount(0);
	});

	test('explains when no activity is tracked', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: { ...STATS, activity_monthly: [], tracked_feedstock_count: 0 } });
		await expect(page.getByText('Activity is only tracked for the most popular feedstocks')).toBeVisible();
	});

	test('profiles without per-feedstock data still load', async ({ page }) => {
		await openWith(page, { feedstocks: undefined, stats: undefined });
		await expect(page.getByText('Charts and per-feedstock details will appear after the next data refresh.')).toBeVisible();
		await tabLink(page, /Feedstocks/).click();
		await expect(page.locator('a.badge').first()).toHaveText(profile.packages[0]);
	});
});

test.describe('feedstocks tab', () => {
	const card = (page: Page) => page.locator('.card', { has: page.getByLabel('Filter') });
	const rows = (page: Page) => card(page).locator('tbody tr');

	test.beforeEach(async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS }, '?tab=feedstocks');
	});

	test('lists every feedstock with its numbers, outputs and links', async ({ page }) => {
		await expect(rows(page)).toHaveCount(FEEDSTOCKS.length);
		await expect(card(page)).toContainText(`${FEEDSTOCKS.length} of ${FEEDSTOCKS.length} feedstocks`);
		const alpha = rows(page).first();
		await expect(alpha.getByRole('link', { name: 'alpha', exact: true })).toHaveAttribute('href', '/packages/alpha');
		await expect(alpha.getByRole('link', { name: 'libalpha' })).toHaveAttribute('href', '/packages/libalpha');
		await expect(alpha.getByRole('link', { name: 'alpha-feedstock on GitHub' })).toHaveAttribute(
			'href',
			'https://github.com/conda-forge/alpha-feedstock'
		);
		await expect(alpha).toContainText('9,000');
		await expect(alpha).toContainText('Active');
		// A feedstock whose name isn't one of its packages isn't linked to a package page.
		const blas = rows(page).filter({ hasText: 'blas' });
		await expect(blas.getByRole('link', { name: 'blas', exact: true })).toHaveCount(0);
		await expect(blas.getByRole('link', { name: 'libblas' })).toBeVisible();
		// Sole maintainers are flagged.
		await expect(rows(page).filter({ hasText: 'gamma' })).toContainText('sole');
	});

	test('filters by feedstock or package name', async ({ page }) => {
		await card(page).getByLabel('Filter').fill('libcblas');
		await expect(rows(page)).toHaveCount(1);
		await expect(rows(page).first()).toContainText('blas');
		await card(page).getByLabel('Filter').fill('nothing-matches-this');
		await expect(card(page)).toContainText('No feedstocks match these filters.');
	});

	test('filters by health, sole maintainer and open PRs', async ({ page }) => {
		await card(page).getByLabel('Health', { exact: true }).selectOption({ label: 'No health data' });
		await expect(rows(page)).toHaveCount(2);
		await card(page).getByLabel('Health', { exact: true }).selectOption({ label: 'All' });
		await card(page).getByLabel('Sole maintainer only').check();
		await expect(rows(page)).toHaveCount(2);
		await card(page).getByLabel('Sole maintainer only').uncheck();
		await card(page).getByLabel('With open pull requests').check();
		await expect(rows(page)).toHaveCount(1);
		await expect(rows(page).first()).toContainText('alpha');
	});

	test('sorts', async ({ page }) => {
		const sort = card(page).getByLabel('Sort by');
		await sort.selectOption({ label: 'Fewest maintainers first' });
		await expect(rows(page).first()).toContainText('beta');
		await sort.selectOption({ label: 'Lowest health first' });
		await expect(rows(page).first()).toContainText('beta');
		await sort.selectOption({ label: 'Most dependents first' });
		await expect(rows(page).first()).toContainText('alpha');
		await expect(rows(page).last()).toContainText('beta'); // missing values sort last
		await sort.selectOption({ label: 'Feedstock name (A–Z)' });
		await expect(rows(page).first()).toContainText('alpha');
		await expect(rows(page).nth(1)).toContainText('beta');
	});
});

test.describe('feedstocks tab deep links', () => {
	const card = (page: Page) => page.locator('.card', { has: page.getByLabel('Filter') });
	const rows = (page: Page) => card(page).locator('tbody tr');

	test('every filter is read from the address', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS }, '?tab=feedstocks&q=a&health=none&sort=name&sole=1');
		await expect(card(page).getByLabel('Filter')).toHaveValue('a');
		await expect(card(page).getByLabel('Health', { exact: true })).toHaveValue('none');
		await expect(card(page).getByLabel('Sort by')).toHaveValue('name');
		await expect(card(page).getByLabel('Sole maintainer only')).toBeChecked();
		await expect(rows(page)).toHaveCount(1);
		await expect(rows(page).first()).toContainText('gamma');

		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS }, '?tab=feedstocks&prs=1');
		await expect(card(page).getByLabel('With open pull requests')).toBeChecked();
		await expect(rows(page)).toHaveCount(1);
	});

	test('changing a filter updates the address, and the default drops it', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS }, '?tab=feedstocks');
		await card(page).getByLabel('Health', { exact: true }).selectOption({ label: 'Active' });
		await card(page).getByLabel('Sole maintainer only').check();
		await card(page).getByLabel('Sort by').selectOption({ label: 'Lowest health first' });
		await card(page).getByLabel('Filter').fill('alpha');
		await expect(page).toHaveURL(/\?tab=feedstocks&health=active&sole=1&sort=health&q=alpha$/);
		await card(page).getByLabel('Health', { exact: true }).selectOption({ label: 'All' });
		await card(page).getByLabel('Sole maintainer only').uncheck();
		await card(page).getByLabel('Sort by').selectOption({ label: 'Most downloaded first' });
		await card(page).getByLabel('Filter').fill('');
		await expect(page).toHaveURL(new RegExp(`${url(login)}\\?tab=feedstocks$`));
	});

	test('unknown values fall back to the defaults', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS }, '?tab=feedstocks&health=bogus&sort=bogus');
		await expect(card(page).getByLabel('Health', { exact: true })).toHaveValue('all');
		await expect(card(page).getByLabel('Sort by')).toHaveValue('downloads');
		await expect(rows(page)).toHaveCount(FEEDSTOCKS.length);
	});

	test('changing filters adds no history entries, so Back leaves the tab', async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS });
		await tabLink(page, /Feedstocks/).click();
		await card(page).getByLabel('Health', { exact: true }).selectOption({ label: 'Active' });
		await card(page).getByLabel('Filter').fill('alp');
		await expect(page).toHaveURL(/\?tab=feedstocks&health=active&q=alp$/);

		await page.goBack();
		await expect(page).toHaveURL(new RegExp(`${url(login)}$`));
		await expect(tabLink(page, 'Overview')).toHaveClass(/active/);
		// Forward restores the filters as they were last left.
		await page.goForward();
		await expect(card(page).getByLabel('Health', { exact: true })).toHaveValue('active');
		await expect(card(page).getByLabel('Filter')).toHaveValue('alp');
	});

	test("switching tabs drops the previous tab's filters", async ({ page }) => {
		await openWith(page, { feedstocks: FEEDSTOCKS, stats: STATS }, '?tab=feedstocks&health=active');
		await tabLink(page, 'Overview').click();
		await expect(page).toHaveURL(new RegExp(`${url(login)}$`));
		await tabLink(page, /Feedstocks/).click();
		await expect(page).toHaveURL(new RegExp(`${url(login)}\\?tab=feedstocks$`));
		await expect(card(page).getByLabel('Health', { exact: true })).toHaveValue('all');
	});
});

test.describe('feedstocks tab default-branch CI', () => {
	const card = (page: Page) => page.locator('.card', { has: page.getByLabel('Filter') });
	const rows = (page: Page) => card(page).locator('tbody tr');
	const SNAPSHOT = { fetched_at: '2026-01-02T00:00:00Z', checked: 3, failing: [] };
	const WITH_CI = FEEDSTOCKS.map((r) => ({
		...r,
		main_ci_status: ({ alpha: 'success', beta: 'pending', gamma: 'failure' } as const)[r.name as 'alpha'] ?? null
	}));

	test('shows each feedstock\'s CI status, filters to failing ones and sorts them first', async ({ page }) => {
		await openWith(page, { feedstocks: WITH_CI, stats: STATS, main_ci: SNAPSHOT }, '?tab=feedstocks');
		await expect(card(page).getByRole('columnheader', { name: 'Default-branch CI' })).toBeVisible();
		await expect(rows(page).filter({ hasText: 'gamma' })).toContainText('Failing');
		await expect(rows(page).filter({ hasText: 'alpha' })).toContainText('Passing');

		await card(page).getByLabel('Sort by').selectOption({ label: 'Failing CI first' });
		await expect(rows(page).first()).toContainText('gamma');
		await expect(rows(page).nth(1)).toContainText('beta');
		await expect(rows(page).last()).toContainText('blas'); // no CI result sorts last

		await card(page).getByLabel('Failing CI on the default branch').check();
		await expect(page).toHaveURL(/[?&]failing=1(&|$)/);
		await expect(rows(page)).toHaveCount(1);
		await expect(rows(page).first()).toContainText('gamma');
	});

	test('the failing filter is read from the address', async ({ page }) => {
		await openWith(page, { feedstocks: WITH_CI, stats: STATS, main_ci: SNAPSHOT }, '?tab=feedstocks&failing=1');
		await expect(card(page).getByLabel('Failing CI on the default branch')).toBeChecked();
		await expect(rows(page)).toHaveCount(1);
	});

	test('no CI column or filter without a snapshot, and a linked filter hides nothing', async ({ page }) => {
		await openWith(page, { feedstocks: WITH_CI, stats: STATS, main_ci: null }, '?tab=feedstocks&failing=1');
		await expect(card(page).getByRole('columnheader', { name: 'Default-branch CI' })).toHaveCount(0);
		await expect(card(page).getByLabel('Failing CI on the default branch')).toHaveCount(0);
		await expect(rows(page)).toHaveCount(FEEDSTOCKS.length);
	});
});

test('the feedstocks table pages through long lists', async ({ page }) => {
	const many = Array.from({ length: 120 }, (_, i) => row({ name: `feedstock-${i}` }));
	await openWith(page, { feedstocks: many, stats: STATS }, '?tab=feedstocks');
	const card = page.locator('.card', { has: page.getByLabel('Filter') });
	await expect(card.locator('tbody tr')).toHaveCount(50);
	await card.getByRole('button', { name: /Show more \(70 remaining\)/ }).click();
	await expect(card.locator('tbody tr')).toHaveCount(100);
	await card.getByRole('button', { name: /Show more \(20 remaining\)/ }).click();
	await expect(card.locator('tbody tr')).toHaveCount(120);
});

test.describe('maintainer profile variants', () => {
	test('a maintainer with no co-maintainers says so on the collaborators tab', async ({ page }) => {
		const solo = findMaintainer((p) => p.co_maintainer_count === 0);
		test.skip(!solo, 'every fetched maintainer has co-maintainers');
		await page.goto(`${url(solo!.login)}?tab=collaborators`);
		await expect(page.getByText('No co-maintainers yet')).toBeVisible();
		await expect(page.getByRole('heading', { name: 'Collaboration network' })).toHaveCount(0);
	});

	test('shows an error when the profile cannot be loaded', async ({ page }) => {
		await page.route(profileRoute(login), (route) => route.fulfill({ status: 500 }));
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
	page: Page,
	prs: MaintainerOpenPr[] | null,
	fetchedAt: string | null = iso(0),
	query = ''
) {
	await page.route(`**/data/maintainers/${encodeURIComponent(login)}.json`, async (route) => {
		const body: MaintainerProfile = { ...profile, open_prs: prs, open_prs_fetched_at: fetchedAt };
		await route.fulfill({ json: body });
	});
	await page.goto(`${url(login)}?tab=prs${query}`);
	await expect(page.getByRole('heading', { name: `@${login}` })).toBeVisible();
}

test.describe('open pull requests', () => {
	const card = (page: Page) =>
		page.locator('.card', { has: page.getByRole('heading', { name: 'Open pull requests' }) });
	const rows = (page: Page) => card(page).locator('tbody tr');
	// Kind and CI are buttons opening a panel of switches, one per value.
	const filterButton = (page: Page, label: 'Kind' | 'CI') =>
		card(page).getByRole('button', { name: new RegExp(`^${label}\\b`) });
	const kindButton = (page: Page) => filterButton(page, 'Kind');
	const ciButton = (page: Page) => filterButton(page, 'CI');
	const filterSwitch = (page: Page, name: string) =>
		card(page).getByRole('switch', { name: new RegExp(`^${name}\\b`) });
	const kindSwitch = filterSwitch;
	const ciSwitch = filterSwitch;
	async function openFilter(page: Page, label: 'Kind' | 'CI') {
		await filterButton(page, label).click();
		await expect(filterButton(page, label)).toHaveAttribute('aria-expanded', 'true');
	}
	const openKindMenu = (page: Page) => openFilter(page, 'Kind');
	const openCiMenu = (page: Page) => openFilter(page, 'CI');

	test('says so when no snapshot has been collected', async ({ page }) => {
		await openWithPrs(page, null, null);
		await expect(page.getByRole('heading', { name: 'Open pull requests' })).toHaveCount(0);
		await expect(page.getByText('No snapshot of open pull requests has been collected yet.')).toBeVisible();
	});

	test('counts open PRs on the tab', async ({ page }) => {
		await openWithPrs(page, PRS);
		await expect(tabLink(page, /Pull requests/)).toContainText('5');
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

	test('every filter is read from the address', async ({ page }) => {
		await openWithPrs(page, PRS, iso(0), '&q=alpha&hide_kind=human,version_update&hide_ci=success,none&sort=name');
		await expect(card(page).getByLabel('Filter')).toHaveValue('alpha');
		await expect(kindButton(page)).toHaveText('3 of 5 kinds');
		await openKindMenu(page);
		await expect(kindSwitch(page, 'Contributor')).not.toBeChecked();
		await expect(kindSwitch(page, 'Version update')).not.toBeChecked();
		await expect(kindSwitch(page, 'Draft')).toBeChecked();
		await expect(kindSwitch(page, 'Migration')).toBeChecked();
		await expect(ciButton(page)).toHaveText('2 of 4 statuses');
		await openCiMenu(page);
		await expect(ciSwitch(page, 'Failing')).toBeChecked();
		await expect(ciSwitch(page, 'Pending')).toBeChecked();
		await expect(ciSwitch(page, 'Passing')).not.toBeChecked();
		await expect(ciSwitch(page, 'No checks')).not.toBeChecked();
		await expect(card(page).getByLabel('Sort by')).toHaveValue('name');
		await expect(rows(page)).toHaveCount(1);
		await expect(rows(page).first()).toContainText('WIP: rework build');
	});

	test('changing a filter updates the address, and the default drops it', async ({ page }) => {
		await openWithPrs(page, PRS);
		await openCiMenu(page);
		await ciSwitch(page, 'Passing').uncheck();
		await openKindMenu(page);
		await kindSwitch(page, 'Draft').uncheck();
		await kindSwitch(page, 'Contributor').uncheck();
		await card(page).getByLabel('Sort by').selectOption({ label: 'Opened longest ago' });
		await card(page).getByLabel('Filter').fill('gamma');
		// Hidden values are listed in a fixed order, whichever was switched off first.
		await expect(page).toHaveURL(/\?tab=prs&hide_ci=success&hide_kind=human,draft&sort=oldest&q=gamma$/);
		await openCiMenu(page);
		await card(page).getByRole('button', { name: 'Show all' }).click();
		await openKindMenu(page);
		await card(page).getByRole('button', { name: 'Show all' }).click();
		await card(page).getByLabel('Sort by').selectOption({ label: 'Most downloaded feedstock first' });
		await card(page).getByLabel('Filter').fill('');
		await expect(page).toHaveURL(new RegExp(`${url(login)}\\?tab=prs$`));
	});

	test('lists each kind with its count in the Kind menu', async ({ page }) => {
		await openWithPrs(page, PRS);
		await expect(kindButton(page)).toHaveText('All');
		await expect(kindSwitch(page, 'Draft')).toBeHidden();
		await openKindMenu(page);
		await expect(kindSwitch(page, 'Contributor')).toBeVisible();
		await expect(card(page).locator('label', { hasText: 'Contributor' })).toHaveText(/Contributor\s*\(2\)/);
		await expect(card(page).locator('label', { hasText: 'Draft' })).toHaveText(/Draft\s*\(1\)/);
		await expect(card(page).locator('label', { hasText: 'Other bot' })).toHaveText(/Other bot\s*\(0\)/);
		await expect(card(page).getByRole('button', { name: 'Show all' })).toBeDisabled();
	});

	test('hides the kinds switched off, e.g. everything but drafts', async ({ page }) => {
		await openWithPrs(page, PRS);
		await openKindMenu(page);
		await kindSwitch(page, 'Draft').uncheck();
		await expect(rows(page)).toHaveCount(4);
		await expect(card(page).getByText('WIP: rework build')).toHaveCount(0);
		await expect(kindButton(page)).toHaveText('All but Draft');
		await expect(page).toHaveURL(/\?tab=prs&hide_kind=draft$/);

		// The menu stays open while switches are flipped.
		await kindSwitch(page, 'Version update').uncheck();
		await kindSwitch(page, 'Migration').uncheck();
		await expect(rows(page)).toHaveCount(2);
		await expect(kindButton(page)).toHaveText('2 of 5 kinds');

		await card(page).getByRole('button', { name: 'Show all' }).click();
		await expect(rows(page)).toHaveCount(5);
		await expect(kindButton(page)).toHaveText('All');
		await expect(page).toHaveURL(new RegExp(`${url(login)}\\?tab=prs$`));
	});

	test('closes the Kind menu on Escape or a click outside', async ({ page }) => {
		await openWithPrs(page, PRS);
		await openKindMenu(page);
		await kindSwitch(page, 'Draft').focus();
		await page.keyboard.press('Escape');
		await expect(kindSwitch(page, 'Draft')).toBeHidden();
		await expect(kindButton(page)).toHaveAttribute('aria-expanded', 'false');
		await expect(kindButton(page)).toBeFocused();

		await openKindMenu(page);
		await card(page).getByRole('heading', { name: 'Open pull requests' }).click();
		await expect(kindSwitch(page, 'Draft')).toBeHidden();
	});

	test('says so when every kind is switched off', async ({ page }) => {
		await openWithPrs(page, PRS, iso(0), '&hide_kind=human,draft,version_update,migration,bot_other');
		await expect(kindButton(page)).toHaveText('None');
		await expect(card(page)).toContainText('No pull requests match these filters.');
	});

	test('reads the older single-kind link as hiding every other kind', async ({ page }) => {
		await openWithPrs(page, PRS, iso(0), '&kind=draft');
		await expect(rows(page)).toHaveCount(1);
		await expect(rows(page).first()).toContainText('WIP: rework build');
		await expect(kindButton(page)).toHaveText('Draft');
		await expect(page).toHaveURL(/\?tab=prs&hide_kind=human,version_update,migration,bot_other$/);
	});

	test('lists each CI status with its count in the CI menu', async ({ page }) => {
		await openWithPrs(page, PRS);
		await expect(ciButton(page)).toHaveText('All');
		await openCiMenu(page);
		await expect(card(page).locator('label', { hasText: 'Failing' })).toHaveText(/Failing\s*\(2\)/);
		await expect(card(page).locator('label', { hasText: 'Pending' })).toHaveText(/Pending\s*\(1\)/);
		await expect(card(page).locator('label', { hasText: 'Passing' })).toHaveText(/Passing\s*\(1\)/);
		await expect(card(page).locator('label', { hasText: 'No checks' })).toHaveText(/No checks\s*\(1\)/);
	});

	test('filters by CI status, any combination', async ({ page }) => {
		await openWithPrs(page, PRS);
		await openCiMenu(page);
		await ciSwitch(page, 'Passing').uncheck();
		await expect(ciButton(page)).toHaveText('All but Passing');
		await expect(rows(page)).toHaveCount(4);
		await expect(page).toHaveURL(/\?tab=prs&hide_ci=success$/);

		await ciSwitch(page, 'Pending').uncheck();
		await ciSwitch(page, 'No checks').uncheck();
		await expect(ciButton(page)).toHaveText('Failing');
		await expect(rows(page)).toHaveCount(2);

		await ciSwitch(page, 'No checks').check();
		await ciSwitch(page, 'Failing').uncheck();
		await expect(ciButton(page)).toHaveText('No checks');
		await expect(rows(page)).toHaveCount(1);
		await expect(rows(page).first()).toContainText('gamma');
	});

	test('each menu counts the PRs the other filters leave', async ({ page }) => {
		const countOf = (name: string) => card(page).locator('label', { hasText: name });
		await openWithPrs(page, PRS);

		// Contributor PRs off: the CI counts drop the two of them (one passing, one failing).
		await openKindMenu(page);
		await kindSwitch(page, 'Contributor').uncheck();
		await openCiMenu(page);
		await expect(countOf('Failing')).toHaveText(/\(1\)/);
		await expect(countOf('Passing')).toHaveText(/\(0\)/);
		await expect(countOf('Pending')).toHaveText(/\(1\)/);
		await expect(countOf('No checks')).toHaveText(/\(1\)/);

		// Failing CI off: the Kind counts drop those PRs. Contributor, though switched off itself,
		// still counts what switching it back on would add.
		await ciSwitch(page, 'Failing').uncheck();
		await openKindMenu(page);
		await expect(countOf('Contributor')).toHaveText(/\(1\)/);
		await expect(countOf('Version update')).toHaveText(/\(0\)/);
		await expect(countOf('Migration')).toHaveText(/\(1\)/);

		// Both menus follow the text filter too.
		await card(page).getByLabel('Filter').fill('alpha');
		await openKindMenu(page);
		await expect(countOf('Contributor')).toHaveText(/\(1\)/);
		await expect(countOf('Migration')).toHaveText(/\(0\)/);
		await expect(countOf('Draft')).toHaveText(/\(1\)/);
	});

	test('reads the older single-status link as hiding every other status', async ({ page }) => {
		await openWithPrs(page, PRS, iso(0), '&ci=failure');
		await expect(ciButton(page)).toHaveText('Failing');
		await expect(rows(page)).toHaveCount(2);
		await expect(page).toHaveURL(/\?tab=prs&hide_ci=pending,success,none$/);
	});

	test.describe('on a phone', () => {
		test.use({ viewport: MOBILE });

		test('filter menus stay on screen', async ({ page }) => {
			await openWithPrs(page, PRS);
			for (const label of ['Kind', 'CI'] as const) {
				await openFilter(page, label);
				const menu = card(page).locator(`#open-pr-filter-${label.toLowerCase()}-menu`);
				const box = (await menu.boundingBox())!;
				expect(box.x).toBeGreaterThanOrEqual(0);
				expect(box.x + box.width).toBeLessThanOrEqual(MOBILE.width);
			}
		});
	});

	test('only one filter menu is open at a time', async ({ page }) => {
		await openWithPrs(page, PRS);
		await openKindMenu(page);
		await openCiMenu(page);
		await expect(kindButton(page)).toHaveAttribute('aria-expanded', 'false');
		await expect(kindSwitch(page, 'Draft')).toBeHidden();
		await expect(ciSwitch(page, 'Failing')).toBeVisible();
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

		await sort.selectOption({ label: 'Opened longest ago' });
		await expect(rows(page).first()).toContainText('delta');
		await expect(rows(page).nth(1)).toContainText('beta');

		await sort.selectOption({ label: 'Recently opened' });
		await expect(rows(page).last()).toContainText('delta');
		await expect(rows(page).nth(3)).toContainText('beta');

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
		await page.goto(`${url(live!.login)}?tab=prs`);
		await expect(card(page)).toContainText(`${n(live!.open_prs!.length)} open across`);
		await expect(rows(page)).toHaveCount(Math.min(25, live!.open_prs!.length));
	});

	// Relative times count calendar days in the viewer's timezone, not elapsed 24-hour periods.
	// A real case: opened late on Dec 11 (UTC), last updated late on Dec 14 (UTC), viewed at
	// 10:00 UTC on Dec 15. Opened is 3 days 15 hours earlier but four calendar days back
	// everywhere below; Updated is already Dec 15 in Dubai (UTC+4), still Dec 14 in UTC and Los
	// Angeles, and Dec 15 again in Kiritimati (UTC+14), where the viewer is already on Dec 16.
	// The hover tooltips give the same moments as local dates and times, naming the zone.
	const VIEWED_AT = new Date('2026-12-15T10:00:00Z');
	const TZ_PR = pr({
		feedstock: 'tensorstore',
		number: 94,
		created_at: '2026-12-11T19:01:59Z',
		updated_at: '2026-12-14T20:51:16Z'
	});
	for (const { timezoneId, opened, openedAt, updated, updatedAt } of [
		{
			timezoneId: 'Asia/Dubai',
			opened: '4 days ago',
			openedAt: 'Dec 11, 2026, 11:01 PM GMT+4',
			updated: 'today',
			updatedAt: 'Dec 15, 2026, 12:51 AM GMT+4'
		},
		{
			timezoneId: 'UTC',
			opened: '4 days ago',
			openedAt: 'Dec 11, 2026, 7:01 PM UTC',
			updated: 'yesterday',
			updatedAt: 'Dec 14, 2026, 8:51 PM UTC'
		},
		{
			timezoneId: 'America/Los_Angeles',
			opened: '4 days ago',
			openedAt: 'Dec 11, 2026, 11:01 AM PST',
			updated: 'yesterday',
			updatedAt: 'Dec 14, 2026, 12:51 PM PST'
		},
		{
			timezoneId: 'Pacific/Kiritimati',
			opened: '4 days ago',
			openedAt: 'Dec 12, 2026, 9:01 AM GMT+14',
			updated: 'yesterday',
			updatedAt: 'Dec 15, 2026, 10:51 AM GMT+14'
		}
	]) {
		test.describe(`viewed from ${timezoneId}`, () => {
			test.use({ timezoneId });

			test(`shows opened ${opened} and updated ${updated}`, async ({ page }) => {
				await page.clock.setFixedTime(VIEWED_AT);
				await openWithPrs(page, [TZ_PR], VIEWED_AT.toISOString());
				const row = rows(page).filter({ hasText: 'tensorstore' });
				// Columns: feedstock, pull request, author, opened, updated, ...
				await expect(row.locator('td').nth(3)).toHaveText(opened);
				await expect(row.locator('td').nth(3)).toHaveAttribute('title', openedAt);
				await expect(row.locator('td').nth(4)).toHaveText(updated);
				await expect(row.locator('td').nth(4)).toHaveAttribute('title', updatedAt);
			});
		});
	}
});

test.describe('failing builds tab', () => {
	const failing = (over: Partial<FailingMainCiRow> & Pick<FailingMainCiRow, 'feedstock'>): FailingMainCiRow => ({
		branch: 'main',
		sha: 'abcdef0123456789',
		committed_at: '2026-01-01T00:00:00Z',
		ci_status: 'failure',
		downloads_last_month: 100,
		dependent_feedstock_count: 3,
		...over
	});
	const MAIN_CI = {
		fetched_at: '2026-01-02T00:00:00Z',
		checked: 10,
		failing: [
			failing({ feedstock: 'alpha', sha: '1111111aaaa', downloads_last_month: 50, dependent_feedstock_count: 90 }),
			failing({ feedstock: 'beta', sha: '2222222bbbb', downloads_last_month: 9000, dependent_feedstock_count: 1 })
		]
	};

	const ciRows = (page: Page) =>
		page.locator('.card', { has: page.getByRole('heading', { name: 'Failing CI on the default branch' }) }).locator('tbody tr');

	test('counts the failing feedstocks on the tab', async ({ page }) => {
		await openWith(page, { main_ci: MAIN_CI });
		await expect(tabLink(page, /Failing builds/)).toContainText('2');
	});

	test('lists failing default-branch commits, most downloaded first', async ({ page }) => {
		await openWith(page, { main_ci: MAIN_CI }, '?tab=ci');
		await expect(tabLink(page, /Failing builds/)).toHaveClass(/active/);
		await expect(page.getByText('2 of 10 feedstocks with CI results failed')).toBeVisible();
		const rows = ciRows(page);
		await expect(rows).toHaveCount(2);
		await expect(rows.first()).toContainText('beta');
		await expect(rows.first().getByRole('link', { name: 'main @ 2222222' })).toHaveAttribute(
			'href',
			'https://github.com/conda-forge/beta-feedstock/commit/2222222bbbb'
		);
	});

	test('the sort order is kept in the address', async ({ page }) => {
		await openWith(page, { main_ci: MAIN_CI }, '?tab=ci&sort=dependents');
		await expect(page.locator('#main-ci-sort')).toHaveValue('dependents');
		await expect(ciRows(page).first()).toContainText('alpha');
		await page.locator('#main-ci-sort').selectOption('name');
		await expect(page).toHaveURL(/[?&]sort=name(&|$)/);
	});

	test('says so when CI passes everywhere', async ({ page }) => {
		await openWith(page, { main_ci: { ...MAIN_CI, failing: [] } }, '?tab=ci');
		await expect(page.getByText('CI passes on the latest default-branch commit of all 10')).toBeVisible();
	});

	test('says so when there is no snapshot', async ({ page }) => {
		await openWith(page, { main_ci: null }, '?tab=ci');
		await expect(page.getByText('No snapshot of default-branch CI results has been collected yet.')).toBeVisible();
	});
});
