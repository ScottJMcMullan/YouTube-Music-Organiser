# ytm-organiser

`ytm-organiser` keeps your YouTube Music playlists in lock-step with a
small YAML file you own and edit. Drop an artist into a playlist; the next
sync pulls every track of theirs in your library into that playlist. Move
them out; the next sync removes the tracks. Anything you added manually
that doesn't match the rules gets cleaned up. **The YAML is the source of
truth.**

```yaml
playlists:
  Folk Metal:
    include:
      - artist: { id: UCxxx, name: "The Hu" }
      - artist: { id: UCyyy, name: "Eluveitie" }
```

## What it does

- **Rules-driven.** Artist-, album-, and track-level rules with explicit
  precedence (track > album > artist; excludes always beat includes).
- **Dry-run first.** `sync` is a dry-run by default; you have to pass
  `--apply` to actually change anything.
- **Idempotent.** Re-runs are no-ops when nothing has changed.
- **Corrective.** Manual additions to managed playlists that don't match
  your rules are removed on the next sync.
- **Hands-off elsewhere.** Only playlists declared in `rules.yaml` are read
  or written. Everything else on your account is ignored.
- **LLM bootstrap.** First-time setup asks Claude to draft a starter
  `rules.yaml` from a scan of your library.
- **Local cache.** Library snapshots live in SQLite under
  `~/.cache/ytm-organiser/`, so dry-run iteration is instant.

## Get started

1. [Install](install.md).
2. [Authenticate](auth.md).
3. `ytm-organiser library refresh` — scan your library.
4. `ytm-organiser init` — let Claude propose a starter `rules.yaml`.
5. `ytm-organiser sync` — see exactly what would change (dry-run by default).
6. `ytm-organiser sync --apply` — let it land.

## Ongoing use

Whenever you add new music in YouTube Music:

```bash
ytm-organiser sync --refresh           # re-scan, then dry-run
ytm-organiser sync --refresh --apply   # commit
```

See [Cookbook → Adding new music to your library](cookbook.md#adding-new-music-to-your-library)
for the full ongoing-use workflow, scheduled syncs, and what to do
when new music doesn't fit any existing rule.

## Disclaimer

`ytm-organiser` is unofficial and unaffiliated with Google or YouTube. It
uses the same web endpoints as the YouTube Music browser client via
[ytmusicapi](https://github.com/sigma67/ytmusicapi), with the same
caveats: heavy automated use may trip rate limits or other protections.
