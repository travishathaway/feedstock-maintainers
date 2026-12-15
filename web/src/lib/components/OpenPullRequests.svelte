<script lang="ts">
	import { formatRelativeTime } from '$lib/health';
	import { formatNumber } from '$lib/format';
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
		{ id: 'newest', label: 'Recently opened', specs: [{ key: 'created_at', dir: -1 }] },
		{ id: 'oldest', label: 'Opened longest ago', specs: [{ key: 'created_at', dir: 1 }] }
	];

	const KINDS = Object.keys(KIND_LABELS) as OpenPrKind[];

	// Every filter is deep-linkable, e.g. `?tab=prs&hide=draft,migration&ci=failure`. `hide`
	// lists the kinds switched off. `kind` is the older single-kind filter: it is still read, as
	// "hide every other kind", and dropped from the URL once the page rewrites it.
	const PARAM_DEFAULTS = { q: '', kind: 'all', hide: '', ci: 'all', sort: 'downloads' };
	const initial = readParams(PARAM_DEFAULTS, {
		kind: ['all', ...KINDS],
		ci: ['all', 'none', ...Object.keys(CI_LABELS)],
		sort: SORT_PRESETS.map((preset) => preset.id)
	});

	let query = $state(initial.q);
	let hiddenKinds = $state<OpenPrKind[]>(
		initial.kind === 'all'
			? KINDS.filter((k) => initial.hide.split(',').includes(k))
			: KINDS.filter((k) => k !== initial.kind)
	);
	let ci = $state(initial.ci as CiStatus | 'none' | 'all');
	let sortId = $state(initial.sort);

	$effect(() => {
		writeParams(
			{ q: query, kind: 'all', hide: hiddenKinds.join(','), ci, sort: sortId },
			PARAM_DEFAULTS
		);
	});

	let kindMenuOpen = $state(false);
	let kindMenu = $state<HTMLDivElement>();
	let kindButton = $state<HTMLButtonElement>();

	// What the closed Kind button says: "All", "Draft", "All but Draft", "3 of 5 kinds" or "None".
	const kindSummary = $derived.by(() => {
		const shownKinds = KINDS.filter((k) => !hiddenKinds.includes(k));
		if (hiddenKinds.length === 0) return 'All';
		if (shownKinds.length === 0) return 'None';
		if (shownKinds.length === 1) return KIND_LABELS[shownKinds[0]];
		if (hiddenKinds.length === 1) return `All but ${KIND_LABELS[hiddenKinds[0]]}`;
		return `${shownKinds.length} of ${KINDS.length} kinds`;
	});

	function setKindShown(value: OpenPrKind, shown: boolean) {
		// Kept in KINDS order, so the URL is the same whichever order the kinds were toggled in.
		hiddenKinds = KINDS.filter((k) => (k === value ? !shown : hiddenKinds.includes(k)));
	}
	let visible = $state(PAGE_SIZE);

	function sortValue(pr: MaintainerOpenPr, key: SortKey): number | null {
		if (key === 'updated_at' || key === 'created_at') return new Date(pr[key]).getTime();
		return pr[key];
	}

	const counts = $derived({
		byKind: Object.fromEntries(
			KINDS.map((k) => [k, prs.filter((pr) => pr.kind === k).length])
		) as Record<OpenPrKind, number>,
		human: prs.filter((pr) => pr.kind === 'human').length,
		failing: prs.filter((pr) => pr.ci_status === 'failure').length,
		feedstocks: new Set(prs.map((pr) => pr.feedstock)).size
	});

	const filtered = $derived.by(() => {
		const q = query.trim().toLowerCase();
		const rows = prs.filter(
			(pr) =>
				!hiddenKinds.includes(pr.kind) &&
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
		void [query, hiddenKinds, ci, sortId];
		visible = PAGE_SIZE;
	});

	const shown = $derived(filtered.slice(0, visible));

	function feedstockUrl(feedstock: string): string {
		return `https://github.com/conda-forge/${feedstock}-feedstock`;
	}
</script>

<svelte:window
	onpointerdown={(event) => {
		if (kindMenuOpen && !kindMenu?.contains(event.target as Node)) kindMenuOpen = false;
	}}
	onkeydown={(event) => {
		if (event.key !== 'Escape' || !kindMenuOpen) return;
		kindMenuOpen = false;
		if (kindMenu?.contains(document.activeElement)) kindButton?.focus();
	}}
/>

<div class="card text-bg-light mb-4">
	<div class="card-body">
		<div class="d-flex flex-wrap align-items-baseline justify-content-between gap-2 mb-1">
			<h3 class="h5 mb-0">Open pull requests</h3>
			{#if fetchedAt}
				<span class="small text-secondary" title={fetchedAt}>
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
					<label id="open-pr-filter-kind-label" class="form-label small mb-1" for="open-pr-filter-kind"
						>Kind</label
					>
					<!-- A button styled as a select, opening a panel of switches: several kinds can be
					     shown at once, e.g. everything but drafts. The panel stays open while switches
					     are flipped; Escape, a click outside or tabbing away closes it. Styled by hand, not
					     with Bootstrap's .dropdown classes: Bootstrap's own JS acts on those (e.g. on
					     Escape) and expects a toggle of its own. -->
					<div
						class="position-relative"
						bind:this={kindMenu}
						onfocusout={(event) => {
							const next = event.relatedTarget as Node | null;
							if (next && !kindMenu?.contains(next)) kindMenuOpen = false;
						}}
					>
						<button
							id="open-pr-filter-kind"
							type="button"
							class="form-select form-select-sm text-start text-truncate"
							aria-labelledby="open-pr-filter-kind-label open-pr-filter-kind"
							aria-expanded={kindMenuOpen}
							aria-controls="open-pr-kind-menu"
							bind:this={kindButton}
							onclick={() => (kindMenuOpen = !kindMenuOpen)}
						>
							{kindSummary}
						</button>
						<div
							id="open-pr-kind-menu"
							class="kind-menu mt-1 bg-body border rounded shadow-sm px-3 py-2 text-nowrap"
							hidden={!kindMenuOpen}
						>
							{#each KINDS as value (value)}
								<div class="form-check form-switch mb-1">
									<input
										id="open-pr-kind-{value}"
										type="checkbox"
										role="switch"
										class="form-check-input"
										checked={!hiddenKinds.includes(value)}
										onchange={(event) => setKindShown(value, event.currentTarget.checked)}
									/>
									<label class="form-check-label" for="open-pr-kind-{value}">
										{KIND_LABELS[value]}
										<span class="text-secondary">({formatNumber(counts.byKind[value])})</span>
									</label>
								</div>
							{/each}
							<hr class="my-2" />
							<button
								type="button"
								class="btn btn-link btn-sm p-0 text-decoration-none"
								disabled={hiddenKinds.length === 0}
								onclick={() => (hiddenKinds = [])}
							>
								Show all
							</button>
						</div>
					</div>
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
				<div class="col-12 col-md-4">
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
								<td class="text-secondary text-nowrap" title={pr.created_at}>
									{formatRelativeTime(pr.created_at)}
								</td>
								<td class="text-secondary text-nowrap" title={pr.updated_at}>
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

	/* Drops down over the table, like Bootstrap's dropdown menus. */
	.kind-menu {
		position: absolute;
		top: 100%;
		left: 0;
		z-index: 1000;
		min-width: 100%;
	}
</style>
