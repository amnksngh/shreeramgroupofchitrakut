# Verification — 15 September 2026

## Automated checks

- `python -m pytest -q`: **10 passed** (latest run: 10.45 seconds).
- JavaScript syntax: `node --check app/static/app.js` passed.
- Python syntax: `python -m py_compile app/main.py` passed.
- Two dependency deprecation warnings from Starlette's httpx/AnyIO test integration; no application test failures.
- Tests use isolated temporary databases and cover the permission and financial workflow boundaries described in README.md.

## Browser checks

Verified using the Codex in-app browser against the running FastAPI server:

- Admin demo sign-in loaded all authorized API data.
- Desktop property collection rendered with photography, filters, price cards, status labels, and navigation.
- Phone viewport configured at 390 × 844; browser reported a 375-pixel CSS content viewport. Document width matched viewport width, with no page-level horizontal overflow on the overview screen.
- Mobile property search for “Mandakini” returned one of eight initial listings; clearing filters restored the collection.
- Listing form saved “Demo · Karwi Garden Plot” with a ₹45 lakh asking price, ₹40 lakh minimum, and linked property owner Suresh Mishra. The created listing appeared in the collection and detail view.
- A ₹41 lakh quote for that listing was auto-approved through the mobile quote form. The property quote count and active-quote summary updated.
- Mobile navigation opened the overview, which rendered its metric cards and six-month chart within the screen.
- Admin distribution view exposed contribution evaluation while withholding reserve/finalization controls.
- No browser JavaScript errors observed in the developer log at the end of the mobile form/overview checks.
- Temporary viewport override reset after testing.

Browser-created demonstration records remain in the local demo database, identified by “Demo” in their names. Automated test records are isolated from this database.

## Scope limits

No external deployment, bank/payment integration, SMTP/SMS, real title verification, or production load test was performed. Docker configuration is included but was not built in this environment. Responsive checks are not a substitute for a full iOS Safari / Android Chrome device matrix or a formal accessibility audit.


## Listing details update — 15 September 2026

- **30 Python tests passed** (18.28 seconds), including the original workflows and new owner-title defaults, manual owner names, coordinate ranges/pairs/zero, eight image formats, metadata removal, authenticated photo access, invalid/oversized upload rejection without partial records, and upgrading an existing database without losing listings.
- **6 JavaScript tests passed** for GPS success, permission denial, unavailable position, timeout, unsupported/insecure browsers, and invalid device coordinates. GPS was simulated in unit tests; the user's actual location was not requested during verification.
- Python and frontend JavaScript syntax checks passed. The two existing test-runtime deprecation warnings remain.
- Browser verification: question-mark help expanded beside Asking price; the selected owner populated the owner-name field while the title remained blank; coordinates were entered manually; a generated demo image previewed and uploaded successfully.
- The saved property title was **Suresh Mishra**. Its detail showed **25.200123, 80.900456** and loaded the authenticated uploaded JPEG from `/api/properties/10/image`.
- Phone check at 390×844: the browser reported a 375-pixel layout viewport, a 341-pixel dialog, and no page-level horizontal overflow.
- The fictional listing uses “Demo listing verification, Karwi” as its address and is explicitly described as a test in its description. Existing listings were preserved.
- HEIC/HEIF, AVIF, and the other supported formats were tested on the server; an actual PNG file-selection/upload flow was exercised in the browser. Native GPS behavior still depends on the user's device and browser permission.

## Cloudflare deployment preparation — 15 September 2026

- Public nameservers resolved to indie.ns.cloudflare.com and malcolm.ns.cloudflare.com. No apex A answer was returned; the initially considered sandbox subdomain was NXDOMAIN. The user's chosen hostname is the apex for both sequential stages.
- 35 Python tests passed (20.53 seconds). After tightening user creation to reject the shared demo password in public environments, the 5 deployment-specific tests passed again (1.97 seconds).
- Deployment tests cover secure HTTPS-session behavior, sandbox configuration/no-index headers, refusing local demo databases on public startup, private exclusive credential files, and SQLite backups including blobs.
- Frontend JavaScript syntax check passed.
- Cloudflare Compose YAML parsed successfully; the exact requested origin, no exposed host web port, secure cookies, and disabled demo mode were checked. This is not a Docker build or deployment test.
- Deployment archive is generated from an explicit source-file allowlist, excluding live/demo databases, virtual environments, and private environment files. A SHA-256 file accompanies it.
- Docker is not installed on this editing host. No server has been provisioned, no Cloudflare account connection is available, and no tunnel, DNS mutation, public certificate, or public deployment has been completed.

## Temporary host deployment — 15 September 2026

- Cloudflare DNS and named tunnel connected to this machine on loopback port 8010.
- Both systemd user services active.
- Public HTTPS `/health`, `/api/config`, `/`, master login, authenticated properties and logout: 200.
- Public browser sign-in page shows sandbox badge; demo mode disabled. Secure/HttpOnly session verified.
- Targeted deployment suite: 6 passed. Plain HTTP public probe timed out; application redirect covered by deployment test.
- Connection helper handles Cloudflare's null response when no tunnels exist.

## Owner draft workflow and network investigation — 15 September 2026

- Full backend suite: 38 passed before the final publish-contact constraint; targeted draft tests rerun afterward.
- Browser on isolated local test database: owner submitted draft, admin reviewed and published, resulting Available listing showed quote/visit actions and chosen minimum.
- Sandbox database backed up before migration; owner_phone column added without changing existing rows. Service restarted with new workflow.
- Frontend validates minimum before uploading, optimizes supported large photos, bounds network waits, preserves failed forms, and distinguishes saved-but-refresh-failed from failed saves.
- Public write probe stopped at TLS verification (no credentials sent): local DNS returned 20.193.173.92 and :: while Google DNS reported Cloudflare addresses 104.21.6.47 and 172.67.154.235. The returned server certificate did not match the domain. This is unresolved; successful public listing cannot yet be claimed. Temporary DNS resolver experiment produced the same answer; original router DNS settings restored.

## DNS recovery verified — 15 September 2026

- Persisted authenticated DNS-over-TLS in the active NetworkManager Wi-Fi profile; resolver now returns Cloudflare proxy addresses.
- Normal public HTTPS requests (no DNS overrides and full certificate verification): health, config, HTML 200.
- Public master sign-in succeeded; photo property creation returned 201 and image retrieval 200. Only the generated verification record was removed afterward.
- In-app browser opened the authenticated owner workspace successfully.
- Other devices on the same Wi-Fi were not configured or verified.

## Property maintenance — 4 October 2026

- Existing backend suite: 38 passed; new property maintenance suite: 5 passed. Six GPS JavaScript tests and frontend syntax check passed.
- New tests cover edit permissions and validation, preservation of quote decisions, sold/draft locks, gallery visibility, atomic invalid-batch rejection, replacement failure preservation, 10-photo cap, cross-property photo IDs, cover promotion, and idempotent migration of legacy photo bytes.
- Browser check on an isolated test database: edit a published listing, upload two photos, display gallery, replace a photo, remove the cover, and inspect mobile detail at 390×844. No browser JavaScript errors. Test harness initially waited for a closed dialog to become visible; corrected to wait for its attached/closed state, then the workflow passed.
- Sandbox database backed up with integrity verification before service restart. After migration, compared existing property, quote, visit, sale, contribution, allocation rows and photo bytes against the backup: unchanged. SQLite integrity check passed.
- Public health, home page, and updated JavaScript returned HTTPS 200 after the tunnel reconnected following the restart.

## Account recovery and role maintenance — 18 October 2026

- Full backend suite passed (50 tests), followed by all 10 account/role tests after adding three additional checks: 53 backend tests covered in total. Six GPS tests and frontend syntax validation passed. Existing two test-dependency deprecation warnings remain.
- Recovery checks: password change/session revocation, token hashing/expiry/single use, disabled-account invalidation, administrator authority and reauthentication, generic known/unknown email responses, rate limits, and SMTP failure cleanup.
- MFA checks: enrollment confirmation/expiry, rejection of replayed authenticator codes, single-use recovery codes, password recovery retaining MFA, and authenticated disable with session revocation.
- Role checks: custom-role rename and permissions, session revocation, protected built-in roles, blocked self-role edits, blocked higher-privilege member edits, and assigned-role deletion protection.
- SMTP transport tested with a stub: TLS starts before authentication and sending. Invitations tested with a stub mailer: activation and failed-send rollback. No external emails were sent; Gmail credentials remain unconfigured.
- Browser on isolated database: custom-role create/edit/delete, administrator-generated recovery link, reset and sign-in, MFA enrollment, and mobile recovery-code display. Fixed same-page fragment navigation so recovery links work when the application is already open. No page JavaScript errors in the successful run.
- Live database backed up before migration; verified pre-existing users/password hashes, roles, property/photo data, and business records are unchanged; SQLite integrity check passed.
- Restarted the sandbox. Local health and authenticated existing-master sign-in, security status, role metadata, and logout passed. Gmail is not configured yet. Public HTTPS probes timed out during TLS from this network despite registered Cloudflare tunnel connections; external reachability was not confirmed for this update.
