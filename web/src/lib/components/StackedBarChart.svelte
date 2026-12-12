<script lang="ts">
	import { Bar } from 'svelte-chartjs';
	import {
		Chart as ChartJS,
		CategoryScale,
		LinearScale,
		BarElement,
		Tooltip,
		type ChartOptions
	} from 'chart.js';
	import { readCssColor } from '$lib/color';
	import type { StackSeries } from '$lib/feedstock-series';
	import { formatNumber } from '$lib/format';

	ChartJS.register(CategoryScale, LinearScale, BarElement, Tooltip);

	/** Vertical bars, each split into stacked series (the first at the bottom). Hovering a bar
	 *  lists that bar's series and total. It has no legend of its own: callers place one, naming
	 *  every series with its figures so identity never rests on colour alone. */
	interface Props {
		labels: string[];
		series: StackSeries[];
		/** Names the value in the tooltip total, e.g. "Downloads". */
		label: string;
		/** Abbreviate value-axis ticks (1.2M) for large numbers. */
		compact?: boolean;
		height?: number;
		/** Accessible description of the whole chart. */
		ariaLabel: string;
	}

	let { labels, series, label, compact = false, height = 240, ariaLabel }: Props = $props();

	const surfaceColor = readCssColor('--bs-light', '#f8f9fa');
	const gridColor = readCssColor('--bs-border-color-translucent', 'rgba(0, 0, 0, 0.1)');
	const compactFormat = new Intl.NumberFormat(undefined, { notation: 'compact' });
	const format = (value: number) => (compact ? compactFormat.format(value) : formatNumber(value));

	const data = $derived({
		labels,
		datasets: series.map((s) => ({
			label: s.label,
			data: s.values,
			backgroundColor: s.color,
			// A thin surface-coloured edge keeps adjacent segments apart.
			borderColor: surfaceColor,
			borderWidth: { top: 1 },
			borderSkipped: 'bottom' as const,
			maxBarThickness: 28
		}))
	});

	const options = $derived.by(
		(): ChartOptions<'bar'> => ({
			responsive: true,
			maintainAspectRatio: false,
			interaction: { mode: 'index', intersect: false },
			plugins: {
				legend: { display: false },
				tooltip: {
					// Top of the stack first, matching what the eye sees in the bar.
					itemSort: (a, b) => b.datasetIndex - a.datasetIndex,
					filter: (item) => Number(item.raw) > 0,
					callbacks: {
						label: (ctx) => ` ${ctx.dataset.label}: ${formatNumber(Number(ctx.raw))}`,
						footer: (items) => {
							const index = items[0]?.dataIndex;
							if (index === undefined) return '';
							const total = series.reduce((sum, s) => sum + (s.values[index] ?? 0), 0);
							return `${label}: ${formatNumber(total)}`;
						}
					}
				}
			},
			scales: {
				x: { stacked: true, grid: { display: false } },
				y: {
					stacked: true,
					beginAtZero: true,
					grid: { color: gridColor },
					border: { display: false },
					ticks: { precision: 0, callback: (value) => format(Number(value)) }
				}
			}
		})
	);
</script>

<div class="stacked-bar-chart" style="height: {height}px" role="img" aria-label={ariaLabel}>
	<Bar {data} {options} />
</div>

<style>
	.stacked-bar-chart {
		position: relative;
		width: 100%;
	}
</style>
