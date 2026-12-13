<script lang="ts">
	import { formatRelativeTime } from '$lib/health';
	import { formatNumber } from '$lib/format';
	import { scoreText } from '$lib/search';
	import { readParams, writeParams } from '$lib/url-state';
	import type { FailingMainCiRow, MaintainerMainCi } from '$lib/site-data';

	let { mainCi, login }: { mainCi: MaintainerMainCi; login: string } = $props();

	const PAGE_SIZE = 25;

	type SortKey = 'downloads_last_month' | 'dependent_feedstock_count' | 'committed_at';
	type SortSpec = { key: SortKey; dir: 1 | -1 };

	// Rows still tied after a preset's keys fall back to feedstock name (A-Z), so `name` needs no
	// keys of its own (same convention as the open pull request table).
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
		{ id: 'recent', label: 'Most recent commit first', specs: [{ key: 'committed_at', dir: -1 }] },
		{ id: 'oldest', label: 'Oldest commit first', specs: [{ key: 'committed_at', dir: 1 }] }
	];

	// Deep-linkable, e.g. `?tab=ci&sort=dependents`.
	const PARAM_DEFAULTS = { q: '', sort: 'downloads' };
	const initial = readParams(PARAM_DEFAULTS, { sort: SORT_PRESETS.map((preset) => preset.id) });

	let query = $state(initial.q);
	let sortId = $state(initial.sort);

	$effect(() => {
		writeParams({ q: query, sort: sortId }, PARAM_DEFAULTS);
	});
	let visible = $state(PAGE_SIZE);

	function sortValue(row: FailingMainCiRow, key: SortKey): number | null {
		if (key === 'committed_at') return row.committed_at ? new Date(row.committed_at).getTime() : null;
		return row[key];
	}

	const filtered = $derived.by(() => {
		const q = query.trim().toLowerCase();
		const rows = mainCi.failing.filter((row) => !q || scoreText(row.feedstock, q) !== null);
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
			return a.feedstock.localeCompare(b.feedstock);
		});
	});

	// Reset pagination whenever the result set changes shape.
	$effect(() => {
		void [query, sortId];
		visible = PAGE_SIZE;
	});

	const shown = $derived(filtered.slice(0, visible));

	function repoUrl(feedstock: string): string {
		return `https://github.com/conda-forge/${feedstock}-feedstock`;
	}
</script>

<div class="card text-bg-light mb-4">
	<div class="card-body">
		<div class="d-flex flex-wrap align-items-baseline justify-content-between gap-2 mb-1">
			<h3 class="h5 mb-0">Failing CI on the default branch</h3>
			{#if mainCi.fetched_at}
				<span class="small text-secondary" title={mainCi.fetched_at}>
					Snapshot taken {formatRelativeTime(mainCi.fetched_at)}
				</span>
			{/if}
		</div>

		{#if mainCi.failing.length === 0}
			<p class="small text-secondary mb-0">
				{#if mainCi.checked > 0}
					CI passes on the latest default-branch commit of all {formatNumber(mainCi.checked)} of
					@{login}'s feedstocks that have CI results.
				{:else}
					None of @{login}'s feedstocks have CI results on their latest default-branch commit.
				{/if}
			</p>
		{:else}
			<p class="small text-secondary mb-3">
				{formatNumber(mainCi.failing.length)} of {formatNumber(mainCi.checked)} feedstocks with CI
				results failed on their latest default-branch commit. A red default branch usually means
				the last merge broke the build, so new packages may not be getting published. Commits
				without any checks are not counted.
			</p>

			<div class="row g-2 align-items-end mb-3">
				<div class="col-12 col-md-5">
					<label class="form-label small mb-1" for="main-ci-filter-query">Filter</label>
					<input
						id="main-ci-filter-query"
						type="search"
						class="form-control form-control-sm"
						placeholder="Feedstock"
						bind:value={query}
					/>
				</div>
				<div class="col-12 col-md-7">
					<label class="form-label small mb-1" for="main-ci-sort">Sort by</label>
					<select id="main-ci-sort" class="form-select form-select-sm" bind:value={sortId}>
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
							<th>Failing commit</th>
							<th>Committed</th>
							<th class="text-end">Downloads</th>
							<th class="text-end">Dependents</th>
						</tr>
					</thead>
					<tbody>
						{#each shown as row (row.feedstock)}
							<tr>
								<td class="text-nowrap">
									<a href={repoUrl(row.feedstock)} target="_blank" rel="noopener noreferrer"
										>{row.feedstock}</a
									>
								</td>
								<td class="text-nowrap">
									<a
										href="{repoUrl(row.feedstock)}/commit/{row.sha}"
										target="_blank"
										rel="noopener noreferrer"
										title="Open the commit and its checks on GitHub"
									>
										{#if row.branch}<span class="text-secondary">{row.branch} @</span>{/if}
										<code>{row.sha.slice(0, 7)}</code>
									</a>
									<span class="badge text-bg-danger ms-1">Failing</span>
								</td>
								<td class="text-secondary text-nowrap" title={row.committed_at ?? ''}>
									{row.committed_at ? formatRelativeTime(row.committed_at) : '—'}
								</td>
								<td class="text-end">{formatNumber(row.downloads_last_month)}</td>
								<td class="text-end">
									{row.dependent_feedstock_count === null
										? '—'
										: formatNumber(row.dependent_feedstock_count)}
								</td>
							</tr>
						{:else}
							<tr>
								<td colspan="5" class="text-center text-body-secondary py-4">
									No feedstocks match this filter.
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
