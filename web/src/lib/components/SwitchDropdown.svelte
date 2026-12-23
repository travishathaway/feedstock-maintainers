<script lang="ts" generics="T extends string">
	import { formatNumber } from '$lib/format';

	// A filter that shows any combination of values: a button styled as a select, opening a panel
	// with a switch per value (and its count), e.g. every kind of PR but drafts. The button sums
	// up what is shown. The panel stays open while switches are flipped; Escape, a click outside
	// or tabbing away closes it. Styled by hand, not with Bootstrap's .dropdown classes:
	// Bootstrap's own JS acts on those (e.g. on Escape) and expects a toggle of its own.
	let {
		id,
		label,
		noun,
		options,
		hidden = $bindable()
	}: {
		/** The button's id; the label, panel and switches derive theirs from it. */
		id: string;
		label: string;
		/** Plural, for the summary when several are shown: "3 of 5 kinds". */
		noun: string;
		options: { value: T; label: string; count: number }[];
		/** The values switched off, in `options` order. */
		hidden: T[];
	} = $props();

	let open = $state(false);
	let container = $state<HTMLDivElement>();
	let button = $state<HTMLButtonElement>();
	let menu = $state<HTMLDivElement>();
	// The panel opens under the button's left edge, or its right edge where it would otherwise run
	// off the screen (e.g. from the right-hand column on a phone).
	let alignEnd = $state(false);

	$effect(() => {
		if (!open || !menu || !button) return;
		const right = button.getBoundingClientRect().left + menu.offsetWidth;
		alignEnd = right > document.documentElement.clientWidth;
	});

	// "All", "Draft", "All but Draft", "3 of 5 kinds" or "None".
	const summary = $derived.by(() => {
		const shown = options.filter((option) => !hidden.includes(option.value));
		const off = options.filter((option) => hidden.includes(option.value));
		if (off.length === 0) return 'All';
		if (shown.length === 0) return 'None';
		if (shown.length === 1) return shown[0].label;
		if (off.length === 1) return `All but ${off[0].label}`;
		return `${shown.length} of ${options.length} ${noun}`;
	});

	function setShown(value: T, shown: boolean) {
		// Kept in `options` order, so a URL built from it does not depend on the clicking order.
		hidden = options
			.map((option) => option.value)
			.filter((v) => (v === value ? !shown : hidden.includes(v)));
	}
</script>

<svelte:window
	onpointerdown={(event) => {
		if (open && !container?.contains(event.target as Node)) open = false;
	}}
	onkeydown={(event) => {
		if (event.key !== 'Escape' || !open) return;
		open = false;
		if (container?.contains(document.activeElement)) button?.focus();
	}}
/>

<label id="{id}-label" class="form-label small mb-1" for={id}>{label}</label>
<div
	class="position-relative"
	bind:this={container}
	onfocusout={(event) => {
		const next = event.relatedTarget as Node | null;
		if (next && !container?.contains(next)) open = false;
	}}
>
	<button
		{id}
		type="button"
		class="form-select form-select-sm text-start text-truncate"
		aria-labelledby="{id}-label {id}"
		aria-expanded={open}
		aria-controls="{id}-menu"
		bind:this={button}
		onclick={() => (open = !open)}
	>
		{summary}
	</button>
	<div
		id="{id}-menu"
		class="switch-menu mt-1 bg-body border rounded shadow-sm px-3 py-2 text-nowrap"
		class:end={alignEnd}
		hidden={!open}
		bind:this={menu}
	>
		{#each options as option (option.value)}
			<div class="form-check form-switch mb-1">
				<input
					id="{id}-{option.value}"
					type="checkbox"
					role="switch"
					class="form-check-input"
					checked={!hidden.includes(option.value)}
					onchange={(event) => setShown(option.value, event.currentTarget.checked)}
				/>
				<label class="form-check-label" for="{id}-{option.value}">
					{option.label}
					<span class="text-secondary">({formatNumber(option.count)})</span>
				</label>
			</div>
		{/each}
		<hr class="my-2" />
		<button
			type="button"
			class="btn btn-link btn-sm p-0 text-decoration-none"
			disabled={hidden.length === 0}
			onclick={() => (hidden = [])}
		>
			Show all
		</button>
	</div>
</div>

<style>
	/* Drops down over what follows, like Bootstrap's dropdown menus. */
	.switch-menu {
		position: absolute;
		top: 100%;
		left: 0;
		z-index: 1000;
		min-width: 100%;
	}

	.switch-menu.end {
		left: auto;
		right: 0;
	}
</style>
