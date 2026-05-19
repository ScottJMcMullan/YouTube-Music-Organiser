# Troubleshooting

Common errors and how to fix them. Exit codes are listed in
[Commands → Exit codes](commands.md#exit-codes).

## Authentication

### `AuthError: $YTM_ORGANISER_OAUTH_CLIENT_ID not set`

You haven't exported the OAuth credentials. See [Auth setup](auth.md).

### `AuthError: no OAuth token found at ~/.config/ytm-organiser/oauth.json`

You haven't run `ytm-organiser auth login` yet, or the token file was
deleted. Re-run `auth login`.

### `AuthError: refusing to overwrite existing token`

You ran `auth login` while a token already existed. Pass `--force` to
re-run the device flow and overwrite it.

### `AuthError: failed to start OAuth device flow`

Network problem talking to Google. Check your internet connection and
that the YouTube Data API v3 is enabled on your Google Cloud project.

### `library refresh` reports 0/0/0 right after `auth login`

YouTube Music is silently treating ytm-organiser as a signed-out
client. Almost always: you pasted something other than a *Copy as
cURL* command (`document.cookie`, just the Cookie header, etc.) and
it's missing the **HttpOnly** auth cookies (`HSID`, `SSID`,
`__Secure-1PSID`, `__Secure-3PSID`) that JavaScript can't read.

Fix: re-run with the Copy-as-cURL path.

```bash
# 1. In Chrome: Network tab → right-click a request to music.youtube.com →
#    Copy → Copy as cURL (bash)
# 2. Then either:
pbpaste | ytm-organiser auth login --force         # macOS
# or paste interactively:
ytm-organiser auth login --force
```

The browser includes HttpOnly cookies on real outgoing requests, so
the cURL command captures them.

You can confirm the previous credential was insufficient by reading
the response YouTube Music sent — if it mentions
"Sign in to listen to your liked tracks" or
"Looking for what you've liked?", the request was unauthenticated.

### Browser auth: "The following entries are missing in your headers: cookie, x-goog-authuser"

The request you copied wasn't an authenticated one. Common causes:

- You weren't signed in to YouTube Music when you reloaded the Network tab.
- You clicked a static resource (image, font) rather than an API call.
- The request you picked was unauthenticated (preflight `OPTIONS`,
  a static asset, etc.) — pick one that goes to
  `music.youtube.com/youtubei/v1/browse` or similar.

Reload <https://music.youtube.com>, pick a `/youtubei/v1/...` request,
**Copy as cURL (bash)**, and re-paste.

### Browser auth: API calls 401 mid-sync

The cookie has expired. Re-run:

```bash
ytm-organiser auth login --force
```

and paste fresh headers. Your library cache and `rules.yaml` are
unaffected; only the credential file gets rewritten.

### Google's browser page shows `Error 403: access_denied` / "developer-approved testers"

Your Google account isn't on the OAuth app's test-users list. Open
<https://console.cloud.google.com/auth/audience>, add the email you're
signing in with under **Test users**, wait ~30 seconds, delete the
stale token file, then re-run `auth login`:

```bash
rm "$HOME/Library/Application Support/ytm-organiser/oauth.json"   # macOS
# rm ~/.config/ytm-organiser/oauth.json                            # Linux
ytm-organiser auth login
```

If your work uses Google Workspace and you tried to sign in with a
work email, Workspace policies may block third-party OAuth even when
the email is on the test-users list. Use a personal Google account
instead.

## Networking and TLS

### `SSLError: certificate verify failed: unable to get local issuer certificate`

You're behind a corporate VPN (Zscaler, Netskope, GlobalProtect, etc.)
that performs TLS inspection: it re-signs every HTTPS connection with the
employer's own CA. Browsers accept that because the CA is in the OS trust
store; Python's standard tooling does not, by default, look at the OS
trust store.

`ytm-organiser` injects [`truststore`](https://pypi.org/project/truststore/)
at startup so that Python's `ssl` module uses the OS trust store
(Keychain on macOS, the Windows store on Windows). If you're still
hitting this error:

1. **Confirm `truststore` is installed.** It's a hard dependency from
   v0.1.0 onwards. `uv tool list ytm-organiser` should show
   `truststore` among the installed packages. Reinstall if not:
   `uv tool install --force .` from the project directory.
2. **Confirm the corporate CA is in the OS trust store.** On macOS,
   open Keychain Access → System Roots and look for an entry like
   "&lt;Corp&gt; Root CA". If it's missing, contact your IT team — your
   browser only trusts it because of a different mechanism (MDM-pushed
   profile, browser-specific store).
3. **Last resort**: bypass the injection by exporting the trust store
   manually:

   ```bash
   security find-certificate -a -p /Library/Keychains/System.keychain > ~/.system-certs.pem
   security find-certificate -a -p /System/Library/Keychains/SystemRootCertificates.keychain >> ~/.system-certs.pem
   export REQUESTS_CA_BUNDLE=~/.system-certs.pem
   export SSL_CERT_FILE=~/.system-certs.pem
   ```

   Add the exports to your shell rc file so they persist.

### `ConnectionError` / `Timeout` reaching `youtube.com` or `accounts.google.com`

Connectivity, not certificates. Check your VPN is online, then re-run.
Persistent connectivity failures from one specific endpoint usually mean
the VPN's content filter is blocking it — try off-VPN to confirm.

## Cache

### `CacheLockTimeoutError: another ytm-organiser process is holding the cache lock`

Another instance is running. If you're sure nothing else is active (e.g.
a previous run crashed without cleanup), delete the lock file:

```bash
rm ~/.cache/ytm-organiser/.lock
```

### `No library snapshot is cached`

You haven't run `library refresh` (or your last one failed). Run:

```bash
ytm-organiser library refresh
```

## Planner

### Warning: `stale_id`

A rule references an ID that's not in the current library snapshot. Two
common causes:

1. **You removed the artist/album/track from your library** — remove or
   update the rule entry.
2. **Your snapshot is out of date** — run `ytm-organiser sync --refresh`
   (or `library refresh`).

With `--strict`, this becomes a `PlanError` and exits non-zero.

### Warning: `empty_match`

A playlist has include rules but no library tracks matched any of them.
Usually a stale ID problem — refresh the cache or remove the rule.

### `PlanError: playlist 'X' would contain N tracks, exceeding the 5000-track cap`

YouTube Music caps playlists at 5000 tracks. Split the playlist by adding
filters (e.g. by era, by sub-genre) or by creating a second playlist with
a complementary rule set.

### `PlanError: --playlist references unknown playlist key(s)`

A `--playlist KEY` argument didn't match any key in `rules.yaml`. Check
the spelling.

## YAML / rules

### `ConfigError: rules file not found: ./rules.yaml`

You haven't authored a rules file yet. Run `ytm-organiser init` to draft
one, or create one by hand using the [schema reference](rules-schema.md).

### `ConfigError: YAML syntax error at rules.yaml:N:M`

Open the file and look at the line/column shown. Common causes:

- Missing colon after a key.
- Inconsistent indentation (spaces vs tabs, or wrong number of spaces).
- Unbalanced quotes.

### `ConfigError: rules file failed validation`

The message lists each issue with its location (`playlists.<key>.include[N]`).
Common causes:

- Spelling mistake in a field name (`titel` for `title`) — the validator
  rejects unknown keys.
- A rule entry with two of `artist`, `album`, `track` set — exactly one
  is allowed.
- A playlist key with uppercase letters or spaces — keys must be lower-case
  kebab/snake.

## Executor

### Some additions / removals failed

YouTube Music occasionally rejects individual track operations (region
locks, deleted videos, mid-flight rate limits). The summary shows which
failed and why. Re-running `sync --apply` will retry just the failed
items thanks to the checkpoint.

### Sync crashed mid-run

A checkpoint file was written before the crash. Re-run `sync --apply`
with the same arguments; the executor will detect the matching plan and
skip already-applied actions.

### Removing the checkpoint manually

If you want to abandon a partially-applied run (e.g. the plan was wrong),
delete the checkpoint:

```bash
rm ~/.cache/ytm-organiser/inflight/*.json
```

## LLM bootstrap

### `BootstrapError: $ANTHROPIC_API_KEY is not set`

Export your Anthropic API key — see [Bootstrap → Setup](bootstrap.md#setup).

### `BootstrapError: Claude's response did not contain a fenced YAML block`

Rare — usually means the model output was truncated or off-spec. Re-run.
If it keeps happening, file a bug; the system prompt may need updating.

### `BootstrapError: Claude's response failed schema validation after 3 attempts`

The retry budget is exhausted. The original validation error is included
in the message. Fix the YAML by hand using the [schema reference](rules-schema.md)
or refine with a more constraining prompt.

## Performance

### `library refresh` is slow

Scanning a large library can take 30s–2min. The progress is bounded by
the YouTube Music API — there's no faster path. Once cached, dry-runs
take well under a second.

### `sync --refresh` takes longer than I expected

It runs a full library scan first. If you only want to test rule changes
against the cached library, omit `--refresh`.
