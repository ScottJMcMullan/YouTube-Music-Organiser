# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **Bootstrap defaults to Claude Opus 5.5.** `init` now uses
  `claude-opus-5-5` at effort `medium`, streams the response, allows
  up to 64,000 output tokens (thinking included), and opts in to
  server-side refusal fallbacks. A refusal or a response cut off at
  the token limit now fails with a clear error instead of a missing
  YAML block.
- **Runtime dependencies moved to new majors.** `anthropic` 2.x
  (Claude API version `2026-10-21`), `rich` 15 and `filelock` 4.
- **Bootstrap prompt now demands 100% coverage.** The default
  user-instruction block has been rewritten: every track must end up
  in at least one playlist, with a single named catch-all (e.g.
  `Liked Singles`, `Miscellaneous`) for songs that don't fit any
  natural category. Single-song playlists are explicitly discouraged.
  Replaces the previous "lean conservative; resist creating a
  playlist for which only one or two tracks qualify" framing, which
  left long tails of orphan tracks.
- **Bootstrap prompt now requires Claude to declare uncertainty.**
  Responses must include a Markdown `## Items needing your input`
  section listing low-confidence categorisations with concrete
  `ytm-organiser init --refine "..."` commands the user can run.
  When Claude has no uncertainty, the section still appears with the
  literal text `All categorisations are confident.` so users always
  know it ran.
- **Library export now ships enriched metadata to the LLM.** The
  JSON Claude receives via `init` (and via `library export`) now
  includes:
  - `track_count` on every artist and album entry — lets Claude
    rank by importance instead of mentally aggregating thousands
    of rows.
  - `same_name_as: [...]` on artists that share a display name
    with other artists in the library — surfacing YouTube Music's
    "one act, multiple browse IDs" cases (e.g. Doc & Merle Watson)
    so the LLM puts every variant into the same rule.
  - `possible_variant_of: [parent_id, ...]` on collaboration
    entries whose names split into segments matching other known
    artists (e.g. `Clutch, Jean-Paul Gaster, Tim Sult, and Dan
    Maines` is flagged as a variant of `Clutch`). Lets the LLM
    cover the collab via the parent's rule or an album rule
    instead of leaving its tracks orphan.
- **System prompt strengthens "prefer album rules"** — explicitly
  notes that collaboration tracks have synthetic artist IDs, so
  artist rules miss them, but album rules don't.
- **Playlist keys are now human-readable.** The strict
  `kebab-or-snake-case` constraint is gone; keys may be 1–100
  characters of anything except ASCII control characters. Spaces,
  capitals, punctuation, and Unicode are all valid. Practical effect:
  you can write `Folk Metal:` instead of `folk-metal:`, and the key
  doubles as the display title (the `title:` field is now optional
  and defaults to the key — set it explicitly only when the display
  title should differ from the key). CLI flags with spaces require
  quoting at the shell: `--playlist "Folk Metal"`.
- Bootstrap prompt no longer instructs Claude to propose a fixed
  count of playlists. Instead, the LLM is asked to pick whatever
  count the library naturally suggests, with explicit guidance to
  lean conservative — prefer one well-curated playlist to two
  overlapping ones, and resist creating a playlist that only one or
  two tracks qualify for.
- Bootstrap prompt's response-format section now instructs the LLM
  to **write `./rules.yaml` directly** when it has file-write tools
  available (Claude Code, agents with a Write tool), eliminating the
  copy-paste step in the bring-your-own-LLM workflow. The fenced-
  block fallback remains the default for chat-only interfaces and
  for the API-driven `init` command (which doesn't pass tools).
- Examples (`rules.minimal.yaml`, `rules.full.yaml`, `rules.halo.yaml`)
  and all docs updated to use plain-English keys.

### Added

- **Python 3.14 and 3.15 support.** CI now tests every supported
  version on Linux and macOS.
- **`ytm-organiser library audit`** — read-only command that reports
  coverage of the cached library by your rules. Headline summary
  (`X / Y tracks / artists / albums claimed by ≥1 rule`) plus
  listings of orphan artists / albums / tracks (entities no rule
  references) and stale rule entries (rule IDs not in the snapshot).
  Flags: `--rules`, `--limit`, `--show-all`. Pure — never hits YTM.
- **`ytm-organiser library diff`** — runs a live library scan and
  shows what would change if you ran `library refresh`, *without*
  writing to the cache. Useful to check whether you've added music
  since the last refresh.
- `RulesFile.effective_title(key)` helper that returns
  `rule.title or key`. Callers should use this rather than reading
  `rule.title` directly.
- `auth login` now supports three non-interactive input modes for
  large pastes that hang terminals:
  - **`--headers-file FILE`** — read the headers or cURL command from
    a file.
  - **Piped stdin** — `pbpaste | ytm-organiser auth login --force`
    (macOS) or `xclip -selection clipboard -o | ytm-organiser auth
    login --force` (Linux). Detected via `isatty()`; the panel is
    suppressed and stdin is read directly.
  - Direct paste into the terminal still works for normal-sized
    inputs.
- `auth login` now accepts a Chrome **"Copy as cURL (bash)"** command
  as input. We parse `-H` / `--header` flags (and `-b` / `--cookie`
  for older Chrome variants) and convert them to the
  `Key: Value` block ytmusicapi's `setup_browser` consumes. This
  works regardless of whether your Chrome shows the **Raw** toggle on
  the Request Headers section, and captures HttpOnly cookies the
  same way the Network-tab Raw paste does.

### Fixed

- **Artist-level rules now match.** ytmusicapi returns artist
  identifiers in two different shapes — `MPLAUC...` from
  `get_library_artists()` and bare `UC...` from track-level
  `artists[].id` — and the scanner stored them verbatim. The
  planner's `tracks_by_artist(rule.id)` then never matched anything
  because the rule had the `MPLAUC...` form (from the library
  export Claude saw) while track records used `UC...`. The scanner
  now normalises every artist ID to the `MPLAUC...` form at ingest
  time. Run `library refresh` after upgrading to repopulate the
  cache with normalised IDs.
- Documentation no longer recommends `document.cookie` as the
  "easy path" for browser auth. JavaScript can't read HttpOnly
  cookies, so a `document.cookie` paste silently misses the
  authentication cookies (`HSID`, `SSID`, `__Secure-1PSID`,
  `__Secure-3PSID`) and YouTube Music treats every request as
  signed-out (symptom: `library refresh` returns 0/0/0 and the API
  responds "Sign in to listen to your liked tracks"). The CLI
  panel and `docs/auth.md` now lead with the Network-tab Request
  Headers paste, which captures the HttpOnly cookies because the
  browser includes them on real outgoing requests. The cookie-only
  code path is still in place as a fallback for unusual setups
  where it works, but is no longer advertised. Added a
  troubleshooting entry for the 0/0/0 symptom.
- `auth login` now synthesises a placeholder `Authorization: SAPISIDHASH …`
  header into the saved browser-auth file so that
  `ytmusicapi.auth.auth_parse.determine_auth_type` flags it as `BROWSER`
  rather than misclassifying it as `OAUTH_CUSTOM_CLIENT`. The real
  `SAPISIDHASH` is regenerated per-request from the cookie; our value
  exists purely as a type marker. Without this, pasted-cookie flows
  failed with `YTMusicUserError: oauth JSON provided via auth argument,
  but oauth_credentials not provided`.
- `auth login` now blocks on stdin until the user has approved access in
  Google's UI before calling `token_from_code`, which previously raced
  Google's "authorization_pending" response and wrote a broken token
  file. The bad file caused `RefreshingToken.__init__() got an
  unexpected keyword argument 'error'` on the next `library refresh`.
- `auth login` no longer adds an `issued_at` field to the saved token,
  which was unknown to `ytmusicapi.RefreshingToken` and caused another
  `TypeError` on read. `auth status` now derives the issued time from
  the file's mtime.
- `auth login` now validates the token response — it raises an
  `AuthError` with the Google error code if the response is an
  `authorization_pending`, `expired_token`, `access_denied`, etc. rather
  than silently writing the error response as a token.
- Documentation referenced Linux-only XDG paths
  (`~/.config/ytm-organiser/`, `~/.cache/ytm-organiser/`) that don't
  apply on macOS or Windows. [docs/install.md](docs/install.md) now lists
  the per-platform locations.

### Added

- **Browser-cookie authentication, now the default for `auth login`.**
  Accepts either a full block of request headers copied from DevTools,
  *or* a bare `document.cookie` string pasted from the browser
  Console. ytm-organiser detects which format you pasted and synthesises
  any missing headers (`x-goog-authuser: 0` is added by default). This
  bypasses the Google Cloud / OAuth dance entirely and works around
  Google Workspace policies that block third-party OAuth on managed
  accounts. The previous OAuth device flow is still available behind
  `auth login --oauth`.
- `auth status` now reports which credential method is active
  (`browser` or `oauth`) and adjusts the displayed expiry accordingly
  (browser auth has no fixed expiry).
- `auth logout` now deletes both browser and OAuth credentials if both
  are present, rather than just one.
- `YTMClient.from_default_credentials` (alias `from_default_token`)
  auto-detects which credential file to use, preferring the most
  recently modified when both exist.
- `library export` command for bring-your-own-LLM workflows: prints the
  same Claude-ready prompt that `init` would send (system prompt +
  library JSON + instruction stub) to stdout, ready to paste into
  Claude.ai, Claude Code, or any chat interface. Use `--json` to emit
  only the library data. Removes the hard `$ANTHROPIC_API_KEY`
  requirement for users whose Claude access is managed centrally.
- `truststore` is now a required dependency and is injected into Python's
  SSL machinery at package init. HTTPS calls to Google, YouTube Music,
  and Anthropic now use the OS trust store (Keychain on macOS, the
  Windows store on Windows), which fixes
  `certificate verify failed: unable to get local issuer certificate`
  errors for users behind corporate VPNs that do TLS inspection.

### Changed

- `docs/auth.md` updated for Google's 2026 Auth Platform UI: the OAuth
  consent screen now lives under "Google Auth Platform → Branding /
  Audience / Data Access", and OAuth clients are created under "Google
  Auth Platform → Clients" rather than "APIs & Services → Credentials".
- `docs/auth.md` now reminds users to restart their shell or `source`
  their rc file after exporting the OAuth env vars, and includes a
  one-liner to confirm they're visible.
- `docs/auth.md` calls out the "Testing" status trap: while the app is
  in Testing the device flow only works for accounts on the test-users
  list. Also calls out the Google Workspace policy gotcha for
  third-party OAuth.
- `docs/troubleshooting.md` has a dedicated entry for Google's
  `Error 403: access_denied` page, with the exact console URL and the
  reset-the-token-file step.

## [0.1.0] - 2026-05-15

### Added

- Initial release.
- `auth login`, `auth status`, `auth logout`: OAuth device flow for the
  YouTube Music API.
- `library refresh`, `library show`: SQLite-backed library snapshot cache.
- `init` (LLM bootstrap), `init --refine`, `init --accept`, `init list`:
  Claude-driven first-time setup with prompt caching.
- `sync` (dry-run by default), `sync --apply`, `sync --refresh`,
  `sync --strict`, `sync --playlist`: planner + executor with batched,
  resumable writes.
- Rules schema v1 with playlist-keyed YAML, artist/album/track rule kinds,
  include/exclude precedence (track > album > artist; excludes beat
  includes), and pydantic-validated round-tripping via ruamel.yaml.
- Documentation site (mkdocs-material), example rules files, full type
  hints (`mypy --strict`), and `ruff`-enforced docstrings on public APIs.

[Unreleased]: https://github.com/scott-mcmullan/ytm-organiser/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/scott-mcmullan/ytm-organiser/releases/tag/v0.1.0
