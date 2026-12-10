<script lang="ts">
	import { resolve } from '$app/paths';
	import Avatar from '$lib/components/Avatar.svelte';
	import EgoNetwork from '$lib/components/EgoNetwork.svelte';
	import OpenPullRequests from '$lib/components/OpenPullRequests.svelte';
	import ProfileOverview from '$lib/components/ProfileOverview.svelte';
	import { loadMaintainerProfile, type MaintainerProfile } from '$lib/site-data';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	let profile = $state<MaintainerProfile | undefined>(undefined);
	let error = $state<string | undefined>(undefined);
	let loading = $state(true);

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
				<!-- Static placeholder -- no per-maintainer join-date data exists yet (plan decision #7). -->
				Maintains conda-forge feedstocks
			</p>
		</div>
	</div>

	{#key profile.login}
		<ProfileOverview {profile} />
	{/key}

	{#if profile.open_prs}
		<OpenPullRequests
			prs={profile.open_prs}
			fetchedAt={profile.open_prs_fetched_at ?? null}
			login={profile.login}
		/>
	{/if}

	{#if profile.co_maintainers.length > 0}
		<div class="card text-bg-light mt-2 mb-4">
			<div class="card-body">
				<div class="row">
					<div class="col-md-4 mb-3 mb-md-0">
						<h3 class="h5">Collaboration network</h3>
						<p class="small text-secondary mb-0">
							People who co-maintain at least one feedstock with @{profile.login}, and their own
							co-maintainers. Node color/size indicates distance from @{profile.login}; edge
							thickness reflects shared feedstocks. Click a node to visit that maintainer's
							profile.
						</p>
					</div>
					<div class="col-md-8">
						<EgoNetwork login={profile.login} egoNetwork={profile.ego_network} />
					</div>
				</div>
			</div>
		</div>
	{/if}
{/if}

<style>
	.error {
		color: var(--bs-danger);
	}
</style>
