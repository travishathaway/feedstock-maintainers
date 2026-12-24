# Bootstrapping the data pipeline

`fsm run` collects and processes all of the website's data with one command. It runs every
`fsm fetch …`/`fsm generate …` step in the right order, one at a time (most share GitHub's rate
limit), and keeps every file in one folder, `data/` by default. It is what
`.github/workflows/update.yml` runs. The individual commands still exist; they are listed at the
end, and `fsm run --dry-run` prints the exact command line of each step.

`feedstock-maintainers` and `fsm` are the same entrypoint. Every command has `--help`.

## Prerequisites

```sh
pixi install
pixi shell                       # or prefix commands with `pixi run`
export GITHUB_TOKEN='ghp_...'    # see "GitHub token" in the README
```

`fetch team-members` needs a token that can read the conda-forge org's teams. Set
`TEAM_READ_TOKEN` to one if your normal token can't; `fsm run` uses it for that step only.

## Running the pipeline

```sh
fsm run --dry-run                 # the plan, and each step's exact command; runs nothing
fsm run --since none \
  --full feedstock-activity --full feedstock-health-signals   # everything, from nothing
fsm run                           # later runs: only what changed since the last one
fsm status                        # each data file, its size and age, how its step last went
fsm steps                         # the steps and groups, in order (--graph for a diagram)
```

[`scripts/bootstrap.sh`](../scripts/bootstrap.sh) runs the from-nothing command for you.

While it runs, each step gets a heading (`[3/22] fetch-maintainer-info`), the command it runs,
that command's own progress bars, and a result line with its duration and the files it wrote.
A summary table follows at the end.

- **Choosing steps:** name steps or groups (`maintainers`, `packages`, `health`, `prs`,
  `history`, `site`), e.g. `fsm run health`. You can also use `--from STEP`, `--until STEP` and
  `--skip STEP|GROUP`. Steps you name run on their own. `--with-deps` adds the steps that make
  any of their inputs that aren't there yet. A missing input stops the run before anything
  starts, and the error names the step that makes it.
- **Incremental runs:** `--since auto` (the default) re-fetches only what changed since each
  step last succeeded (less 10 minutes). The times are kept in `data/.fsm-pipeline-state.json`.
  Pass `--since none` to fetch everything, or `--since <ISO timestamp>`.
- **The two expensive collectors** (`fetch feedstock-activity`, `fetch
  feedstock-health-signals`) only run incrementally. Without a `--since` they are skipped,
  unless you ask for one in full with `--full ROUTINE`. Incremental health-signal runs are
  capped at 600 feedstocks each.
- **Opt-in steps:** `--with-backfill` rebuilds the maintainer history from scratch (slow).
  `--site` writes the web app's data at the end.
- **Forcing:** `--force` passes `--force` to every step that takes it. `--force-step STEP` passes
  it to that step only.
- **Failures:** a failed step stops the run (exit status 1), unless `--keep-going` is given; then
  the steps that need its output are marked blocked and the rest still run. The open-PR and
  default-branch CI snapshots only warn and keep their previous file. Ctrl-C stops the run
  (exit status 130) and still prints the summary.
- **Privacy:** `team-members.json` (team membership) is deleted when a run starts and as soon as
  `generate listed-maintainer-counts` has counted it, whether that step worked or not, and never
  survives a run. CI also refuses to archive it.

## Data folder and `fsm.toml`

The repository's [`fsm.toml`](../fsm.toml) puts every data file and cache in `data/`. That
applies to `fsm run` and to every individual command run anywhere in the repository. You can
also pass `fsm --data-dir DIR …` (before the subcommand) or set `FSM_DATA_DIR`; without either,
or without an `fsm.toml`, the commands use the current directory. `fsm run` defaults to `./data`.

```sh
fsm config show        # what is in effect, and where each value comes from
fsm config validate    # checks sections, keys, steps, command and option names, values
fsm config init PATH   # a commented starter file, for use outside this repository
```

`fsm` uses the nearest `fsm.toml` in the current directory or a parent (`--config PATH` or
`FSM_CONFIG` to pick one, `--no-config` to ignore it). Relative paths in it are relative to the
file. It holds:

- `[data]`: `dir` (the data folder) and `site_output_dir` (default `web/static/data`).
- `[repodata] platforms`: the conda-forge platforms the repodata steps download.
- `[pipeline]`: defaults for `fsm run`'s own options, e.g. `skip = ["prs"]` or
  `keep_going = true`.
- `[pipeline.steps.<step>]`: options `fsm run` passes to one step, e.g. `limit = 300` for
  `fetch-feedstock-health-signals`.
- `[commands.<group>.<command>]`: defaults for any command, also used by `fsm run`:

```toml
[commands.fetch.maintainer-info]
concurrency = 10
rate-limit = 1.0
```

A value comes from, highest first: a command-line flag, an environment variable, `fsm.toml`, the
built-in default. The data folder only changes *default* paths: a path you pass explicitly (e.g.
`--output x.json`) is used as given. `fsm run` always passes every data file's path itself, so
the steps stay connected whatever the `[commands]` defaults say. Tokens never go in `fsm.toml`;
keep using `GITHUB_TOKEN`.

**Moving an existing checkout over.** If your data files are still in the repository root, move
them into `data/`: `mkdir -p data && mv *.json recipe_cache repodata_cache data/`. Or download
the latest CI data straight into it with `fsm fetch site-data`.

## The steps

`fsm steps --graph` prints this diagram. Solid arrows are required inputs, dotted ones are read
when present (e.g. `generate maintainer-graph` uses the previous run's activity data).

```mermaid
flowchart TD
  fetch_feedstocks[fetch feedstocks]
  generate_maintainers[generate maintainers]
  fetch_maintainer_info[fetch maintainer-info]
  generate_maintainer_countries[generate maintainer-countries]
  generate_maintainer_graph[generate maintainer-graph]
  fetch_team_members[fetch team-members]
  generate_listed_maintainer_counts[generate listed-maintainer-counts]
  generate_package_maintainers[generate package-maintainers]
  generate_package_graph[generate package-graph]
  generate_transitive_dependencies[generate transitive-dependencies]
  fetch_package_downloads[fetch package-downloads]
  fetch_package_about[fetch package-about]
  generate_feedstock_tiers[generate feedstock-tiers]
  fetch_feedstock_activity[fetch feedstock-activity]
  generate_feedstock_activity[generate feedstock-activity]
  fetch_feedstock_health_signals[fetch feedstock-health-signals]
  generate_feedstock_health[generate feedstock-health]
  fetch_open_prs[fetch open-prs]
  fetch_main_ci[fetch main-ci]
  fetch_maintainer_history_backfill[fetch maintainer-history-backfill]
  generate_maintainer_history_append[generate maintainer-history-append]
  fetch_feedstock_count_history_backfill[fetch feedstock-count-history-backfill]
  generate_feedstock_count_append[generate feedstock-count-append]
  generate_site_data[generate site-data]
  fetch_feedstocks --> generate_maintainers
  generate_maintainers --> fetch_maintainer_info
  fetch_maintainer_info --> generate_maintainer_countries
  generate_maintainers --> generate_maintainer_graph
  fetch_maintainer_info --> generate_maintainer_graph
  generate_feedstock_activity -.-> generate_maintainer_graph
  generate_maintainers --> fetch_team_members
  generate_maintainers --> generate_listed_maintainer_counts
  fetch_team_members --> generate_listed_maintainer_counts
  generate_maintainers --> generate_package_maintainers
  generate_package_maintainers --> fetch_package_about
  generate_maintainers --> generate_feedstock_tiers
  fetch_package_downloads --> generate_feedstock_tiers
  generate_transitive_dependencies --> generate_feedstock_tiers
  generate_feedstock_tiers --> fetch_feedstock_activity
  fetch_feedstock_activity --> generate_feedstock_activity
  generate_maintainers --> generate_feedstock_activity
  generate_feedstock_tiers --> fetch_feedstock_health_signals
  fetch_feedstock_health_signals --> generate_feedstock_health
  generate_maintainers --> generate_feedstock_health
  fetch_feedstock_activity --> generate_feedstock_health
  generate_feedstock_activity --> generate_feedstock_health
  generate_transitive_dependencies --> generate_feedstock_health
  generate_listed_maintainer_counts -.-> generate_feedstock_health
  generate_maintainers --> fetch_main_ci
  generate_maintainers --> generate_maintainer_history_append
  generate_maintainers --> generate_feedstock_count_append
  fetch_feedstock_count_history_backfill -.-> generate_feedstock_count_append
  generate_maintainers --> generate_site_data
  fetch_maintainer_info --> generate_site_data
  generate_maintainer_graph --> generate_site_data
  generate_package_maintainers --> generate_site_data
  fetch_package_downloads --> generate_site_data
  generate_package_graph --> generate_site_data
  generate_transitive_dependencies --> generate_site_data
  generate_maintainers -.-> generate_site_data
  generate_feedstock_activity -.-> generate_site_data
  generate_listed_maintainer_counts -.-> generate_site_data
  generate_feedstock_health -.-> generate_site_data
  fetch_package_about -.-> generate_site_data
  generate_maintainer_history_append -.-> generate_site_data
  fetch_feedstock_count_history_backfill -.-> generate_site_data
  generate_maintainer_countries -.-> generate_site_data
  fetch_open_prs -.-> generate_site_data
  fetch_main_ci -.-> generate_site_data
```

## The individual commands

Each step is one of these commands, run in this order. With the repository's `fsm.toml` their
default paths are all inside `data/`.

### 1. Maintainers

```sh
fsm fetch feedstocks                   # every feedstock's recipe -> recipe_cache/ (resumable)
fsm generate maintainers               # -> maintainers.json, package-names.json, licenses.json
fsm fetch maintainer-info              # GitHub profiles -> maintainer-info.json (slow; resumable)
fsm generate maintainer-countries      # -> maintainer-countries.json
fsm generate maintainer-graph          # -> maintainer-graph.json

# Head counts for team handles like conda-forge/r.
# PRIVACY: team-members.json must never be cached or published. Delete it right away.
fsm fetch team-members
fsm generate listed-maintainer-counts  # -> listed-maintainer-counts.json
rm -f data/team-members.json

fsm generate package-maintainers       # -> package-maintainers.json
```

### 2. Packages

```sh
# These download repodata.json.zst (hundreds of MB) for each platform in [repodata] platforms
fsm generate package-graph             # -> package-graph.json
fsm generate transitive-dependencies   # -> transitive-dependencies.json
fsm fetch package-downloads            # Anaconda download counts -> package-downloads.json
fsm fetch package-about                # package summaries etc. -> package-about.json
```

`package-graph`, `transitive-dependencies` and `package-about` take their platforms from
`[repodata] platforms`, or from repeated `-p`/`--platform` options. They are the only commands
besides `fetch` that use the network. Each downloads the repodata itself, directly from
`https://conda.anaconda.org/conda-forge/<platform>/repodata.json.zst`. Downloads are cached in
`repodata_cache/` in the data folder (reused for an hour, then revalidated by ETag), so running
the three commands back to back downloads each platform once. Pass `--no-repodata-cache` to force
a fresh download. Edge weights take the maximum count across platforms, so adding platforms
doesn't inflate them; nodes and edges record the `platforms` they appear on.

### 3. Feedstock health

Tiers decide which feedstocks are worth the (expensive) per-repo GitHub queries.

```sh
fsm generate feedstock-tiers           # -> feedstock-tiers.json
fsm fetch feedstock-activity           # top tier -> feedstock-activity-raw.json
fsm generate feedstock-activity        # -> feedstock-activity.json
fsm fetch feedstock-health-signals     # top tier -> feedstock-health-signals-raw.json
fsm generate feedstock-health          # -> feedstock-health.json
```

On later runs add `--since <timestamp>` to the two `fetch` commands so only recently changed
feedstocks are re-queried. `fetch feedstock-health-signals` also takes `--limit N` to cap how many
feedstocks one run collects.

```sh
fsm fetch open-prs    # every open PR on any feedstock -> open-prs.json (full snapshot)
fsm fetch main-ci     # CI of every feedstock's latest default-branch commit -> main-ci.json
```

`fetch open-prs` needs a token. It is independent of the tiers: one org-wide search sweep covers
every feedstock, and `generate site-data` joins it onto each maintainer's profile.

`fetch main-ci` needs a token (`--token`, `GITHUB_TOKEN`, `GH_TOKEN` or `gh auth login`, like
`fetch site-data`) and `maintainers.json` (for the list of feedstocks). It covers every
feedstock, about a thousand one-point GraphQL requests. `generate site-data` puts each
maintainer's failing feedstocks on the "Failing builds" tab of their profile, and each feedstock's
status in the CI column of their Feedstocks table.

### 4. History

```sh
fsm fetch maintainer-history-backfill     # one-off, slow: the full history from the GitHub API
fsm generate maintainer-history-append    # recurring: this month's snapshot
fsm fetch feedstock-count-history-backfill
fsm generate feedstock-count-append
```

### 5. Site

```sh
fsm generate site-data    # writes web/static/data/** ([data] site_output_dir)
pixi run build-web
```

`site-data` requires `maintainers.json`, `maintainer-info.json`, `maintainer-graph.json`,
`package-names.json`, `package-maintainers.json`, `package-downloads.json`, `package-graph.json`
and `transitive-dependencies.json`. The other inputs are optional; missing ones are skipped
with a warning.

## Re-running and CI

The fetch commands are resumable: entries already fetched are skipped. Pass `--force` to
refetch everything. In CI, `data/` (minus caches) is archived between runs, together with its
`.fsm-pipeline-state.json`. `cold-start.yml` runs the same pipeline with one routine in full.
