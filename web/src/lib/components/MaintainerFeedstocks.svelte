<script lang="ts">
	import { onMount } from 'svelte';
	import { resolve } from '$app/paths';
	import HealthHelp from '$lib/components/HealthHelp.svelte';
	import { HEALTH_TIER_BADGE_CLASSES, HEALTH_TIER_LABELS, formatRelativeTime } from '$lib/health';
	import { formatLocalDateTime, formatNumber } from '$lib/format';
	import { scoreText } from '$lib/search';
	import { readParams, writeParams } from '$lib/url-state';
	import type { CiStatus, HealthTier, MaintainerFeedstockRow } from '$lib/site-data';

	let {
		rows,
		login,
		hasCiSnapshot = false
	}: {
		rows: MaintainerFeedstockRow[];
		login: string;
		// Whether a default-branch CI snapshot was collected: unlike open_pr_count, a row's
		// main_ci_status is also null when its head commit simply has no checks.
		hasCiSnapshot?: boolean;
	} = $props();

	const PAGE_SIZE = 50;
	// Outputs listed under a feedstock's name before collapsing into "+N more".
	const VISIBLE_OUTPUTS = 4;

	// The filter's own labels: the badge text for `exempt` ("Not scored") would read the same as
	// a feedstock with no health data at all.
	const TIER_FILTER_LABELS: Record<HealthTier | 'none', string> = {
		active: 'Active',
		quiet: 'Quiet',
		needs_attention: 'Could use attention',
		exempt: 'Exempt',
		none: 'No health data'
	};

	const CI_LABELS: Record<CiStatus, string> = {
		failure: 'Failing',
		pending: 'Pending',
		success: 'Passing'
	};
	const CI_BADGE_CLASSES: Record<CiStatus, string> = {
		failure: 'text-bg-danger',
		pending: 'text-bg-warning',
		success: 'text-bg-success'
	};
	// Sort rank for "Failing CI first": failing, then pending, passing, and no result last.
	const CI_RANK: Record<CiStatus, number> = { failure: 0, pending: 1, success: 2 };

	type SortKey =
		| 'downloads_last_month'
		| 'dependent_feedstock_count'
		| 'maintainer_count'
		| 'health_score'
		| 'activity_events'
		| 'open_pr_count'
		| 'main_ci'
		| 'last_activity_at';
	type SortSpec = { key: SortKey; dir: 1 | -1 };

	// Ordered keys, later ones breaking ties; rows still tied fall back to name (A-Z).
	const SORT_PRESETS: { id: string; label: string; specs: SortSpec[] }[] = [
		{ id: 'downloads', label: 'Most downloaded first', specs: [{ key: 'downloads_last_month', dir: -1 }] },
		{
			id: 'dependents',
			label: 'Most dependents first',
			specs: [{ key: 'dependent_feedstock_count', dir: -1 }]
		},
		{
			id: 'maintainers',
			label: 'Fewest maintainers first',
			specs: [
				{ key: 'maintainer_count', dir: 1 },
				{ key: 'downloads_last_month', dir: -1 }
			]
		},
		{
			id: 'health',
			label: 'Lowest health first',
			specs: [
				{ key: 'health_score', dir: 1 },
				{ key: 'dependent_feedstock_count', dir: -1 }
			]
		},
		{ id: 'prs', label: 'Most open PRs first', specs: [{ key: 'open_pr_count', dir: -1 }] },
		{
			id: 'ci',
			label: 'Failing CI first',
			specs: [
				{ key: 'main_ci', dir: 1 },
				{ key: 'downloads_last_month', dir: -1 }
			]
		},
		{ id: 'activity', label: `Most PR activity first`, specs: [{ key: 'activity_events', dir: -1 }] },
		{ id: 'stale', label: 'Least recent activity first', specs: [{ key: 'last_activity_at', dir: 1 }] },
		{ id: 'name', label: 'Feedstock name (A–Z)', specs: [] }
	];

	type TierFilter = HealthTier | 'none' | 'all';

	// Every filter is deep-linkable, e.g. `?tab=feedstocks&health=needs_attention&sole=1`.
	const PARAM_DEFAULTS = {
		q: '',
		health: 'all',
		sort: 'downloads',
		sole: false,
		prs: false,
		failing: false
	};
	const initial = readParams(PARAM_DEFAULTS, {
		health: ['all', ...Object.keys(TIER_FILTER_LABELS)],
		sort: SORT_PRESETS.map((preset) => preset.id)
	});

	let query = $state(initial.q);
	let tier = $state(initial.health as TierFilter);
	let soleOnly = $state(initial.sole);
	let withPrsOnly = $state(initial.prs);
	let failingOnly = $state(initial.failing);
	let sortId = $state(initial.sort);

	$effect(() => {
		writeParams(
			{
				q: query,
				health: tier,
				sort: sortId,
				sole: soleOnly,
				prs: withPrsOnly,
				failing: failingOnly
			},
			PARAM_DEFAULTS
		);
	});
	let visible = $state(PAGE_SIZE);

	const hasPrSnapshot = $derived(rows.some((row) => row.open_pr_count !== null));
	const hasActivity = $derived(rows.some((row) => row.activity_events !== null));

	function sortValue(row: MaintainerFeedstockRow, key: SortKey): number | null {
		if (key === 'main_ci') return row.main_ci_status ? CI_RANK[row.main_ci_status] : null;
		if (key === 'last_activity_at') {
			return row.last_activity_at ? new Date(row.last_activity_at).getTime() : null;
		}
		return row[key];
	}

	function matches(row: MaintainerFeedstockRow, q: string): boolean {
		return scoreText(row.name, q) !== null || row.packages.some((pkg) => scoreText(pkg, q) !== null);
	}

	const filtered = $derived.by(() => {
		const q = query.trim().toLowerCase();
		const result = rows.filter(
			(row) =>
				(tier === 'all' || (row.health_tier ?? 'none') === tier) &&
				(!soleOnly || row.maintainer_count === 1) &&
				// The switch is hidden without a PR snapshot, so a linked `prs=1` mustn't hide every row.
				(!withPrsOnly || !hasPrSnapshot || (row.open_pr_count ?? 0) > 0) &&
				// Likewise hidden without a CI snapshot.
				(!failingOnly || !hasCiSnapshot || row.main_ci_status === 'failure') &&
				(!q || matches(row, q))
		);
		const specs = (SORT_PRESETS.find((preset) => preset.id === sortId) ?? SORT_PRESETS[0]).specs;
		return result.sort((a, b) => {
			for (const { key, dir } of specs) {
				const av = sortValue(a, key);
				const bv = sortValue(b, key);
				// Missing values always sort last, whichever direction is chosen.
				if (av === null && bv === null) continue;
				if (av === null) return 1;
				if (bv === null) return -1;
				if (av !== bv) return (av - bv) * dir;
			}
			return a.name.localeCompare(b.name);
		});
	});

	// Reset pagination whenever the result set changes shape.
	$effect(() => {
		void [query, tier, soleOnly, withPrsOnly, failingOnly, sortId];
		visible = PAGE_SIZE;
	});

	const shown = $derived(filtered.slice(0, visible));

	const packageUrl = (name: string) => resolve('/packages/[name]', { name: encodeURIComponent(name) });
	const feedstockUrl = (name: string) => `https://github.com/conda-forge/${name}-feedstock`;

	// Same sticky-header treatment as PackageList: stick just below the (sticky) navbar.
	let stickyOffset = $state(0);

	onMount(() => {
		const nav = document.querySelector('nav.navbar');
		if (!nav) return;
		const update = () => (stickyOffset = nav.getBoundingClientRect().height);
		update();
		const observer = new ResizeObserver(update);
		observer.observe(nav);
		return () => observer.disconnect();
	});
</script>

<div class="card text-bg-light mb-4">
	<div class="card-body">
		<div class="row g-2 align-items-end mb-3">
			<div class="col-12 col-md-3">
				<label class="form-label small mb-1" for="feedstock-filter-query">Filter</label>
				<input
					id="feedstock-filter-query"
					type="search"
					class="form-control form-control-sm"
					placeholder="Feedstock or package"
					bind:value={query}
				/>
			</div>
			<div class="col-6 col-md-2">
				<label class="form-label small mb-1" for="feedstock-filter-tier">Health</label>
				<select id="feedstock-filter-tier" class="form-select form-select-sm" bind:value={tier}>
					<option value="all">All</option>
					{#each Object.entries(TIER_FILTER_LABELS) as [value, label] (value)}
						<option {value}>{label}</option>
					{/each}
				</select>
			</div>
			<div class="col-6 col-md-3">
				<label class="form-label small mb-1" for="feedstock-sort">Sort by</label>
				<select id="feedstock-sort" class="form-select form-select-sm" bind:value={sortId}>
					{#each SORT_PRESETS as preset (preset.id)}
						<option value={preset.id}>{preset.label}</option>
					{/each}
				</select>
			</div>
			<div class="col-12 col-md-4">
				<div class="form-check form-switch mb-0">
					<input
						id="feedstock-filter-sole"
						class="form-check-input"
						type="checkbox"
						role="switch"
						bind:checked={soleOnly}
					/>
					<label class="form-check-label small" for="feedstock-filter-sole">
						Sole maintainer only
					</label>
				</div>
				{#if hasPrSnapshot}
					<div class="form-check form-switch mb-1">
						<input
							id="feedstock-filter-prs"
							class="form-check-input"
							type="checkbox"
							role="switch"
							bind:checked={withPrsOnly}
						/>
						<label class="form-check-label small" for="feedstock-filter-prs">
							With open pull requests
						</label>
					</div>
				{/if}
				{#if hasCiSnapshot}
					<div class="form-check form-switch mb-1">
						<input
							id="feedstock-filter-failing"
							class="form-check-input"
							type="checkbox"
							role="switch"
							bind:checked={failingOnly}
						/>
						<label class="form-check-label small" for="feedstock-filter-failing">
							Failing CI on the default branch
						</label>
					</div>
				{/if}
			</div>
		</div>

		<p class="small text-secondary mb-2">
			{formatNumber(filtered.length)} of {formatNumber(rows.length)} feedstocks
			{#if hasActivity}
				· <em>PR activity</em> counts pull requests @{login} authored, merged or approved in the
				last 12 months (tracked for popular feedstocks only)
			{/if}
		</p>

		<div class="table-responsive-md" style="--sticky-offset: {stickyOffset}px">
			<table class="table table-sm align-middle mb-0">
				<thead class="text-nowrap">
					<tr>
						<th>Feedstock</th>
						<th class="text-end">Maintainers</th>
						<th class="text-end">Downloads / mo</th>
						<th class="text-end">Dependents</th>
						{#if hasPrSnapshot}<th class="text-end">Open PRs</th>{/if}
						{#if hasCiSnapshot}<th>Default-branch CI</th>{/if}
						{#if hasActivity}<th class="text-end">PR activity</th>{/if}
						<th>Last activity</th>
						<th class="text-end text-nowrap">Health<HealthHelp /></th>
					</tr>
				</thead>
				<tbody>
					{#each shown as row (row.name)}
						{@const outputs = row.packages.filter((pkg) => pkg !== row.name)}
						<tr>
							<td class="feedstock-cell">
								{#if row.packages.includes(row.name)}
									<a href={packageUrl(row.name)}>{row.name}</a>
								{:else}
									<span>{row.name}</span>
								{/if}
								<a
									href={feedstockUrl(row.name)}
									target="_blank"
									rel="noopener noreferrer"
									class="link-secondary ms-1"
									title="{row.name}-feedstock on GitHub"
									aria-label="{row.name}-feedstock on GitHub"><i class="bi bi-github"></i></a
								>
								{#if outputs.length > 0}
									<div class="small text-secondary">
										{#each outputs.slice(0, VISIBLE_OUTPUTS) as pkg, i (pkg)}{i > 0 ? ', ' : ''}<a
												href={packageUrl(pkg)}
												class="link-secondary">{pkg}</a
											>{/each}{#if outputs.length > VISIBLE_OUTPUTS}, +{outputs.length -
												VISIBLE_OUTPUTS} more{/if}
									</div>
								{/if}
							</td>
							<td class="text-end text-nowrap">
								{#if row.maintainer_count === 1}
									<span class="badge text-bg-light border me-1">sole</span>
								{/if}
								{formatNumber(row.maintainer_count)}
							</td>
							<td class="text-end">{formatNumber(row.downloads_last_month)}</td>
							<td class="text-end">
								{row.dependent_feedstock_count === null
									? '—'
									: formatNumber(row.dependent_feedstock_count)}
							</td>
							{#if hasPrSnapshot}
								<td class="text-end">
									{row.open_pr_count === null ? '—' : formatNumber(row.open_pr_count)}
								</td>
							{/if}
							{#if hasCiSnapshot}
								<td>
									{#if row.main_ci_status}
										<span class="badge {CI_BADGE_CLASSES[row.main_ci_status]}"
											>{CI_LABELS[row.main_ci_status]}</span
										>
									{:else}
										<span class="text-secondary" title="No CI results on the latest commit">—</span>
									{/if}
								</td>
							{/if}
							{#if hasActivity}
								<td class="text-end">
									{row.activity_events === null ? '—' : formatNumber(row.activity_events)}
								</td>
							{/if}
							<td
								class="text-secondary text-nowrap"
								title={row.last_activity_at ? formatLocalDateTime(row.last_activity_at) : undefined}
							>
								{row.last_activity_at ? formatRelativeTime(row.last_activity_at) : '—'}
							</td>
							<td class="text-end text-nowrap">
								{#if row.health_tier && row.health_score !== null}
									<span class="me-1">{row.health_score.toFixed(0)}</span>
									<span class="badge {HEALTH_TIER_BADGE_CLASSES[row.health_tier]}"
										>{HEALTH_TIER_LABELS[row.health_tier]}</span
									>
								{:else}
									<span class="text-secondary">—</span>
								{/if}
							</td>
						</tr>
					{:else}
						<tr>
							<td colspan="9" class="text-center text-body-secondary py-4">
								No feedstocks match these filters.
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>

		{#if filtered.length > visible}
			<div class="text-center mt-3">
				<button
					type="button"
					class="btn btn-outline-secondary btn-sm"
					onclick={() => (visible += PAGE_SIZE)}
				>
					Show more ({formatNumber(filtered.length - visible)} remaining)
				</button>
			</div>
		{/if}
	</div>
</div>

<style>
	.feedstock-cell {
		min-width: 12rem;
	}

	/* See PackageList.svelte: opaque, and a box-shadow because borders don't travel with sticky
	   cells. Only sticky from `md` up, where the table isn't in a horizontal scroller (which
	   would break `position: sticky`). */
	@media (min-width: 768px) {
		thead th {
			position: sticky;
			top: var(--sticky-offset, 0);
			z-index: 1;
			background-color: var(--bs-light);
			box-shadow: inset 0 -1px 0 var(--bs-border-color);
		}
	}
</style>
