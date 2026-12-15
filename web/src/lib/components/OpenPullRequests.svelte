<script lang="ts">
	import { formatRelativeTime } from '$lib/health';
	import { formatLocalDateTime, formatNumber } from '$lib/format';
	import { scoreText } from '$lib/search';
	import { readParams, writeParams } from '$lib/url-state';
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
		{ id: 'oldest', label: 'Oldest first', specs: [{ key: 'created_at', dir: 1 }] }
	];

	// Every filter is deep-linkable, e.g. `?tab=prs&kind=human&ci=failure`.
	const PARAM_DEFAULTS = { q: '', kind: 'all', ci: 'all', sort: 'downloads' };
	const initial = readParams(PARAM_DEFAULTS, {
		kind: ['all', ...Object.keys(KIND_LABELS)],
		ci: ['all', 'none', ...Object.keys(CI_LABELS)],
		sort: SORT_PRESETS.map((preset) => preset.id)
	});

	let query = $state(initial.q);
	let kind = $state(initial.kind as OpenPrKind | 'all');
	let ci = $state(initial.ci as CiStatus | 'none' | 'all');
	let sortId = $state(initial.sort);

	$effect(() => {
		writeParams({ q: query, kind, ci, sort: sortId }, PARAM_DEFAULTS);
	});
	let visible = $state(PAGE_SIZE);

	function sortValue(pr: MaintainerOpenPr, key: SortKey): number | null {
		if (key === 'updated_at' || key === 'created_at') return new Date(pr[key]).getTime();
		return pr[key];
	}

	const counts = $derived({
		human: prs.filter((pr) => pr.kind === 'human').length,
		failing: prs.filter((pr) => pr.ci_status === 'failure').length,
		feedstocks: new Set(prs.map((pr) => pr.feedstock)).size
	});

	const filtered = $derived.by(() => {
		const q = query.trim().toLowerCase();
		const rows = prs.filter(
			(pr) =>
				(kind === 'all' || pr.kind === kind) &&
				(ci === 'all' || (ci === 'none' ? pr.ci_status === null : pr.ci_status === ci)) &&
				(!q || scoreText(pr.feedstock, q) !== null || pr.title.toLowerCase().includes(q))
		);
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
		void [query, kind, ci, sortId];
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
				<div class="col-6 col-md-2">
					<label class="form-label small mb-1" for="open-pr-filter-kind">Kind</label>
					<select id="open-pr-filter-kind" class="form-select form-select-sm" bind:value={kind}>
						<option value="all">All</option>
						{#each Object.entries(KIND_LABELS) as [value, label] (value)}
							<option {value}>{label}</option>
						{/each}
					</select>
				</div>
				<div class="col-6 col-md-2">
					<label class="form-label small mb-1" for="open-pr-filter-ci">CI</label>
					<select id="open-pr-filter-ci" class="form-select form-select-sm" bind:value={ci}>
						<option value="all">All</option>
						{#each Object.entries(CI_LABELS) as [value, label] (value)}
							<option {value}>{label}</option>
						{/each}
						<option value="none">No checks</option>
					</select>
				</div>
				<div class="col-12 col-md-5">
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
