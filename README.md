# feedstock-maintainers

[![CI](https://github.com/travishathaway/feedstock-maintainers/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/travishathaway/feedstock-maintainers/actions/workflows/ci.yml)

> [!WARNING]
> **Experimental project** for gathering insights into who maintains [conda-forge](https://conda-forge.org/)
> feedstocks: how many people maintain each package, who co-maintains with whom, and what that
> collaboration network looks like as a whole. This is exploratory tooling, not a production
> service — expect rough edges and breaking changes.

The project has two parts:

- **CLI (Python)** — scrapes `extra.recipe-maintainers` (and the real conda package name(s)) out
  of every feedstock's recipe in
  [conda-forge/feedstocks](https://github.com/conda-forge/feedstocks), fetches each maintainer's
  public GitHub profile, builds a maintainer collaboration graph and a conda package dependency
  graph, and links the two together so you can ask things like "who maintains package X?" or
  "which heavily-depended-on packages have the fewest maintainers?".
- **Web app (Svelte)** — browse maintainer and package profiles, the collaboration graph, feedstock health and history.

## How it works

The CLI is split into three pipelines that build on each other. Each command reads its inputs
from local JSON files (or, for `fetch` and the repodata-based `generate` commands, the network) and writes its output to a local JSON file, so you can re-run any single
step without redoing the ones before it.

### 1. Maintainer pipeline

Who maintains each feedstock, and how are maintainers connected to each other?

1. `fetch feedstocks` downloads `.gitmodules` from `conda-forge/feedstocks` directly (no local
   checkout needed) and fetches each feedstock's `recipe/recipe.yaml` (or `recipe/meta.yaml`)
   into a local cache (`recipe_cache/` by default).
2. `generate maintainers` parses the cached recipes and writes two files in one pass:
   - `maintainers.json` — `extra.recipe-maintainers` per feedstock.
   - `package-names.json` — the real, installable conda package name(s) each feedstock's recipe
     declares (see [Linking maintainers to packages](#linking-maintainers-to-packages) below).
3. `fetch maintainer-info` looks up each unique maintainer username against the GitHub Users API
   and writes their public profile info to `maintainer-info.json`. Usernames that can't be
   resolved (deleted/renamed accounts, persistent fetch failures) are logged with a reason to
   `maintainers-not-found.json` — a useful signal for spotting feedstocks that may be abandoned.
4. `generate maintainer-graph` combines `maintainers.json` and `maintainer-info.json` into a
   [graphology](https://graphology.github.io/)-format graph — maintainers as nodes, shared
   feedstocks as weighted edges — for the web app to render.

### 2. Package pipeline

What depends on what, across the whole conda-forge ecosystem?

5. `generate package-graph` builds a directed dependency graph (package -> its dependencies) by
   downloading `repodata.json.zst` (the conda channel index) straight from conda-forge for one or
   more `--platform`s.
6. `generate transitive-dependencies` builds the same graph and ranks every package by how many
   other packages depend on it only *transitively* (through a chain of dependencies) and never
   directly — the ecosystem's "hidden" load-bearing packages.

### 3. Linking maintainers to packages

Feedstock names and conda package names usually match, but not always (a feedstock can produce
several packages, e.g. `boost` -> `libboost`, `libboost-devel`, ...; or a differently-cased/named
package). `package-names.json` from step 2 resolves that, so the two pipelines can be joined by
real package name:

7. `generate package-maintainers` joins `package-names.json` with `maintainers.json` into
   `package-maintainers.json` — `{package_name: [maintainer_login, ...]}`. This directly answers
   "who maintains package X?".
8. `generate maintainer-coverage` joins `transitive-dependencies.json` with
   `package-maintainers.json` into `maintainer-coverage.json`: overall stats (mean/median/stddev
   of maintainers per package) plus every package ranked by a `risk_score`
   (`transitive_dependents / (maintainer_count + 1)`) — packages that are heavily depended on but
   have relatively few maintainers sort first.

## Development

### Prerequisites

- [Pixi](https://pixi.sh/) for the Python CLI
- [Docker](https://www.docker.com/) and Docker Compose for the web app

### Creating a GitHub token

Fetching goes much faster, and much further, with a GitHub token:

- Without a token, feedstock recipes are fetched anonymously from `raw.githubusercontent.com`
  and the GitHub Users API is capped at 60 requests/hour.
- With a token, recipes are fetched via the authenticated Contents API and the Users API allows
  5,000 requests/hour, with proactive rate-limit pacing based on GitHub's real `X-RateLimit-*`
  headers.

To create one: on GitHub, go to **Settings → Developer settings → Personal access tokens → Fine-grained
tokens**, generate a new token with no special scopes (all endpoints used here are public, read-only
data), and copy it somewhere safe.

Set it as an environment variable rather than passing `--token` on the command line, so it doesn't
end up in your shell history:

```sh
export GITHUB_TOKEN='ghp_...'
```

### Running the CLI

`feedstock-maintainers` and `fsm` are equivalent entrypoints (`fsm` is just shorter to type).

The commands depend on each other's output files, so the order matters. `fsm run` runs all of
them in the right order, one at a time, with every data file in `data/` (set in
[`fsm.toml`](fsm.toml)):

```sh
pixi install
export GITHUB_TOKEN='ghp_...'
pixi run fsm run --dry-run    # the plan and each step's command; runs nothing
pixi run fsm run              # collect and process everything that changed since the last run
pixi run fsm status           # what is in data/, and how each step last went
```

From nothing, [`scripts/bootstrap.sh`](scripts/bootstrap.sh) runs everything in full. See
[`docs/bootstrapping.md`](docs/bootstrapping.md) for the options, the configuration file and the
individual commands. Every command has `--help` for its options (e.g. `fsm run --help`).

Run the Python test suite and the linters with:

```sh
pixi run test
pixi run lint
```

### Fetching live site data for local testing

The web app and its tests need the JSON data that `generate site-data` produces. You don't have
to collect its inputs yourself: every `update.yml` run uploads them all (recipe cache,
maintainers, graphs, download stats, health, ...) as one `recipe_cache.tar.gz` in its
`recipe-cache` artifact, the same archive `pages.yml` deploys the site from. `fetch site-data`
downloads the newest one and extracts it into `data/`, and `generate site-data` then builds
`web/static/data/` from it. One task does both:

```sh
pixi run site-data
```

Or step by step:

```sh
pixi run fetch-site-data       # download + extract the latest artifact into data/
pixi run generate-site-data    # build web/static/data/ from it
```

GitHub only lets you download Actions artifacts with a token, even from public repositories.
`fetch site-data` uses `--token`, else `GITHUB_TOKEN` or `GH_TOKEN`, else `gh auth token`, so
being logged in with the GitHub CLI is enough.

The command asks which GitHub repository to fetch from (`OWNER/NAME`), because you may run the
workflows in your own copy of this repository. Skip the prompt with `--repo` or by setting
`FSM_SITE_REPO`:

```sh
pixi run fetch-site-data --repo your-user/feedstock-maintainers
FSM_SITE_REPO=your-user/feedstock-maintainers pixi run site-data
```

Artifacts are kept for one day, so the repository needs a recent successful `update.yml` (or
`cold-start.yml`) run. Use `--dest DIR` to extract somewhere other than the current directory.
`generate site-data` writes the full dataset (every maintainer and package profile), so
`pnpm build` prerenders the whole site, just like the deployed one.

### Running the web app

With the data fetched as above (the app reads `web/static/data/`):

With Docker Compose:

```sh
cd web
docker compose up
```

This builds the container, installs dependencies, and starts the Vite dev server at
[http://localhost:5173](http://localhost:5173) with hot reload enabled.

Without Docker, from the `web` directory:

```sh
pnpm install
pnpm dev
```

### Testing the web app

From the `web` directory:

```sh
pnpm check       # svelte-check / TypeScript
pnpm test        # Vitest unit tests for the modules in src/lib
pnpm test:e2e    # Playwright end-to-end tests against the production build
```

The end-to-end tests always run against **live data**: run `pixi run site-data` first (the tests
refuse to start without it). They read the fetched JSON to work out what each page should
show, instead of hard-coding numbers, so they keep working as the dataset changes. Requests to
anything other than the local preview server are blocked, so the tests don't depend on GitHub
avatars or the conda repodata the package page queries. The first run needs
`pnpm exec playwright install chromium`.

### Continuous integration

[`ci.yml`](.github/workflows/ci.yml) runs on every pull request and on pushes to `main`: the
Python tests, the linters and type checks (`pixi run lint`), the web type check and unit tests,
and the end-to-end tests. The end-to-end job fetches the data from this repository's own
deployed site, so it depends on GitHub Pages being up; set a repository variable named
`SITE_REPO` (`OWNER/NAME`) to test against a different deployment.

## Contributing

Contributions are welcome! A few general guidelines:

- Open an issue before starting significant work, to discuss the approach first.
- Keep pull requests focused — one logical change per PR.
- Add or update tests for any behavior change (`pixi run test` for the CLI, `pnpm test` and
  `pnpm test:e2e` in `web/` for the web app).
- Follow the existing code style; there are no strict formatter/linter requirements enforced yet.
- Make sure existing tests pass before opening a PR (CI runs them all).
- Be respectful and constructive in issues and reviews.

## License

[MIT](LICENSE)
