<script lang="ts">
	import { resolve } from '$app/paths';
	import Avatar from '$lib/components/Avatar.svelte';
	import BarChart from '$lib/components/BarChart.svelte';
	import DonutChart, { type DonutSlice } from '$lib/components/DonutChart.svelte';
	import FailingMainCi from '$lib/components/FailingMainCi.svelte';
	import FeedstockMonthlyChart from '$lib/components/FeedstockMonthlyChart.svelte';
	import MaintainerCollaborators from '$lib/components/MaintainerCollaborators.svelte';
	import MaintainerFeedstocks from '$lib/components/MaintainerFeedstocks.svelte';
	import OpenPullRequests from '$lib/components/OpenPullRequests.svelte';
	import { HEALTH_TIER_LABELS } from '$lib/health';
	import { loadMaintainerProfile, type MaintainerProfile } from '$lib/site-data';
	import { formatNumber } from '$lib/format';
	import { downloadJson } from '$lib/download';
	import { readCssColor, sequentialInterpolator } from '$lib/color';
	import { page } from '$app/state';
	import { currentTab, openTab } from '$lib/tabs';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const TABS = ['overview', 'feedstocks', 'prs', 'ci', 'collaborators'] as const;
	type Tab = (typeof TABS)[number];

	let profile = $state<MaintainerProfile | undefined>(undefined);
	let error = $state<string | undefined>(undefined);
	let loading = $state(true);
	let tab = $state<Tab>('overview');

	$effect(() => {
		const login = data.login;
		profile = undefined;
		error = undefined;
		loading = true;
		loadMaintainerProfile(login)
			.then((result) => {
				if (login === data.login) profile = result;
			})
			.catch((e) => {
				if (login === data.login) error = e instanceof Error ? e.message : String(e);
			})
			.finally(() => {
				if (login === data.login) loading = false;
			});
	});

	// Follow the address: the tab a link opened (on this or another profile), and Back/Forward
	// between tabs. Effects only run in the browser, so reading the URL here is prerender-safe.
	$effect(() => {
		tab = currentTab(TABS);
	});

	/** Switch to `next` in place, at `href` (the tab's address by default, or one carrying its
	 *  filters), as a new history entry so Back returns here. Filters belong to one tab, so the
	 *  previous tab's parameters are dropped. */
	function selectTab(event: MouseEvent | undefined, next: Tab, href: string = tabHref(next)) {
		// Real links (so they can be opened in a new tab or copied); a plain click just switches.
		if (event && (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0)) return;
		// The URL first: the tab's filters read their initial values from it as they mount. And
		// before preventDefault, so that if switching in place ever fails, the link still works
		// as an ordinary page load instead of the click doing nothing.
		openTab(href);
		event?.preventDefault();
		tab = next;
	}

	const profileUrl = $derived(resolve('/maintainers/[login]', { login: encodeURIComponent(data.login) }));
	const tabHref = (next: Tab) => (next === TABS[0] ? profileUrl : `${profileUrl}?tab=${next}`);
	/** The feedstocks tab filtered to one health tier (`none`: no health data). */
	const healthHref = (tier: string) => `${tabHref('feedstocks')}&health=${tier}`;

	const TOP_FEEDSTOCKS = 5;
	const MIN_FEEDSTOCKS_FOR_DISTRIBUTIONS = 3;

	const stats = $derived(profile?.stats);
	const topFeedstocks = $derived(profile?.feedstocks?.slice(0, TOP_FEEDSTOCKS) ?? []);

	// Plain-language count, e.g. "1 feedstock" / "12 feedstocks".
	const plural = (count: number, noun: string) => `${formatNumber(count)} ${noun}${count === 1 ? '' : 's'}`;

	const monthLabel = (month: string) =>
		new Date(`${month}-01T00:00:00Z`).toLocaleDateString(undefined, {
			month: 'short',
			year: '2-digit',
			timeZone: 'UTC'
		});

	// Health tiers reuse the status colours of the tier badges elsewhere on the site. Feedstocks
	// with no health data are left out of the chart and counted in a note beneath it instead.
	const TIER_ROWS = [
		['active', HEALTH_TIER_LABELS.active, readCssColor('--bs-success', '#198754')],
		['quiet', HEALTH_TIER_LABELS.quiet, readCssColor('--bs-secondary', '#6c757d')],
		['needs_attention', HEALTH_TIER_LABELS.needs_attention, readCssColor('--bs-warning', '#ffc107')],
		['exempt', 'Exempt', readCssColor('--bs-gray-400', '#ced4da')]
	] as const;

	const healthSlices = $derived(
		stats ? TIER_ROWS.map(
					([key, label, color]): DonutSlice => ({
						label,
						value: stats.health_tier_counts[key] ?? 0,
						color,
						href: healthHref(key)
					})
				) : []
	);
	// The monthly charts offer a feedstock picker only when there is more than one to compare
	// (and the profile was generated with the per-feedstock split at all).
	const comparable = (series: unknown[] | undefined) => (series?.length ?? 0) > 1;
	const packagesByFeedstock = $derived(
		new Map((profile?.feedstocks ?? []).map((row) => [row.name, row.packages]))
	);

	const notScoredCount = $derived(stats?.health_tier_counts.not_scored ?? 0);

	// Maintainer counts are ordered, so they get discrete steps of one hue: the darkest marks the
	// feedstocks @login maintains alone, lightening as more people share the load.
	const bucketColor = sequentialInterpolator(readCssColor('--bs-primary', '#00695c'));
	const maintainerSlices = $derived.by((): DonutSlice[] => {
		const buckets = stats?.maintainer_count_buckets ?? [];
		return buckets.map((bucket, index) => ({
			label: bucket.label === '1' ? '1 (sole)' : bucket.label.replace('-', '–'),
			value: bucket.count,
			color: bucketColor(buckets.length > 1 ? 1 - index / (buckets.length - 1) : 1)
		}));
	});

	interface StatCard {
		value: string;
		label: string;
		detail?: string;
	}

	const cards = $derived.by((): StatCard[] => {
		if (!profile) return [];
		const result: StatCard[] = [
			{
				value: formatNumber(profile.feedstock_count),
				label: 'Feedstocks maintained',
				detail:
					stats?.feedstock_count_percentile != null && stats.feedstock_count_percentile >= 50
						? `in the top ${Math.max(1, Math.ceil(100 - stats.feedstock_count_percentile))}% of maintainers`
						: undefined
			}
		];
		if (stats) {
			result.push(
				{
					value: formatNumber(stats.downloads_last_month_total),
					label: 'Downloads / month',
					detail: 'across all their packages'
				},
				{
					value: formatNumber(stats.sole_maintainer_count),
					label: 'Sole maintainer',
					detail: 'feedstocks with no one else listed'
				}
			);
		}
		result.push({
			value: formatNumber(profile.co_maintainer_count),
			label: 'Co-maintainers',
			detail: profile.most_shared_with
				? `most with @${profile.most_shared_with.login} (${plural(profile.most_shared_with.shared_feedstocks, 'feedstock')})`
				: undefined
		});
		return result;
	});
</script>

<div class="col-12 mt-4">
	<a href={resolve('/')} class="text-body-secondary small">&larr; Maintainer statistics</a>
</div>

{#if error}
	<p class="error mt-3">{error}</p>
{:else if loading}
	<p class="text-body-secondary mt-3">Loading maintainer profile…</p>
{:else if profile}
	<div class="d-flex align-items-center gap-3 mt-3 flex-wrap">
		<Avatar name={profile.name} avatarUrl={profile.avatar_url} size={64} />
		<div>
			<h2 class="mb-0">@{profile.login}</h2>
			<p class="text-body-secondary small mb-0">
				{#if profile.name && profile.name !== profile.login}<span class="fw-semibold">{profile.name}</span>
					·{/if}
				{#if profile.company}{profile.company} ·{/if}
				{#if profile.location}{profile.location} ·{/if}
				Maintains {plural(profile.feedstock_count, 'conda-forge feedstock')}
				{#if profile.html_url}
					·
					<a href={profile.html_url} target="_blank" rel="noopener noreferrer" class="link-secondary"
						><i class="bi bi-github"></i> GitHub</a
					>
				{/if}
				·
				<button
					type="button"
					class="btn btn-link link-secondary export-json"
					title="Download everything on this page as a JSON file"
					onclick={() => profile && downloadJson(`${profile.login}.json`, profile)}
					><i class="bi bi-download"></i> Export JSON</button
				>
			</p>
		</div>
	</div>

	<!-- Mobile: condensed table -->
	<div class="card text-bg-light mt-4 d-md-none">
		<table class="table table-sm mb-0 align-middle">
			<tbody>
				{#each cards as card (card.label)}
					<tr>
						<td class="text-body-secondary">{card.label}</td>
						<td class="text-end">
							<div class="fw-semibold fs-4">{card.value}</div>
							{#if card.detail}<div class="small text-secondary">{card.detail}</div>{/if}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>

	<!-- Tablet & up: card row -->
	<div class="d-none d-md-flex mt-4 gap-4">
		{#each cards as card (card.label)}
			<div class="col card text-bg-light">
				<div class="card-body">
					<span class="h3">{card.value}</span>
					<p class="mb-0">{card.label}</p>
					{#if card.detail}<p class="mb-0 small text-secondary">{card.detail}</p>{/if}
				</div>
			</div>
		{/each}
	</div>

	<ul class="nav nav-tabs mt-5 mb-4">
		{#each TABS as id (id)}
			<li class="nav-item">
				<a
					href={tabHref(id)}
					class="nav-link"
					class:active={tab === id}
					aria-current={tab === id ? 'page' : undefined}
					onclick={(event) => selectTab(event, id)}
				>
					{#if id === 'overview'}
						Overview
					{:else if id === 'feedstocks'}
						Feedstocks <span class="badge text-bg-light border ms-1">{formatNumber(profile.feedstock_count)}</span>
					{:else if id === 'prs'}
						Pull requests
						{#if profile.open_prs}
							<span class="badge text-bg-light border ms-1">{formatNumber(profile.open_prs.length)}</span>
						{/if}
					{:else if id === 'ci'}
						Failing builds
						{#if profile.main_ci}
							<span
								class="badge border ms-1"
								class:text-bg-danger={profile.main_ci.failing.length > 0}
								class:text-bg-light={profile.main_ci.failing.length === 0}
								>{formatNumber(profile.main_ci.failing.length)}</span
							>
						{/if}
					{:else}
						Collaborators
						<span class="badge text-bg-light border ms-1">{formatNumber(profile.co_maintainer_count)}</span>
					{/if}
				</a>
			</li>
		{/each}
	</ul>

	{#if tab === 'overview'}
		{#if stats}
			<div class="row">
				<div class="col-lg-6 mb-4">
					<div class="card text-bg-light h-100">
						<div class="card-body">
							<h3 class="h6 mb-1">Downloads, last 12 months</h3>
							<p class="text-body-secondary small mb-2">
								Monthly conda-forge downloads, combined over every package @{profile.login} maintains.
							</p>
							{#if stats.downloads_monthly.length > 0 && comparable(stats.downloads_by_feedstock)}
								<FeedstockMonthlyChart
									id="compare-downloads"
									labels={stats.downloads_monthly.map((point) => monthLabel(point.month))}
									totals={stats.downloads_monthly.map((point) => point.downloads)}
									byFeedstock={stats.downloads_by_feedstock ?? []}
									{packagesByFeedstock}
									label="Downloads"
									compact
									ariaLabel="Combined monthly downloads over the last 12 months"
								/>
							{:else if stats.downloads_monthly.length > 0}
								<BarChart
									labels={stats.downloads_monthly.map((point) => monthLabel(point.month))}
									values={stats.downloads_monthly.map((point) => point.downloads)}
									label="Downloads"
									compact
									ariaLabel="Combined monthly downloads over the last 12 months"
								/>
							{:else}
								<p class="text-body-secondary small mb-0">No download data available yet.</p>
							{/if}
						</div>
					</div>
				</div>
				<div class="col-lg-6 mb-4">
					<div class="card text-bg-light h-100">
						<div class="card-body">
							<h3 class="h6 mb-1">Pull request activity, last 12 months</h3>
							{#if stats.activity_monthly.length > 0}
								<p class="text-body-secondary small mb-2">
									Merged pull requests @{profile.login} authored, merged or approved. Active on
									{formatNumber(stats.active_feedstock_count)} of the
									{plural(stats.tracked_feedstock_count, 'feedstock')} whose activity is tracked (popular
									feedstocks only).
								</p>
								{#if comparable(stats.activity_by_feedstock)}
									<FeedstockMonthlyChart
										id="compare-activity"
										labels={stats.activity_monthly.map((point) => monthLabel(point.month))}
										totals={stats.activity_monthly.map((point) => point.events)}
										byFeedstock={stats.activity_by_feedstock ?? []}
										{packagesByFeedstock}
										label="Pull requests"
										ariaLabel="Merged pull requests per month over the last 12 months"
									/>
								{:else}
									<BarChart
										labels={stats.activity_monthly.map((point) => monthLabel(point.month))}
										values={stats.activity_monthly.map((point) => point.events)}
										label="Pull requests"
										ariaLabel="Merged pull requests per month over the last 12 months"
									/>
								{/if}
							{:else}
								<p class="text-body-secondary small mb-0">
									Activity is only tracked for the most popular feedstocks, and none of
									@{profile.login}'s are among them. That says nothing about how active they are.
								</p>
							{/if}
						</div>
					</div>
				</div>
			</div>

			<!-- Distributions say little about one or two feedstocks; the table below covers those. -->
			{#if profile.feedstock_count >= MIN_FEEDSTOCKS_FOR_DISTRIBUTIONS}
			<div class="row">
				<div class="col-lg-6 mb-4">
					<div class="card text-bg-light h-100">
						<div class="card-body">
							<h3 class="h6 mb-1">Health of their feedstocks</h3>
							<p class="text-body-secondary small mb-3">Feedstocks per health status.</p>
							<DonutChart
								slices={healthSlices}
								unit="feedstocks"
								ariaLabel="Number of feedstocks per health status"
								onselect={(slice, event) => selectTab(event, 'feedstocks', slice.href)}
							/>
							{#if notScoredCount > 0}
								<p class="text-body-secondary small fst-italic mt-3 mb-0">
									<a
										href={healthHref('none')}
										class="link-secondary"
										onclick={(event) => selectTab(event, 'feedstocks', healthHref('none'))}
										>{plural(notScoredCount, 'feedstock')} with no health data</a
									> not shown; only popular feedstocks are scored.
								</p>
							{/if}
						</div>
					</div>
				</div>
				<div class="col-lg-6 mb-4">
					<div class="card text-bg-light h-100">
						<div class="card-body">
							<h3 class="h6 mb-1">Maintainers per feedstock</h3>
							<p class="text-body-secondary small mb-3">
								How many people are listed on each of their feedstocks, @{profile.login} included.
								A large “1 (sole)” share means much of the load rests on them alone.
							</p>
							<DonutChart
								slices={maintainerSlices}
								unit="feedstocks"
								ariaLabel="Number of feedstocks by how many maintainers they list"
							/>
						</div>
					</div>
				</div>
			</div>
			{/if}
		{/if}

		{#if topFeedstocks.length > 0}
			<div class="card text-bg-light mb-4">
				<div class="card-body">
					<h3 class="h6 mb-3">Most downloaded feedstocks</h3>
					<table class="table table-sm align-middle mb-0">
						<thead>
							<tr>
								<th>Feedstock</th>
								<th class="text-end">Downloads / mo</th>
								<th class="text-end">Dependents</th>
								<th class="text-end">Maintainers</th>
							</tr>
						</thead>
						<tbody>
							{#each topFeedstocks as row (row.name)}
								<tr>
									<td>
										{#if row.packages.includes(row.name)}
											<a href={resolve('/packages/[name]', { name: encodeURIComponent(row.name) })}
												>{row.name}</a
											>
										{:else}
											{row.name}
										{/if}
									</td>
									<td class="text-end">{formatNumber(row.downloads_last_month)}</td>
									<td class="text-end">
										{row.dependent_feedstock_count === null ? '—' : formatNumber(row.dependent_feedstock_count)}
									</td>
									<td class="text-end">{formatNumber(row.maintainer_count)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
					{#if profile.feedstock_count > topFeedstocks.length}
						<a
							href={tabHref('feedstocks')}
							class="btn btn-link btn-sm ps-0 mt-2"
							onclick={(event) => selectTab(event, 'feedstocks')}
						>
							See all {plural(profile.feedstock_count, 'feedstock')} &rarr;
						</a>
					{/if}
				</div>
			</div>
		{:else if !stats}
			<!-- Profiles generated before per-feedstock data existed. -->
			<p class="text-body-secondary small">
				Charts and per-feedstock details will appear after the next data refresh.
			</p>
		{/if}
	{:else if tab === 'feedstocks'}
		{#if profile.feedstocks}
			<MaintainerFeedstocks
				rows={profile.feedstocks}
				login={profile.login}
				hasCiSnapshot={profile.main_ci != null}
			/>
		{:else}
			<!-- Profiles generated before per-feedstock data existed only list package names. -->
			<div class="card text-bg-light mb-4">
				<div class="card-body">
					<p class="small text-secondary">Packages built by @{profile.login}'s feedstocks.</p>
					<div class="d-flex flex-wrap gap-2">
						{#each profile.packages as pkg (pkg)}
							<a
								href={resolve('/packages/[name]', { name: encodeURIComponent(pkg) })}
								class="badge rounded-pill text-bg-success text-decoration-none fs-6 fw-normal">{pkg}</a
							>
						{/each}
					</div>
				</div>
			</div>
		{/if}
	{:else if tab === 'prs'}
		{#if profile.open_prs}
			<OpenPullRequests
				prs={profile.open_prs}
				fetchedAt={profile.open_prs_fetched_at ?? null}
				login={profile.login}
			/>
		{:else}
			<p class="text-body-secondary small">
				No snapshot of open pull requests has been collected yet.
			</p>
		{/if}
	{:else if tab === 'ci'}
		{#if profile.main_ci}
			<FailingMainCi mainCi={profile.main_ci} login={profile.login} />
		{:else}
			<p class="text-body-secondary small">
				No snapshot of default-branch CI results has been collected yet.
			</p>
		{/if}
	{:else}
		<MaintainerCollaborators {profile} />
	{/if}
{/if}

<style>
	.error {
		color: var(--bs-danger);
	}

	/* A link-styled button that sits in the line of text like the GitHub link beside it. */
	.export-json {
		padding: 0;
		border: 0;
		font-size: inherit;
		vertical-align: baseline;
	}
</style>
