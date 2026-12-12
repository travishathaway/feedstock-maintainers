<script lang="ts">
	import { resolve } from '$app/paths';
	import EgoNetwork from '$lib/components/EgoNetwork.svelte';
	import { formatNumber } from '$lib/format';
	import type { MaintainerProfile } from '$lib/site-data';

	let { profile }: { profile: MaintainerProfile } = $props();

	const top = $derived(profile.co_maintainers[0]?.shared_feedstocks ?? 0);
</script>

{#if profile.co_maintainers.length === 0}
	<div class="card text-bg-light mb-4">
		<div class="card-body">
			<p class="text-body-secondary small mb-0">
				No co-maintainers yet: nobody else is listed on @{profile.login}'s feedstocks.
			</p>
		</div>
	</div>
{:else}
	<div class="row">
		<div class="col-lg-5 mb-4">
			<div class="card text-bg-light h-100">
				<div class="card-body">
					<h3 class="h5 mb-1">Co-maintainers</h3>
					<p class="small text-secondary mb-3">
						{#if profile.co_maintainer_count > profile.co_maintainers.length}
							Top {formatNumber(profile.co_maintainers.length)} of {formatNumber(
								profile.co_maintainer_count
							)} people
						{:else}
							{formatNumber(profile.co_maintainer_count)}
							{profile.co_maintainer_count === 1 ? 'person' : 'people'}
						{/if}
						listed alongside @{profile.login}, by feedstocks shared.
					</p>
					<table class="table table-sm align-middle mb-0">
						<thead>
							<tr>
								<th>Maintainer</th>
								<th class="text-end">Shared feedstocks</th>
							</tr>
						</thead>
						<tbody>
							{#each profile.co_maintainers as co (co.login)}
								<tr>
									<td>
										{#if co.name}
											<!-- Stays on this tab, so browsing collaborators keeps the same view. -->
											<a
												href="{resolve('/maintainers/[login]', {
													login: encodeURIComponent(co.login)
												})}?tab=collaborators">@{co.login}</a
											>
											{#if co.name !== co.login}
												<span class="small text-secondary ms-1">{co.name}</span>
											{/if}
										{:else}
											<span class="text-secondary">@{co.login}</span>
										{/if}
									</td>
									<td class="text-end shared-cell">
										<div class="d-flex align-items-center justify-content-end gap-2">
											<!-- Bar relative to the largest overlap, for a quick visual ranking. -->
											<div class="share-bar" aria-hidden="true">
												<div style="width: {(co.shared_feedstocks / top) * 100}%"></div>
											</div>
											<span class="share-value">{formatNumber(co.shared_feedstocks)}</span>
										</div>
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			</div>
		</div>
		<div class="col-lg-7 mb-4">
			<div class="card text-bg-light h-100">
				<div class="card-body">
					<h3 class="h5">Collaboration network</h3>
					<p class="small text-secondary">
						People who co-maintain at least one feedstock with @{profile.login}, and their own
						co-maintainers. Node color/size indicates distance from @{profile.login}; edge
						thickness reflects shared feedstocks. Click a node to visit that maintainer's profile.
					</p>
					<EgoNetwork login={profile.login} egoNetwork={profile.ego_network} />
				</div>
			</div>
		</div>
	</div>
{/if}

<style>
	.shared-cell {
		width: 45%;
	}

	.share-bar {
		flex: 1;
		max-width: 8rem;
		height: 8px;
		border-radius: 4px;
		background: var(--bs-secondary-bg);
		overflow: hidden;
	}

	.share-bar > div {
		height: 100%;
		border-radius: 4px;
		background: var(--bs-primary);
	}

	.share-value {
		min-width: 3ch;
	}
</style>
