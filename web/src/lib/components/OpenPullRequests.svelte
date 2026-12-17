<script lang="ts">
	import { formatRelativeTime } from '$lib/health';
	import { formatLocalDateTime, formatNumber } from '$lib/format';
	import { scoreText } from '$lib/search';
	import { readParams, writeParams } from '$lib/url-state';
	import SwitchDropdown from '$lib/components/SwitchDropdown.svelte';
	import type { CiStatus, MaintainerOpenPr, OpenPrKind } from '$lib/site-data';

	let {
		prs,
		fetchedAt,
		login
	}: { prs: MaintainerOpenPr[]; fetchedAt: string | null; login: string } = $props();

	const PAGE_SIZE = 25;

	const KIND_LABELS: Record<OpenPrKind, string> = {
		human: 'Contributor',
		draft: 'Draft',
		version_update: 'Version update',
		migration: 'Migration',
		bot_other: 'Other bot'
	};

	const CI_LABELS: Record<CiStatus, string> = {
		failure: 'Failing',
		pending: 'Pending',
		success: 'Passing'
	};

	// The CI filter's values: each status, plus PRs with no checks at all.
	type CiFilter = CiStatus | 'none';
	const CI_FILTER_LABELS: Record<CiFilter, string> = { ...CI_LABELS, none: 'No checks' };

	const CI_BADGE_CLASSES: Record<CiStatus, string> = {
		failure: 'text-bg-danger',
		pending: 'text-bg-warning',
		success: 'text-bg-success'
	};

	type SortKey = 'downloads_last_month' | 'dependent_feedstock_count' | 'updated_at' | 'created_at';
	type SortSpec = { key: SortKey; dir: 1 | -1 };

	// Each preset is an ordered list of keys; later keys break ties in earlier ones. Rows still
	// tied after a preset's keys always fall back to feedstock name (A-Z), then most recently
	// updated within one feedstock -- so `name` needs no keys of its own.
	const SORT_PRESETS: { id: string; label: string; specs: SortSpec[] }[] = [
		{
			id: 'downloads',
			label: 'Most downloaded feedstock first',
			specs: [{ key: 'downloads_last_month', dir: -1 }]
		},
		{
			id: 'dependents',
			label: 'Most dependents first',
			specs: [{ key: 'dependent_feedstock_count', dir: -1 }]
		},
		{ id: 'name', label: 'Feedstock name (A–Z)', specs: [] },
		{ id: 'updated', label: 'Recently updated', specs: [{ key: 'updated_at', dir: -1 }] },
		{ id: 'stale', label: 'Least recently updated', specs: [{ key: 'updated_at', dir: 1 }] },
		{ id: 'newest', label: 'Recently opened', specs: [{ key: 'created_at', dir: -1 }] },
		{ id: 'oldest', label: 'Opened longest ago', specs: [{ key: 'created_at', dir: 1 }] }
	];

	const KINDS = Object.keys(KIND_LABELS) as OpenPrKind[];
	const CI_FILTERS = Object.keys(CI_FILTER_LABELS) as CiFilter[];

	// Every filter is deep-linkable, e.g. `?tab=prs&hide_kind=draft,migration&hide_ci=success`.
	// `hide_kind` and `hide_ci` list the values switched off. `kind` and `ci` are the older
	// single-value filters: still read, as "hide every other value", and dropped from the URL once
	// the page rewrites it.
	const PARAM_DEFAULTS = {
		q: '',
		kind: 'all',
		hide_kind: '',
		ci: 'all',
		hide_ci: '',
		sort: 'downloads'
	};
	const initial = readParams(PARAM_DEFAULTS, {
		kind: ['all', ...KINDS],
		ci: ['all', ...CI_FILTERS],
		sort: SORT_PRESETS.map((preset) => preset.id)
	});

	/** The values hidden by a URL's `only` (older single-value filter) or `hide` list. */
	function initialHidden<T extends string>(all: T[], only: string, hide: string): T[] {
		if (only !== 'all') return all.filter((value) => value !== only);
		const listed = hide.split(',');
		return all.filter((value) => listed.includes(value));
	}

	let query = $state(initial.q);
	let hiddenKinds = $state(initialHidden(KINDS, initial.kind, initial.hide_kind));
	let hiddenCi = $state(initialHidden(CI_FILTERS, initial.ci, initial.hide_ci));
	let sortId = $state(initial.sort);

	$effect(() => {
		writeParams(
			{
				q: query,
				kind: 'all',
				hide_kind: hiddenKinds.join(','),
				ci: 'all',
				hide_ci: hiddenCi.join(','),
				sort: sortId
			},
			PARAM_DEFAULTS
		);
	});

	let visible = $state(PAGE_SIZE);

	function sortValue(pr: MaintainerOpenPr, key: SortKey): number | null {
		if (key === 'updated_at' || key === 'created_at') return new Date(pr[key]).getTime();
		return pr[key];
	}

	// PRs through each filter on its own; the table shows those through all three.
	const matchingQuery = $derived.by(() => {
		const q = query.trim().toLowerCase();
		if (!q) return prs;
		return prs.filter(
			(pr) => scoreText(pr.feedstock, q) !== null || pr.title.toLowerCase().includes(q)
		);
	});
	const kindShown = (pr: MaintainerOpenPr) => !hiddenKinds.includes(pr.kind);
	const ciShown = (pr: MaintainerOpenPr) => !hiddenCi.includes(pr.ci_status ?? 'none');

	// Each menu counts the PRs that pass every other filter, but not its own: switching a value
	// back on adds exactly the PRs its count says.
	const kindOptions = $derived.by(() => {
		const pool = matchingQuery.filter(ciShown);
		return KINDS.map((value) => ({
			value,
			label: KIND_LABELS[value],
			count: pool.filter((pr) => pr.kind === value).length
		}));
	});
	const ciOptions = $derived.by(() => {
		const pool = matchingQuery.filter(kindShown);
		return CI_FILTERS.map((value) => ({
			value,
			label: CI_FILTER_LABELS[value],
			count: pool.filter((pr) => (pr.ci_status ?? 'none') === value).length
		}));
	});

	const counts = $derived({
		human: prs.filter((pr) => pr.kind === 'human').length,
		failing: prs.filter((pr) => pr.ci_status === 'failure').length,
		feedstocks: new Set(prs.map((pr) => pr.feedstock)).size
	});

	const filtered = $derived.by(() => {
		const rows = matchingQuery.filter((pr) => kindShown(pr) && ciShown(pr));
		const specs = (SORT_PRESETS.find((preset) => preset.id === sortId) ?? SORT_PRESETS[0]).specs;
		return rows.sort((a, b) => {
			for (const { key, dir } of specs) {
				const av = sortValue(a, key);
				const bv = sortValue(b, key);
				// Missing values always sort last, whichever direction is chosen.
				if (av === null && bv === null) continue;
				if (av === null) return 1;
				if (bv === null) return -1;
				if (av !== bv) return (av - bv) * dir;
			}
			return (
				a.feedstock.localeCompare(b.feedstock) ||
				new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime() ||
				a.number - b.number
			);
		});
	});

	// Reset pagination whenever the result set changes shape.
	$effect(() => {
		void [query, hiddenKinds, hiddenCi, sortId];
		visible = PAGE_SIZE;
	});

	const shown = $derived(filtered.slice(0, visible));

	function feedstockUrl(feedstock: string): string {
		return `https://github.com/conda-forge/${feedstock}-feedstock`;
	}
</script>

<div class="card text-bg-light mb-4">
	<div class="card-body">
		<div class="d-flex flex-wrap align-items-baseline justify-content-between gap-2 mb-1">
			<h3 class="h5 mb-0">Open pull requests</h3>
			{#if fetchedAt}
				<span class="small text-secondary" title={formatLocalDateTime(fetchedAt)}>
					Snapshot taken {formatRelativeTime(fetchedAt)}
				</span>
			{/if}
		</div>

		{#if prs.length === 0}
			<p class="small text-secondary mb-0">
				No open pull requests on the feedstocks @{login} maintains.
			</p>
		{:else}
			<p class="small text-secondary mb-3">
				{formatNumber(prs.length)} open across {formatNumber(counts.feedstocks)} of @{login}'s
				feedstocks · {formatNumber(counts.human)} from contributors · {formatNumber(counts.failing)}
				with failing CI. Download and dependent counts are per feedstock, to help decide what to look
				at first.
			</p>

			<div class="row g-2 align-items-end mb-3">
				<div class="col-12 col-md-3">
					<label class="form-label small mb-1" for="open-pr-filter-query">Filter</label>
					<input
						id="open-pr-filter-query"
						type="search"
						class="form-control form-control-sm"
						placeholder="Feedstock or title"
						bind:value={query}
					/>
				</div>
				<div class="col-6 col-md-3">
					<SwitchDropdown
						id="open-pr-filter-kind"
						label="Kind"
						noun="kinds"
						options={kindOptions}
						bind:hidden={hiddenKinds}
					/>
				</div>
				<div class="col-6 col-md-3">
					<SwitchDropdown
						id="open-pr-filter-ci"
						label="CI"
						noun="statuses"
						options={ciOptions}
						bind:hidden={hiddenCi}
					/>
				</div>
				<div class="col-12 col-md-3">
					<label class="form-label small mb-1" for="open-pr-sort">Sort by</label>
					<select id="open-pr-sort" class="form-select form-select-sm" bind:value={sortId}>
						{#each SORT_PRESETS as preset (preset.id)}
							<option value={preset.id}>{preset.label}</option>
						{/each}
					</select>
				</div>
			</div>

			<div class="table-responsive">
				<table class="table table-sm align-middle mb-0">
					<thead>
						<tr>
							<th>Feedstock</th>
							<th>Pull request</th>
							<th>Author</th>
							<th>Opened</th>
							<th>Updated</th>
							<th>CI</th>
							<th class="text-end">Downloads</th>
							<th class="text-end">Dependents</th>
						</tr>
					</thead>
					<tbody>
						{#each shown as pr (`${pr.feedstock}#${pr.number}`)}
							<tr>
								<td class="text-nowrap">
									<a href={feedstockUrl(pr.feedstock)} target="_blank" rel="noopener noreferrer"
										>{pr.feedstock}</a
									>
								</td>
								<td class="pr-title">
									<a
										href="{feedstockUrl(pr.feedstock)}/pull/{pr.number}"
										target="_blank"
										rel="noopener noreferrer"
									>
										<span class="text-secondary">#{pr.number}</span>
										{pr.title}
									</a>
									{#if pr.kind !== 'human'}
										<span class="badge text-bg-light border ms-1">{KIND_LABELS[pr.kind]}</span>
									{/if}
								</td>
								<td class="text-nowrap">
									{#if pr.author}
										<a
											href="https://github.com/{pr.author}"
											target="_blank"
											rel="noopener noreferrer"
											class:link-secondary={pr.author_is_bot}>@{pr.author}</a
										>
									{:else}
										<span class="text-secondary">deleted account</span>
									{/if}
								</td>
								<td class="text-secondary text-nowrap" title={formatLocalDateTime(pr.created_at)}>
									{formatRelativeTime(pr.created_at)}
								</td>
								<td class="text-secondary text-nowrap" title={formatLocalDateTime(pr.updated_at)}>
									{formatRelativeTime(pr.updated_at)}
								</td>
								<td class="text-nowrap">
									{#if pr.ci_status}
										<span class="badge {CI_BADGE_CLASSES[pr.ci_status]}">{CI_LABELS[pr.ci_status]}</span>
									{:else}
										<span class="text-secondary small">—</span>
									{/if}
								</td>
								<td class="text-end">{formatNumber(pr.downloads_last_month)}</td>
								<td class="text-end">
									{pr.dependent_feedstock_count === null
										? '—'
										: formatNumber(pr.dependent_feedstock_count)}
								</td>
							</tr>
						{:else}
							<tr>
								<td colspan="8" class="text-center text-body-secondary py-4">
									No pull requests match these filters.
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
		{/if}
	</div>
</div>

<style>
	.pr-title {
		min-width: 16rem;
	}
</style>
