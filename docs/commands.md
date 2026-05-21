# Command reference

Run `ytm-organiser --help` (or `<subcommand> --help`) for the canonical
flag set. This page expands on each command with usage notes and exit
codes.

## Global flags

| Flag | Purpose |
| ---- | ------- |
| `--version`, `-V` | Print the installed version and exit. |
| `--help` | Show help for the top-level CLI or any subcommand. |

## `auth`

### `auth login`

```bash
ytm-organiser auth login [--force] [--oauth]
```

By default, captures **browser cookies** from a Chrome/Firefox/Safari
*Copy as cURL (bash)* command pasted into stdin. ytm-organiser parses
the cURL command, extracts the cookies and other request headers, and
writes a credential file to your config directory with mode `0600`.

| Flag | Effect |
| ---- | ------ |
| `--force`, `-f` | Overwrite an existing credential file without asking. |
| `--oauth` | Use Google's limited-input device flow instead of browser cookies. Requires `$YTM_ORGANISER_OAUTH_CLIENT_ID` and `$YTM_ORGANISER_OAUTH_CLIENT_SECRET`. |
| `--headers-file FILE` | Read the cURL command from this file instead of stdin. Use this when pasting a long cURL into your terminal is unreliable. |

Piped stdin also works and skips the interactive panel:

```bash
pbpaste | ytm-organiser auth login --force                     # macOS
xclip -selection clipboard -o | ytm-organiser auth login --force   # Linux
```

See [Auth setup](auth.md) for the full walkthrough of either method.

### `auth status`

```bash
ytm-organiser auth status
```

Prints the auth method, path, opaque account label, and issued/expires
timestamps for the active credential. Exits non-zero if no credential
is on disk. If both browser and OAuth files exist, reports on whichever
is more recently modified.

### `auth logout`

```bash
ytm-organiser auth logout
```

Deletes any local credential file (both browser and OAuth, if both
present). **Does not** revoke the OAuth grant on Google's side — visit
<https://myaccount.google.com/permissions> for that.

## `library`

### `library refresh`

```bash
ytm-organiser library refresh
```

Scans your YouTube Music library and writes a fresh snapshot to the SQLite
cache. Required before the first `sync` and any time you want the planner
to see additions you've made since the last scan.

The cache lock prevents concurrent refreshes from racing. Old snapshots
are garbage-collected to the last three.

### `library show`

```bash
ytm-organiser library show
```

Prints a summary of the most recent cached snapshot. Exits non-zero when
the cache is empty.

### `library audit`

```bash
ytm-organiser library audit [--rules PATH] [--limit N] [--show-all]
```

Audits the cached library against your rules. Reports coverage
(percentage of tracks/artists/albums claimed by ≥1 rule), lists orphan
entities that no rule references, and surfaces stale rule entries whose
IDs aren't in the snapshot any more. Read-only — never hits YTM or
mutates the cache.

| Flag | Effect |
| ---- | ------ |
| `--rules`, `-r PATH` | Path to the rules file. Default: `./rules.yaml`. |
| `--limit N` | Show only the top N orphans per section. Default: 10. |
| `--show-all` | Show every orphan rather than the top `--limit`. |

### `library diff`

```bash
ytm-organiser library diff [--limit N] [--show-all]
```

Runs a live library scan and shows what would change if you ran
`library refresh`, without actually writing to the cache. Useful when
you want to check whether you've added music since the last refresh.

| Flag | Effect |
| ---- | ------ |
| `--limit N` | Show only the top N items per added/removed section. Default: 20. |
| `--show-all` | Show every change rather than the top `--limit`. |

### `library export`

```bash
ytm-organiser library export [--json]
```

Prints a Claude-ready bootstrap prompt (system prompt + library JSON +
instruction stub) to stdout. Use this when you can't or don't want to
set `$ANTHROPIC_API_KEY` — paste the output into Claude.ai, Claude Code,
or any chat interface and save the YAML response as `./rules.yaml`. See
[Bootstrap → Bring your own LLM](bootstrap.md#bring-your-own-llm).

| Flag | Effect |
| ---- | ------ |
| `--json` | Emit only the library JSON, without the system prompt or instruction stub. |

## `init`

### `init` (no arguments)

```bash
ytm-organiser init [--yes]
```

Scans the library, builds a JSON representation, and asks Claude to draft
a starter `rules.yaml`. Writes the proposal to
`~/.cache/ytm-organiser/proposals/<timestamp>.yaml`.

| Flag | Effect |
| ---- | ------ |
| `--yes`, `-y` | Skip the cost-estimate confirmation. |

Requires `$ANTHROPIC_API_KEY` to be set.

### `init --refine`

```bash
ytm-organiser init --refine "make folk metal stricter"
```

Loads the most recent proposal and asks Claude to refine it per the
instruction. Output is written as a new timestamped proposal — the
previous one is preserved.

### `init --accept`

```bash
ytm-organiser init --accept 20260514T193400Z [--out path/to/rules.yaml]
```

Copies the proposal at the given timestamp to `./rules.yaml` (or
`--out <path>`). The proposal file in the cache is left in place.

### `init list`

```bash
ytm-organiser init list
```

Lists every cached proposal with a one-line summary.

## `sync`

### `sync` (dry-run, default)

```bash
ytm-organiser sync [--rules PATH] [--refresh] [--strict] [--playlist KEY ...]
```

Computes the diff between `rules.yaml` and YouTube Music, prints it, and
exits without modifying anything.

| Flag | Effect |
| ---- | ------ |
| `--rules`, `-r PATH` | Path to the rules file. Default: `./rules.yaml`. |
| `--refresh` | Re-scan the library before planning. |
| `--strict` | Treat planner warnings (stale IDs, empty matches) as errors. |
| `--playlist`, `-p KEY` | Limit sync to one playlist. Repeatable. |

### `sync --apply`

```bash
ytm-organiser sync --apply [other flags]
```

Same flags as the dry-run, but actually writes the changes. Adds and
removes are batched (100 per call). The executor checkpoints progress to
`~/.cache/ytm-organiser/inflight/<run-id>.json` before each batch — if it
crashes, the next `sync` resumes from where it left off.

## Exit codes

| Code | Meaning |
| ---- | ------- |
| `0`  | Success (changes applied or dry-run completed with no errors). |
| `1`  | Generic error or partial execution failure. |
| `2`  | Configuration / rules-file problem (`ConfigError`). |
| `3`  | Authentication problem (`AuthError`). |
| `4`  | YouTube Music API error (`YTMClientError`). |
| `5`  | Rate-limited / retry budget exhausted (`RateLimitedError`). |
| `6`  | Cache problem — locked, missing, or corrupt (`CacheError`). |
| `7`  | Plan rejected (`PlanError`) — e.g. 5000-track cap exceeded. |
| `8`  | Bootstrap (LLM) error (`BootstrapError`). |
