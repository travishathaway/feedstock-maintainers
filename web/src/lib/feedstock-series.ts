import { CATEGORICAL_COLORS } from './color';

/** One segment series of a stacked bar chart, bottom of the stack first. */
export interface StackSeries {
	label: string;
	values: number[];
	color: string;
}

/** At most this many feedstocks can be compared at once: one per categorical colour. */
export const MAX_COMPARED = CATEGORICAL_COLORS.length;

/**
 * Colours for the `selected` feedstocks. Colour follows the feedstock, not its position: one
 * already selected keeps its colour from `previous` as others are added or removed, and a
 * newly selected one takes the first categorical slot no one is using.
 */
export function assignSelectionColors(
	selected: readonly string[],
	previous: ReadonlyMap<string, string>
): Map<string, string> {
	const colors = new Map<string, string>();
	for (const name of selected) {
		const color = previous.get(name);
		if (color) colors.set(name, color);
	}
	const used = new Set(colors.values());
	for (const name of selected) {
		if (colors.has(name)) continue;
		const color = CATEGORICAL_COLORS.find((candidate) => !used.has(candidate));
		if (!color) break;
		colors.set(name, color);
		used.add(color);
	}
	return colors;
}
