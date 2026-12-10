<script lang="ts">
	import { resolve } from '$app/paths';
	import Avatar from '$lib/components/Avatar.svelte';
	import OpenPullRequests from '$lib/components/OpenPullRequests.svelte';
	import ProfileOverview from '$lib/components/ProfileOverview.svelte';
	import { loadTeamProfile, type TeamProfile } from '$lib/site-data';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	let profile = $state<TeamProfile | undefined>(undefined);
	let error = $state<string | undefined>(undefined);
	let loading = $state(true);

	$effect(() => {
		const key = data.key;
		profile = undefined;
		error = undefined;
		loading = true;
		loadTeamProfile(key)
			.then((result) => {
				if (key === data.key) profile = result;
			})
			.catch((e) => {
				if (key === data.key) error = e instanceof Error ? e.message : String(e);
			})
			.finally(() => {
				if (key === data.key) loading = false;
			});
	});
</script>

<div class="col-12 mt-4">
	<a href={resolve('/')} class="text-body-secondary small">&larr; Maintainer statistics</a>
</div>

{#if error}
	<p class="error mt-3">{error}</p>
{:else if loading}
	<p class="text-body-secondary mt-3">Loading team profile…</p>
{:else if profile}
	<div class="d-flex align-items-center gap-3 mt-3 flex-wrap">
		<Avatar name={profile.team} avatarUrl={null} size={64} />
		<div>
			<h2 class="mb-0">@{profile.handle}</h2>
			<p class="text-body-secondary small mb-0">
				GitHub team listed as a maintainer in conda-forge recipes ·
				<a href={profile.html_url} target="_blank" rel="noopener noreferrer">View on GitHub</a>
			</p>
		</div>
	</div>

	{#key profile.handle}
		<ProfileOverview {profile} />
	{/key}
	<p class="small text-secondary mt-n2 mb-4">
		Co-maintainers are the people listed alongside @{profile.handle} in the same recipes. The
		team's own members are not shown.
	</p>

	{#if profile.open_prs}
		<OpenPullRequests
			prs={profile.open_prs}
			fetchedAt={profile.open_prs_fetched_at ?? null}
			login={profile.handle}
		/>
	{/if}
{/if}

<style>
	.error {
		color: var(--bs-danger);
	}
</style>
