<script lang="ts">
	import { onMount } from 'svelte';
	import { resolve } from '$app/paths';
	import { formatNumber } from '$lib/format';
	import { scoreText } from '$lib/search';
	import { loadTeamList, type TeamListRow } from '$lib/site-data';

	let teams = $state<TeamListRow[] | undefined>(undefined);
	let error = $state<string | undefined>(undefined);
	let query = $state('');
	let sortId = $state<'feedstocks' | 'open_prs' | 'co_maintainers' | 'name'>('feedstocks');

	onMount(async () => {
		try {
			teams = (await loadTeamList()).teams;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	});

	const SORT_OPTIONS = [
		{ id: 'feedstocks', label: 'Most feedstocks first' },
		{ id: 'open_prs', label: 'Most open pull requests first' },
		{ id: 'co_maintainers', label: 'Most co-maintainers first' },
		{ id: 'name', label: 'Team name (A–Z)' }
	] as const;

	function sortValue(row: TeamListRow): number | null {
		if (sortId === 'open_prs') return row.open_pr_count;
		if (sortId === 'co_maintainers') return row.co_maintainer_count;
		return row.feedstock_count;
	}

	const filtered = $derived.by(() => {
		if (!teams) return [];
		const q = query.trim().toLowerCase();
		const rows = teams.filter((row) => !q || scoreText(row.handle, q) !== null);
		return rows.sort((a, b) => {
			if (sortId !== 'name') {
				const av = sortValue(a);
				const bv = sortValue(b);
				// Missing values (no open PR snapshot) always sort last.
				if (av === null && bv !== null) return 1;
				if (bv === null && av !== null) return -1;
				if (av !== null && bv !== null && av !== bv) return bv - av;
			}
			// Ties, and the name sort, go A-Z.
			return a.key.localeCompare(b.key);
		});
	});

	const showOpenPrs = $derived(teams?.some((row) => row.open_pr_count !== null) ?? false);

	function teamHref(key: string): string {
		const [org, team] = key.split('/');
		return resolve('/teams/[org]/[team]', { org, team });
	}
</script>

<div class="col-12">
	<h2 class="mt-5">Teams</h2>
	<p class="text-body-secondary" style="max-width: 90ch">
		GitHub teams listed as maintainers in conda-forge recipes, such as
		<code>conda-forge/r</code>. Each team's page shows its feedstocks, the people listed alongside
		it and its open pull requests. Team members are not shown.
	</p>
</div>

<hr />

{#if error}
	<p class="error">{error}</p>
{:else if !teams}
	<p class="text-body-secondary">Loading teams…</p>
{:else}
	<div class="card text-bg-light mt-4 mb-4">
		<div class="card-body">
			<div class="row g-2 align-items-end mb-3">
				<div class="col-12 col-md-4">
					<label class="form-label small mb-1" for="team-filter-query">Filter by name</label>
					<input
						id="team-filter-query"
						type="search"
						class="form-control form-control-sm"
						placeholder="e.g. conda-forge/r"
						bind:value={query}
					/>
				</div>
				<div class="col-12 col-md-4">
					<label class="form-label small mb-1" for="team-sort">Sort by</label>
					<select id="team-sort" class="form-select form-select-sm" bind:value={sortId}>
						{#each SORT_OPTIONS as option (option.id)}
							<option value={option.id}>{option.label}</option>
						{/each}
					</select>
				</div>
			</div>

			<p class="small text-secondary mb-2">
				{formatNumber(filtered.length)} of {formatNumber(teams.length)} teams
			</p>

			<div class="table-responsive">
				<table class="table align-middle mb-0">
					<thead>
						<tr>
							<th>Team</th>
							<th class="text-end">Feedstocks</th>
							<th class="text-end">Co-maintainers</th>
							{#if showOpenPrs}<th class="text-end">Open PRs</th>{/if}
						</tr>
					</thead>
					<tbody>
						{#each filtered as row (row.key)}
							<tr>
								<td><a href={teamHref(row.key)}>@{row.handle}</a></td>
								<td class="text-end">{formatNumber(row.feedstock_count)}</td>
								<td class="text-end">{formatNumber(row.co_maintainer_count)}</td>
								{#if showOpenPrs}
									<td class="text-end">
										{row.open_pr_count === null ? '—' : formatNumber(row.open_pr_count)}
									</td>
								{/if}
							</tr>
						{:else}
							<tr>
								<td colspan={showOpenPrs ? 4 : 3} class="text-center text-body-secondary py-4">
									No teams match “{query.trim()}”.
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		</div>
	</div>
{/if}

<style>
	.error {
		color: var(--bs-danger);
	}
</style>
