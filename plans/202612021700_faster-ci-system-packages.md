# Faster CI: the system packages each job uses, cached

**Status:** In progress

Implements `specs/ci.md` ("System packages"). Delivers Linux jobs that install only the system packages they use — the static gate nothing on a uv cache hit, the fast tier no GStreamer — and an install that reads the `.deb` files from an Actions cache instead of the archive mirror, whose slow spells cost a fast-tier run over eight minutes. Leaves the same change in the sibling repositories (Pictionagent, the bridge) to their own plans.

## Scope

- `.github/actions/apt-install/action.yml` — new: the composite action, a list installed through a weekly cache of its `.deb` files
- `.github/workflows/ci.yml` — uv pinned (`UV_VERSION`) and its version in the uv cache key, since the cache had silently stopped holding the built wheels; `APT_PACKAGES` split into `APT_RUNTIME`, `APT_BUILD` and `APT_GSTREAMER`; the uv step before the system packages in every job; each job's install through the action, `APT_BUILD` only on a uv cache miss
- `specs/ci.md`, `specs/_index.md` — the three lists and the cache; `Updated`, then `Implemented`
- `AGENTS.md` — `.github/actions/` in the layout table

## Steps

1. The composite action: a key from the image, the sorted list's hash and the ISO week; `actions/cache/restore` with the list's earlier weeks as fallback; `apt-get update`, then `apt-get install --no-install-recommends` with `Dir::Cache::Archives` in the action's own directory; `apt-get autoclean`; the directory handed back to the runner's user; `actions/cache/save` when the restore was not an exact hit.
2. The workflow: the three lists in `env`; `setup-uv` given an `id` and moved ahead of the system packages; `check` installs `APT_BUILD` only on a miss; the fast tier on Linux `APT_RUNTIME` plus `APT_BUILD` on a miss; each end-to-end job `APT_RUNTIME`, `APT_GSTREAMER`, `APT_BUILD` on a miss and its own extras.
3. uv pinned at the version the jobs install today, `UV_VERSION`, passed to `setup-uv` and appended to `.ci-source-builds`, so a bump changes the key.
4. The spec and the map, as scoped.

## Verification

- On the pull request: every job green; the static gate installs nothing (uv cache hit); the fast tier on Linux passes with `APT_RUNTIME` alone. The first run saves the `.deb` caches; a second run restores them and downloads nothing (`0 newly installed`… the action's line: as many files restored as cached).
- A uv cache miss, forced once with a temporary `cache-suffix` on the uv step and reverted: `APT_BUILD` is installed, PyGObject, pycairo and `aec-audio-processing` build, the jobs pass.
- The end-to-end jobs, started by hand on the branch (`workflow_dispatch`): both pass with their lists through the action.
- `uv run pytest tests/test_project_map.py tests/test_docs.py`.

Mark this plan `Done` (here and in [_index.md](_index.md)) only once all pass; then `specs/ci.md` returns to `Implemented`.
