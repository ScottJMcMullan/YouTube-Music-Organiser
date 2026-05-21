# Cookbook

Recipes for common workflows. All snippets assume you've completed
[Install](install.md) and [Auth setup](auth.md).

## Adding new music to your library

The library cache is a *snapshot* — it only knows about what you'd
added at the time of the last `library refresh`. When you save new
artists, albums or tracks via the YouTube Music UI, you need to
refresh before they show up in a sync.

### New music for artists/albums already in your rules

The common case. You don't have to edit `rules.yaml` at all — the
existing rules will sweep the new tracks in automatically. One
command:

```bash
ytm-organiser sync --refresh
```

`--refresh` rescans the library, then runs the planner with the fresh
snapshot. Review the diff; if it's right, commit:

```bash
ytm-organiser sync --refresh --apply
```

If you sync regularly enough that drift between scans is unlikely
(e.g. once a day on a cron), you can split the two:

```bash
ytm-organiser library refresh   # rescan when convenient
ytm-organiser sync --apply      # later: plan and commit using the cached scan
```

### New music that doesn't fit any existing rule

The fastest way to spot unclaimed music is `library audit`:

```bash
ytm-organiser library audit
```

This reports coverage (e.g. *"245 / 278 artists (88%)"*) and lists
the orphan artists / albums / tracks no rule references — the bit
that tells you *"these are the artists I added but never wrote rules
for"*. Pass `--show-all` to see everything; `--limit 25` for a wider
default head; `--rules path/to/rules.yaml` for a non-default location.

Once you know what's orphan, decide whether to add rules by hand or
ask the LLM to do it:

```bash
ytm-organiser library refresh
ytm-organiser init --refine "audit my library against the existing rules.yaml and propose additions for anything that isn't covered. Keep existing playlists intact."
```

…or for the bring-your-own-LLM workflow:

```bash
ytm-organiser library refresh
ytm-organiser library export > prompt.txt
# Paste prompt.txt into Claude.ai or Claude Code, ask the same question.
```

Or — just edit `rules.yaml` by hand to add the new entity. Run
`library show` to refresh your memory of what's in the snapshot, and
the [schema reference](rules-schema.md) for the YAML shape.

### Recommended cadence

- **Frequent listener** (adds music weekly): `sync --refresh` once a
  week. Drift stays small, dry-runs stay readable.
- **Occasional listener** (adds music monthly): just run
  `sync --refresh` whenever you fancy. The library is small enough
  that a refresh takes seconds.
- **Set-and-forget**: schedule it. See [Scheduled sync via launchd
  (macOS)](#scheduled-sync-via-launchd-macos) and
  [Scheduled sync via systemd (Linux)](#scheduled-sync-via-systemd-linux)
  below. A daily cron with `--apply --refresh` keeps everything in
  lock-step without you thinking about it.

## Same artist in many playlists

This is the whole point — just list the artist under each playlist that
should contain them.

```yaml
playlists:
  Folk Metal:
    include:
      - artist: { id: UC_TheHu, name: "The Hu" }
      - artist: { id: UC_Eluveitie, name: "Eluveitie" }
  Mongolian Metal:
    include:
      - artist: { id: UC_TheHu, name: "The Hu" }
      - artist: { id: UC_TenggerCavalry, name: "Tengger Cavalry" }
```

## A franchise playlist plus a genre umbrella

The Halo soundtracks live in both a dedicated Halo playlist and a broader
*video game music* one:

```yaml
playlists:
  Halo:
    title: "Halo OST"     # explicit display title; the key is the CLI handle
    include:
      - album: { id: MPREb_HaloCE }
      - album: { id: MPREb_Halo2v1 }
      - album: { id: MPREb_Halo3 }

  Video Game Music:
    include:
      - album: { id: MPREb_HaloCE }
      - album: { id: MPREb_Halo2v1 }
      - album: { id: MPREb_Halo3 }
      - artist: { id: UC_NobuoUematsu, name: "Nobuo Uematsu" }
```

## Excluding the live record

```yaml
playlists:
  Studio Sessions:
    include:
      - artist: { id: UC_TheBand }
    exclude:
      - album: { id: MPREb_TheLiveRecord }
```

## Cherry-picking one track despite an album exclude

```yaml
playlists:
  Curated:
    include:
      - album: { id: MPREb_TheAlbum }
      - track: { id: vid_special }     # survives the exclude below
    exclude:
      - album: { id: MPREb_TheAlbum }
```

Result: only `vid_special` ends up in the playlist. The track-level
include beats the album-level exclude.

## Scope a single playlist for fast iteration

While tuning one playlist, scope the dry-run so you don't wait for the
whole sync plan:

```bash
ytm-organiser sync --playlist "Folk Metal"
```

`sync` is dry-run by default; add `--apply` only when you want changes
to land. `--playlist` is repeatable, so you can scope to a small set:

```bash
ytm-organiser sync -p "Folk Metal" -p "Mongolian Metal"
```

The shell quotes are needed when a key contains spaces.

## Scheduled sync via launchd (macOS)

`~/Library/LaunchAgents/io.github.ytm-organiser.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>io.github.ytm-organiser</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/local/bin/ytm-organiser</string>
    <string>sync</string>
    <string>--apply</string>
    <string>--refresh</string>
    <string>--rules</string>
    <string>/Users/you/path/to/rules.yaml</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key><integer>3</integer>
    <key>Minute</key><integer>0</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>/tmp/ytm-organiser.log</string>
  <key>StandardErrorPath</key>
  <string>/tmp/ytm-organiser.err</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>YTM_ORGANISER_OAUTH_CLIENT_ID</key><string>...</string>
    <key>YTM_ORGANISER_OAUTH_CLIENT_SECRET</key><string>...</string>
  </dict>
</dict>
</plist>
```

Load it: `launchctl load ~/Library/LaunchAgents/io.github.ytm-organiser.plist`.

## Scheduled sync via systemd (Linux)

`~/.config/systemd/user/ytm-organiser.service`:

```ini
[Unit]
Description=Reconcile YouTube Music with rules.yaml
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory=%h/projects/music
ExecStart=%h/.local/bin/ytm-organiser sync --apply --refresh
Environment=YTM_ORGANISER_OAUTH_CLIENT_ID=...
Environment=YTM_ORGANISER_OAUTH_CLIENT_SECRET=...
```

`~/.config/systemd/user/ytm-organiser.timer`:

```ini
[Unit]
Description=Daily ytm-organiser sync

[Timer]
OnCalendar=*-*-* 03:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

Then `systemctl --user enable --now ytm-organiser.timer`.

## Detecting drift in CI

Useful if you keep `rules.yaml` in a repo and want CI to alert when the
YouTube Music side has drifted (someone added tracks manually, or you
forgot to sync after editing rules):

```bash
ytm-organiser sync --refresh > plan.txt
grep -q "Nothing to do" plan.txt || {
  echo "Drift detected:"
  cat plan.txt
  exit 1
}
```

`sync` exits non-zero only on errors. The grep is what turns drift into a
failed job.
