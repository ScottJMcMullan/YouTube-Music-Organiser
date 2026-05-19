# FAQ

## Is this affiliated with Google or YouTube?

No. `ytm-organiser` is an independent open-source project. It uses the
same web endpoints as the YouTube Music browser client via the
[ytmusicapi](https://github.com/sigma67/ytmusicapi) library.

## Will my account get banned?

Probably not — `ytm-organiser` makes the same kinds of requests the
browser client does, at human speeds. But there's no API contract here:
YouTube Music could change its endpoints or rate limits at any time, and
heavy automated use is more likely to trip protections than light use.
Use with judgement.

## Can I sync from Spotify / Tidal / Apple Music?

No. `ytm-organiser` is YouTube Music only. If you want cross-platform
mirroring, look at [SyncDisBoi](https://github.com/SilentVoid13/SyncDisBoi).

## Can I use it without an LLM?

Yes. The `init` command is optional. You can author `rules.yaml` by hand
using the [schema reference](rules-schema.md) and run `sync` without ever
setting `ANTHROPIC_API_KEY`.

## How does it handle a library I've heavily curated by hand?

If you've already got playlists you like on YouTube Music and don't want
the tool to touch them, **don't reference them in `rules.yaml`**.
`ytm-organiser` only reads or writes playlists declared in the rules
file. Everything else is invisible to it.

## What if I add tracks via the YouTube Music app between syncs?

For *managed* playlists (those declared in `rules.yaml`), the next `sync`
will detect the off-rule tracks and remove them. **`rules.yaml` is the
source of truth.** If you want to keep those tracks, add a matching rule.

For *unmanaged* playlists, the tool ignores them entirely — your manual
additions are safe.

## Why YAML and not TOML / JSON / a database?

YAML is the only format with first-class support for comments and rich
hand-editability. The file is the user-facing surface; readability matters
more than write-side ergonomics. We use [ruamel.yaml](https://yaml.readthedocs.io/)
so round-trips preserve comments and key order.

## What happens if YouTube Music renames an artist or album?

Nothing — matching is on the stable `id` field, not on the display name.
The `name:` field in your rules file is a comment for human readers; it
has no effect on matching.

## Can two people share a `rules.yaml`?

You'd need the same library to get the same outcome. The rules reference
YouTube Music IDs, which are global, but a rule that pulls "every track
by The Hu" only adds tracks you have in your library. Two people with
overlapping but not identical libraries would each get their respective
intersection.

## Where do I report bugs / request features?

GitHub issues:
<https://github.com/scott-mcmullan/ytm-organiser/issues>.

Use the bug template for unexpected behaviour; feature template for new
flags or workflows; schema-question template for rule-modelling questions
that aren't covered by the schema reference.
