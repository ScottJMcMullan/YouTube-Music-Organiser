# Security Policy

## Reporting a vulnerability

If you've found a security issue in `ytm-organiser`, please **do not**
open a public GitHub issue. Email the maintainer privately or use
[GitHub's private vulnerability reporting](https://docs.github.com/code-security/security-advisories/guidance-on-reporting-and-writing/privately-reporting-a-security-vulnerability):

> <https://github.com/scott-mcmullan/ytm-organiser/security/advisories/new>

Please include:

- A description of the vulnerability and its impact.
- Steps to reproduce.
- Any proof-of-concept code.
- Whether you've disclosed it elsewhere.

We aim to acknowledge reports within 72 hours and to publish a fix or
mitigation within 14 days for high-severity issues.

## Scope

In-scope:

- The published `ytm-organiser` package on PyPI.
- The source code in this repository.
- The documentation site at `scott-mcmullan.github.io/ytm-organiser/`.

Out-of-scope:

- Vulnerabilities in `ytmusicapi` itself — report those upstream at
  <https://github.com/sigma67/ytmusicapi>.
- Vulnerabilities in YouTube Music — report those to Google via their
  Vulnerability Reward Program.
- Misconfiguration of a user's own Google Cloud project (e.g. leaking
  their OAuth client secret on GitHub).

## Sensitive material

`ytm-organiser` handles two pieces of sensitive material:

1. **OAuth client ID and secret**, supplied by the user via environment
   variables (`YTM_ORGANISER_OAUTH_CLIENT_ID`, `YTM_ORGANISER_OAUTH_CLIENT_SECRET`).
   These are never logged, written to the token file, or sent over the
   network except to Google's OAuth endpoint.
2. **The OAuth token**, stored at `~/.config/ytm-organiser/oauth.json`
   with mode `0600`. The token grants full access to the authenticated
   YouTube Music account.

If you find a code path that exposes either to logs, error messages, the
filesystem with broader permissions, or any network destination other than
Google's OAuth endpoint, please report it.

## Disclaimer

`ytm-organiser` is unofficial and unaffiliated with Google or YouTube. It
uses the same web endpoints as the YouTube Music browser client via the
[ytmusicapi](https://github.com/sigma67/ytmusicapi) library and is
subject to the same caveats. The maintainer makes no guarantees about
continued compatibility or about your account remaining in good standing.
