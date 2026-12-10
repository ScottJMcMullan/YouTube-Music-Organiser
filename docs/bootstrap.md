# Bootstrap (LLM-driven setup)

`ytm-organiser init` hands a JSON-serialised scan of your library to Claude
and asks it to draft a starter `rules.yaml`. The output is a proposal
written to `~/.cache/ytm-organiser/proposals/<timestamp>.yaml`; nothing
becomes "real" until you run `init --accept <timestamp>`.

## Flow at a glance

```mermaid
sequenceDiagram
    autonumber
    actor U as You
    participant CLI as ytm-organiser
    participant Cache as Library cache
    participant Claude as Claude (Anthropic)
    participant Disk as Proposals dir

    U->>CLI: init
    CLI->>Cache: load latest snapshot
    CLI->>Claude: system prompt + library JSON + instruction
    Note right of Claude: System prompt and<br/>library JSON are<br/>cached for refines
    Claude-->>CLI: fenced YAML + prose
    CLI->>CLI: validate YAML against schema

    alt validation fails
        CLI->>Claude: follow-up: error + ask for correction
        Claude-->>CLI: corrected YAML
    end

    CLI->>Disk: write &lt;timestamp&gt;.yaml
    CLI-->>U: proposal path, review/accept hints

    U->>CLI: init --refine "..."
    CLI->>Claude: cached prompt + previous YAML + refinement
    Claude-->>CLI: updated YAML
    CLI->>Disk: write new &lt;timestamp&gt;.yaml

    U->>CLI: init --accept &lt;timestamp&gt;
    CLI->>Disk: copy proposal to ./rules.yaml
```

## Why an LLM step at all?

For a library of a few thousand tracks, manually authoring a thoughtful
`rules.yaml` is the long pole of getting set up. Claude is good at
spotting cohesion (eight folk metal artists, a coherent video-game
soundtrack subset, a cluster of jazz albums) and proposing playlists you
can then refine to taste. After the first iteration, you'll usually edit
the YAML directly rather than re-bootstrap.

## Setup

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

Get a key from <https://console.anthropic.com/>. The bootstrap step uses
prompt caching, so iterating with `--refine` is cheap.

!!! tip "No personal API key? Use `library export`."
    If your Claude access is managed by an employer and you don't have a
    personal API key, see [Bring your own LLM](#bring-your-own-llm) below.
    You can pipe the same prompt into Claude.ai, Claude Code, or any chat
    interface and save the YAML by hand.

## First-time use

```bash
ytm-organiser library refresh
ytm-organiser init
```

You'll see the approximate token count and a confirmation prompt before
anything is sent. Skip the prompt with `--yes`. The proposal is written to
`~/.cache/ytm-organiser/proposals/<timestamp>.yaml` and a summary is
printed.

Review the proposal in your editor:

```bash
$EDITOR ~/.cache/ytm-organiser/proposals/20260514T193400Z.yaml
```

Adopt it:

```bash
ytm-organiser init --accept 20260514T193400Z
```

## Iterating with `--refine`

`--refine` continues the conversation. The library JSON and previous
proposal are sent again (cached); only your new instruction is novel.

```bash
ytm-organiser init --refine "split Folk Metal into traditional and modern"
ytm-organiser init --refine "drop any playlist with fewer than 10 tracks"
ytm-organiser init --refine "add a 'workout' playlist with the high-tempo stuff"
```

Each refinement writes a new proposal file. Browse them with:

```bash
ytm-organiser init list
```

## What gets sent to Claude

The library JSON contains:

- Artist browse IDs and display names, plus:
  - `track_count` — how many library tracks the artist has.
  - `same_name_as: [...]` when two browse IDs share a display name
    (YouTube Music's "one act, multiple channel IDs" case). The LLM
    is instructed to put all sibling IDs in any rule that targets
    the artist.
  - `possible_variant_of: [parent_id, ...]` on collaboration
    entries — names like `Clutch, Jean-Paul Gaster, Tim Sult, ...`
    are flagged with the parent artist IDs they're likely a variant
    of. The LLM is told to either reuse the parent's rule or
    prefer an album rule that covers them.
- Album browse IDs, display names, primary artist, and `track_count`.
- Track video IDs, titles, primary artists, and album associations.

It does **not** contain your auth token, your email, or anything outside
the library scan. The system prompt is static and reviewable in
[`ytm_organiser/bootstrap/prompt.py`](https://github.com/scott-mcmullan/ytm-organiser/blob/main/ytm_organiser/bootstrap/prompt.py).

If you'd rather not send your library to an LLM:

- Don't run `init`. Author `rules.yaml` by hand using the
  [schema reference](rules-schema.md).
- Or run it once and never again — the LLM step is opt-in.

## Validation retry

When Claude returns YAML that fails schema validation, the runner feeds
the error back as a follow-up turn and asks for a corrected version.
The retry budget is **2 attempts** (3 total) — if Claude can't produce
valid YAML in that many tries, the runner gives up with the original
validation error so you can fix it manually.

## Model and token controls

| Variable | Default | Purpose |
| -------- | ------- | ------- |
| `ANTHROPIC_API_KEY` | — | Required. |
| `YTM_ORGANISER_BOOTSTRAP_MODEL` | `claude-opus-5-5` | Override the Claude model ID. The model must accept `output_config.effort` and server-side refusal fallbacks. |

The request runs at effort `medium` with up to 64,000 output tokens,
and thinking counts toward that limit. If Claude declines the request,
the API retries it on the fallback model Anthropic recommends.

## Bring your own LLM

If you can't (or don't want to) set `$ANTHROPIC_API_KEY` — for example,
because your organisation manages Claude access without exposing the API
key — you can drive the same workflow by hand. `ytm-organiser library
export` prints a Claude-ready prompt to stdout:

```bash
ytm-organiser library refresh                       # scan the library first
ytm-organiser library export > bootstrap-prompt.txt # full prompt
ytm-organiser library export --json                 # just the library JSON
```

The non-`--json` output contains three sections, ready to paste into a
chat: the system prompt, the library data, and a placeholder for your
instruction. **The system prompt instructs the LLM to write
`./rules.yaml` directly if it has file-write tools** — so in Claude
Code or any agent with a Write tool, the file appears in your project
directory with no copy-paste step. In a chat-only interface (Claude.ai
without tool access, ChatGPT without Code Interpreter), the LLM falls
back to printing a fenced YAML block that you save by hand.

Where to paste:

- **Claude Code** (recommended for this workflow): open a conversation
  from your project directory and paste the export. Claude Code's
  Write tool will save `./rules.yaml` for you. The fenced-block path
  is not taken because the prompt prefers tools when available.
- **Claude.ai** (web): start a new chat, paste the whole export. You
  may need to enable the file/Artifacts feature for direct save; if
  it's a plain chat, Claude returns the YAML in a fenced block and
  you save it yourself.
- **Any other LLM** (ChatGPT, local model, etc.): same flow — paste,
  save the YAML response (file directly if the LLM has tools, or by
  hand if not).

Validation runs the same way regardless: `ytm-organiser sync` (dry-run
by default) fails loudly if the LLM produced a `rules.yaml` that
doesn't match the schema.

## What you can expect

- **Good**: clear genre groupings, surfaced commonalities (same composer
  across multiple soundtracks), reasonable playlist names, **100%
  library coverage** (every track ends up in at least one playlist —
  outliers land in a catch-all like `Liked Singles`).
- **Mediocre**: borderline classifications surfaced for your review.
  The prompt requires Claude to declare uncertainty in an
  **"Items needing your input"** section after the YAML — each item
  comes with a suggested `ytm-organiser init --refine "..."` command
  to override it.
- **Bad**: invented IDs (rare; the validator catches them).

The proposal is a starting point, not a verdict. Read the YAML and
the "Items needing your input" section, edit anything you disagree
with (either by hand or by running the suggested `--refine`), then
`sync` to commit.
