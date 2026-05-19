# Authenticating with YouTube Music

`ytm-organiser` supports two ways of authenticating. Use **browser
cookies** unless you have a specific reason not to — it's simpler and
works around Google Workspace policies that often block third-party
OAuth.

| Method | Setup time | Longevity | Best for |
| ------ | ---------- | --------- | -------- |
| **Browser cookies** (default) | ~30 seconds | Weeks–months until cookie expires | Most users; Workspace accounts; quick setup |
| **OAuth device flow** (`--oauth`) | ~15 minutes | Indefinite (refresh-capable) | Long-running automation; personal Google accounts that can complete the OAuth dance |

You can switch between them at any time — `auth status` will tell you
which is currently active, and `auth logout` wipes both.

## Browser cookies (default)

### Step-by-step

1. Open <https://music.youtube.com> in a logged-in browser tab.
2. Open DevTools (**F12** or *Right-click → Inspect*) and switch to
   the **Network** tab.
3. Reload the page if the Network tab is empty.
4. Click any request to `music.youtube.com` (a `/youtubei/v1/browse`
   POST is a good pick — it's always authenticated).
5. **Right-click → Copy → Copy as cURL (bash)**. All major browsers
   support this — Chrome, Edge, Firefox, Safari.
6. Run `ytm-organiser auth login` and paste; finish with **Ctrl-D**
   (macOS/Linux) or **Ctrl-Z, Enter** (Windows).

ytm-organiser parses the `curl ... -H ...` command, extracts the
headers and cookies, and writes them to the credential file in the
format ytmusicapi expects.

!!! tip "Big paste hanging your terminal?"
    Skip the interactive prompt by piping or using a file:

    ```bash
    # macOS — clipboard pipe (recommended)
    pbpaste | ytm-organiser auth login --force

    # Linux — clipboard pipe
    xclip -selection clipboard -o | ytm-organiser auth login --force

    # Any OS — save to a file first
    ytm-organiser auth login --force --headers-file /path/to/curl.sh
    ```

!!! warning "Don't use `document.cookie`"
    Pasting the output of `document.cookie` from the Console tab
    *looks* like it should work, but it can't: the cookies that
    actually authenticate you (`HSID`, `SSID`, `__Secure-1PSID`,
    `__Secure-3PSID`) are marked **HttpOnly** by Google, so JavaScript
    can't read them. The browser includes them on real outgoing
    requests automatically — which is why the **Copy as cURL** path
    works — but `document.cookie` will silently omit them, and
    YouTube Music will treat ytm-organiser as a signed-out client
    (`library refresh` reports 0/0/0).

If the parser complains about missing `cookie` or `x-goog-authuser`
headers, the request you copied wasn't an authenticated one. Pick a
different request (e.g. a `/browse` POST) and try again.

### Re-pasting after expiry

YouTube Music cookies typically last weeks to months. When they expire,
API calls start returning 401s. To refresh, just re-run:

```bash
ytm-organiser auth login --force
```

`--force` overwrites the existing file. No other state is touched —
your library cache and `rules.yaml` are unaffected.

### Where the file lives

| OS | Path |
| -- | ---- |
| Linux | `~/.config/ytm-organiser/browser.json` |
| macOS | `~/Library/Application Support/ytm-organiser/browser.json` |
| Windows | `%APPDATA%\ytm-organiser\browser.json` |

The file gets mode `0600` so other users on the machine can't read it.
Treat its contents the same as you would your browser session cookie —
*it is your browser session cookie*.

## OAuth device flow (`--oauth`)

OAuth credentials don't expire, which makes them better for unattended
automation (cron, CI). The cost is setup complexity: you need a Google
Cloud project with an OAuth client and your Google account on a
test-users list. Workspace accounts (e.g. `you@employer.com`) may be
blocked by your org's policies *separately* from the test-users list.

### 1. Create a Google Cloud project

1. Go to <https://console.cloud.google.com/>.
2. Create a new project (any name; you'll only use it for this tool).

### 2. Enable the YouTube Data API

1. **APIs & Services → Library**.
2. Search for **YouTube Data API v3** and enable it.

Skipping this is the most common cause of a `403` later in the flow.

### 3. Configure the Google Auth Platform

!!! note "Renamed in 2026"
    What used to live under *APIs & Services → OAuth consent screen* is
    now its own product called **Google Auth Platform**.

1. Navigate to <https://console.cloud.google.com/auth/overview>.
2. Click **Get started**.
3. **App Information / Branding** —
   - App name: anything, e.g. *ytm-organiser*.
   - User support email: your own.
   - Developer contact email: your own.
   - Skip the logo, app-domain, and authorised-domain fields.
4. **Audience** —
   - User type: **External**.
   - After saving, add the **exact Google account** you'll use under
     **Test users**. This is the same account whose YouTube Music
     library you want to manage.
   - **Google Workspace users**: your work account may be blocked
     from authorising third-party OAuth apps by your org's policies,
     *independently* of the test-users list. If you hit
     `Access blocked: Authorisation Error`, fall back to browser auth
     (above) or use a personal account.
5. **Data Access (scopes)** — leave empty.

### 4. Create an OAuth client

1. **Google Auth Platform → Clients → Create Client**.
2. **Application type:** *TVs and Limited Input devices*.
3. **Name:** *ytm-organiser*.

Copy the resulting **Client ID** and **Client secret**.

### 5. Export the credentials

Add to your shell rc file (`~/.zshrc`, `~/.bashrc`, etc.):

```bash
export YTM_ORGANISER_OAUTH_CLIENT_ID="123-abc.apps.googleusercontent.com"
export YTM_ORGANISER_OAUTH_CLIENT_SECRET="GOCSPX-..."
```

Editing the rc file does not affect your current shell — start a new
terminal or `source` the file:

```bash
source ~/.zshrc   # or ~/.bashrc, etc.
```

Confirm visibility:

```bash
echo "${YTM_ORGANISER_OAUTH_CLIENT_ID:?not set}"
echo "${YTM_ORGANISER_OAUTH_CLIENT_SECRET:?not set}"
```

### 6. Run the device flow

```bash
ytm-organiser auth login --oauth
```

You'll see a panel with a verification URL and short code. Open the
URL on any device, enter the code, sign in with the test-user account,
and approve access. **Wait for Google to confirm**, then return to the
terminal and press Enter. Pressing Enter before confirmation hits
`authorization_pending` — the device code then expires and you'll have
to retry with `--force`.

The token lands in your platform's config directory:
`~/.config/ytm-organiser/oauth.json` (Linux),
`~/Library/Application Support/ytm-organiser/oauth.json` (macOS),
`%APPDATA%\ytm-organiser\oauth.json` (Windows). See
[Install → Where things live](install.md#where-things-live).

## Verify

```bash
ytm-organiser auth status
```

Reports:

- **Method**: `browser` or `oauth`.
- **Path** of the credential file.
- **Issued** (file mtime).
- **Expires** — `n/a (re-paste when API calls start 401-ing)` for
  browser auth; the access-token expiry for OAuth.

If both credential files exist (e.g. you used both methods at
different times), `ytm-organiser` uses whichever is more recently
modified.

## Switching accounts

```bash
ytm-organiser auth logout
ytm-organiser auth login
```

`auth logout` deletes both credential files. The library snapshot
cache invalidates automatically when the authenticated user changes
(we hash a stable secret from the credential to detect it), so the
next `sync --refresh` will scan from scratch.

## Troubleshooting

See [Troubleshooting → Authentication](troubleshooting.md#authentication).
