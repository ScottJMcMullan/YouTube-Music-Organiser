# Rules schema reference

`rules.yaml` is the single source of truth for `ytm-organiser`. This page
documents every field, validation rule, and precedence relationship. The
authoritative definition lives in
[`ytm_organiser/rules/schema.py`](https://github.com/scott-mcmullan/ytm-organiser/blob/main/ytm_organiser/rules/schema.py)
— anything in this doc that disagrees is a bug.

## Quick reference

```yaml
version: 1                    # required; integer 1

defaults:                     # optional; see "Defaults" below
  on_duplicate: keep
  sort: library_order
  privacy: PRIVATE

playlists:                    # at least one entry required
  <Playlist Name>:            # human-readable; 1–100 chars, no control chars
    title: "<Display Title>"  # optional; defaults to the key
    description: "..."        # optional, max 300 chars
    privacy: PRIVATE          # optional override
    include:                  # list of rule entries
      - artist: { id: <id>, name: "..." }
      - album:  { id: <id>, name: "...", artist: "..." }
      - track:  { id: <id>, name: "...", artist: "..." }
    exclude:                  # same shape as include
      - track: { id: <id> }
```

## Top-level

### `version` (int, required)

Schema version. Must currently be `1`. The validator rejects any other
value; an incompatible change to the file shape will increment this
number.

### `defaults` (mapping, optional)

Defaults applied to every playlist when they don't override them
individually. All keys are optional.

| Key | Type | Default | Values |
| --- | ---- | ------- | ------ |
| `on_duplicate` | string | `keep` | `keep`, `error` |
| `sort` | string | `library_order` | `library_order`, `alphabetical`, `by_artist_then_album` |
| `privacy` | string | `PRIVATE` | `PRIVATE`, `UNLISTED`, `PUBLIC` |

`on_duplicate: error` makes the planner fail when several rules pull the
same track into one playlist. The default (`keep`) adds the track once and
records every matching rule in the dry-run trace — usually what you want.

### `playlists` (mapping, required, non-empty)

Map from playlist *key* to its rule block. The key is:

- the **display title** of the playlist on YouTube Music, unless you
  override it with an explicit `title:` field below;
- the **stable identifier** the CLI uses (`--playlist "Folk Metal"`).
  Quote at the shell if it contains spaces;
- 1–100 characters, no ASCII control characters; otherwise free-form.
  Spaces, capitals, punctuation, Unicode all permitted.
- **never** changed automatically — rename it yourself if you must.

You usually want the key to be the natural display title of the
playlist. Override `title:` only when you want the stable handle (the
key) to differ from what the user sees on YouTube Music — e.g. to
version it without changing the title shown to listeners.

## Per-playlist block

### `title` (string, optional)

Display title shown on YouTube Music. 1–150 characters. **Defaults to
the playlist key.** Set this explicitly only when the display title
should differ from the key.

### `description` (string, optional)

Description shown in YouTube Music. Up to 300 characters. Default empty.

### `privacy` (string, optional)

Playlist privacy. Overrides `defaults.privacy`. Values: `PRIVATE`,
`UNLISTED`, `PUBLIC`.

### `include` (list of rule entries, optional)

Rules that pull tracks into the playlist. Empty list is equivalent to
omitting the key.

### `exclude` (list of rule entries, optional)

Rules that block tracks from the playlist. Exclude rules win over include
rules at the same or lower precedence level — see [Precedence](#precedence).

## Rule entries

Each entry under `include`/`exclude` is a **single-key mapping**. The key
chooses the rule kind; the value carries the identifier and optional
display metadata.

```yaml
- artist: { id: <browse_id>, name: <display_name> }
- album:  { id: <browse_id>, name: <album_title>, artist: <artist_name> }
- track:  { id: <video_id>,  name: <track_title>, artist: <artist_name> }
```

Exactly one of `artist`, `album`, or `track` must be set. The validator
rejects entries with zero or multiple kinds.

### `id` (required)

The authoritative YouTube Music identifier:

- For `artist`: the browse ID (looks like `UCxxx`).
- For `album`: the browse ID (looks like `MPREb_xxx`).
- For `track`: the YouTube video ID.

**Matching is on `id` only.** Display fields are never used to match.
Renaming an artist in YouTube Music does not break your rules.

### `name` (optional)

Display name. Surfaces in dry-run output and saved plans. Has no effect
on matching. Use it as a comment for human readers.

### `artist` (optional, on `album` and `track` only)

Display artist name. Same status as `name` — human hint only.

## Precedence

Within a single playlist:

1. **Track-level exclude** always wins. The track is never added.
2. **Album-level exclude** wins over album-level and artist-level includes,
   but loses to a track-level include.
3. **Artist-level exclude** wins over an artist-level include only;
   album-level and track-level includes still pull the track in.
4. **Includes accumulate.** A track may be pulled in by several rules in
   the same playlist. The dry-run output lists every matching rule in
   `TrackAddition.reasons` so you can see why anything is anywhere.

### Worked example

```yaml
playlists:
  curated-hu:
    title: "Curated Hu"
    include:
      - artist: { id: UC_TheHu }
      - track:  { id: vid_special }
    exclude:
      - album: { id: MPREb_LiveRecord }
      - track: { id: vid_unwanted }
```

Effect, given a library with The Hu's studio and live albums:

- All studio-album tracks by The Hu **are** added (artist include).
- All `MPREb_LiveRecord` tracks **are not** added (album exclude beats
  artist include).
- `vid_special` **is** added even if it's on the live album (track include
  beats album exclude).
- `vid_unwanted` **is not** added (track exclude beats everything).

## Multi-membership

The same artist, album, or track can appear in any number of playlists.
This is the whole point — there's no need to "tag" or "label" anything,
just list it under each playlist that should contain it.

```yaml
playlists:
  Folk Metal:
    include:
      - artist: { id: UC_TheHu }
  Mongolian Metal:
    include:
      - artist: { id: UC_TheHu }     # same entity, different playlist
```

## Validation behaviour

- Unknown top-level keys are **rejected** (catches typos).
- Unknown keys inside a playlist block are **rejected**.
- Empty playlists mapping is rejected — an empty rules file is almost
  certainly a mistake.
- Playlist keys longer than 100 characters or containing ASCII control
  characters are rejected with a message identifying the offending key.
- An ID referenced in a rule but missing from the library snapshot emits
  a **warning** (`stale_id`). The sync still runs unless you pass
  `--strict`, which turns warnings into errors.
- A playlist whose `final_track_count` would exceed
  YouTube Music's 5000-track cap is rejected before any mutation.

## Hand-editing conventions

- **Group rules by purpose.** Put highly-related includes/excludes next to
  each other and use YAML comments to explain non-obvious decisions.
- **Prefer album rules over track rules** when you have the whole album.
  Track-by-track is more brittle (a remaster releases a new video ID).
- **Use exclude rules surgically** for live versions, covers, demos, and
  region-locked oddities — anything that an artist or album rule would
  otherwise sweep in.

## Examples

- [`examples/rules.minimal.yaml`](https://github.com/scott-mcmullan/ytm-organiser/blob/main/examples/rules.minimal.yaml) — three playlists, ~15 lines.
- [`examples/rules.full.yaml`](https://github.com/scott-mcmullan/ytm-organiser/blob/main/examples/rules.full.yaml) — every feature exercised, heavily commented.
- [`examples/rules.halo.yaml`](https://github.com/scott-mcmullan/ytm-organiser/blob/main/examples/rules.halo.yaml) — the multi-membership case (Halo soundtracks in both `Halo` and `Video Game Music`).
