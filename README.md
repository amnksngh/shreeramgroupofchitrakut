# Bhoomi — property sales operations

A working mobile-first sales application for a real-estate team in Chitrakoot, Uttar Pradesh. FastAPI serves a lightweight HTML/CSS/JavaScript frontend and a REST API, with persistent SQLite storage. No frontend build step or external JavaScript CDN is required.

## Run locally

Requires Python 3.12+.

```bash
cd /home/amnksngh/Projects/bhoomi
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
DEMO_MODE=true .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000. Interactive API documentation is at `/docs` and health status at `/health`.

The sign-in screen includes **Admin demo** and **Sales demo** buttons, visible only when `DEMO_MODE=true`. Demo data is seeded only into an empty database. All names, buyer phone numbers, listings, quotes, and sales are fictional samples. Seeded property images are illustrative Unsplash images. User-uploaded listing photos replace these illustrations on cards and detail views.

### Demo accounts

All demo accounts use `BhoomiDemo2026!`.

| Email | Role |
| --- | --- |
| `admin@bhoomi.demo` | Admin |
| `master@bhoomi.demo` | Master; sign in manually |
| `priya@bhoomi.demo` | Sales person |
| `rahul@bhoomi.demo` | Sales person |
| `accounts@bhoomi.demo` | Accounts manager |
| `owner@bhoomi.demo` | Property owner |

Only the master can set reserves and finalize allocations. There is no visible master shortcut in other accounts. The demo property owner owns the sample listings.

## Implemented workflows

### Identity and access

- Multiple roles per account; effective permissions are the union of the roles.
- Seeded roles: master, admin, general manager, sales manager, accounts manager, blogger, human resource manager, receptionist, sales person, property owner.
- Create custom roles from a permission checklist; create users; change roles; deactivate users.
- Server-side authorization on every business endpoint, independent of frontend navigation.
- Master accounts/role omitted from other users' account/role listings; direct modification requests return not found. Master activity is omitted from shared activity feeds.
- Administrators cannot grant permissions outside their own effective permissions, modify more-privileged accounts, or create another role with reserve/release powers. Those powers also require the actual master role.
- Last active master protected from removal; users cannot change their own roles or active state.
- Property owners see only properties linked to their account, without buyer/contact data or listing minimums.
- Sales people see their own buyer quotes and visits; managers see team-wide activity as permitted.
- Scrypt password hashes with random salts; random server-side sessions with hashed token storage, HttpOnly/SameSite cookies, 12-hour expiry, explicit logout, session revocation on access changes, and login throttling.

HR has user-management access but cannot assign permissions it does not hold. A master can combine roles or create an appropriate delegated role if HR should provision broader access. This conservative grant rule should be agreed with the client.

### Listings and buyer quotes

- Search by title/address/area, filter by area/type/status, sort by price or newest, grid/list layouts, filtered CSV export.
- Create listings with dimensions, prices, descriptions, and an optional linked property owner.
- Circled question-mark buttons beside listing field labels expand plain-language explanations, with keyboard and screen-reader support.
- Property name is optional: a blank/whitespace name defaults to the selected owner's name. For an owner without an account, enter their current name directly. A custom property name takes precedence. If all three are absent, saving requests an owner or property name.
- Optional latitude/longitude in decimal degrees, validated as a pair (latitude −90…90, longitude −180…180). Zero coordinates are valid. Saved details include a link to maps.
- **Current location** requests the browser/device position only after the button is pressed; it fills both coordinates and displays approximate accuracy. Manual entry remains available for denied permission, timeout, unsupported browsers, or inaccurate device location. Coordinates are saved only when the listing is submitted. GPS requires HTTPS (or localhost for development) and the browser's location permission.
- Up to 10 optional photos for every property type: JPEG, PNG, WebP, GIF, BMP, TIFF, HEIC/HEIF, or AVIF, up to 10 MB and 40 megapixels. A local preview and remove control are available. Some formats, particularly HEIC, may not preview in every browser but are converted on the server.
- Uploaded photos are decoded, oriented, resized to at most 2400×2400, stripped of metadata, and stored as JPEGs. Animated inputs use the first frame. Invalid files are rejected before creating a listing. Image and property data are saved in the same database transaction; photo retrieval enforces the listing's access permissions.
- The existing JSON create endpoint remains compatible; photo-bearing forms use `POST /api/properties/with-image` with a JSON `payload` form field and an `image` file. Images are served through authenticated `GET /api/properties/{id}/image`.
- The original lister or a property manager may update the approval minimum while a property is available.
- A buyer quote **strictly greater than** the current minimum is auto-approved. Equal/below-minimum quotes need explicit approval or rejection.
- Multiple offers can be approved at the same time. Changing the minimum does not retroactively change existing quote decisions.
- Highest approved offer appears in the property detail. Settlement warns if a higher approved quote exists; a higher quote is not automatically a verified or settled buyer.

### Visits and settlement

- Schedule a future visit in IST with buyer contact and meeting notes.
- Prevent an agent from scheduling visits less than one hour apart.
- Complete past visits or cancel scheduled visits; future visits cannot be marked completed.
- An accounts-authorized user records settlement against one approved quote with a payment/document reference.
- Settlement atomically marks the property sold, closes other quotes, and cancels outstanding visits. Duplicate settlement is rejected.
- This is an internal settlement record, not verification of payment, legal transfer, registration, or a banking integration.

### Contributions and allocations

1. Settlement creates an allocation record awaiting reserve.
2. Evaluators assign positive points and reasons to contributors. Saving the same contributor updates their evaluation.
3. The master sets a retained reserve from zero to the settled amount.
4. Available pool = settled amount − retained reserve.
5. Each share = contributor points ÷ total points.
6. Master finalization uses largest-remainder rounding to conserve **every whole rupee**, with a stable tie-break by contributor ID.
7. Reserve, points, and recorded allocations become immutable after finalization. Repeated release is rejected.

**No bank transfer is made.** Final allocations are an internal ledger. Actual payment execution and reconciliation belong in an accounting integration or a subsequent payment module.

**Business decision required before real use:** Does “settled amount” mean gross property sale value, agency commission, or net margin? The current implementation uses gross sale value, so the master reserve must include owner proceeds, taxes, costs, and retained margin before a contributor allocation is finalized. Contribution points are manually evaluated; the application does not invent a compensation policy.

### Admin analytics

- Settled sales value, available portfolio at asking price, listing conversion, pending quotes.
- Six-month settled value chart, area demand/conversion, sales-person quotes/wins/value/contribution points.
- Listings available for 30+ days, high-performing areas, and audited workspace activity.
- Metrics are derived from the database; no fictional growth percentages or performance deltas are shown.
- “Sales value” means gross settled value, **not company revenue or profit**. “Conversion” means sold listings divided by all listings, not buyer conversion.

## Verification

```bash
.venv/bin/python -m pytest -q
node --test tests/location.test.cjs
```

Tests cover authentication/logout/CSRF, master hiding, escalation attempts, role union, account deactivation/session revocation, quote thresholds and visibility, property-owner scope, lister minimum permissions, visit validation/conflicts/ownership, settlement locks, exact allocation totals and immutability, listing creation, custom roles, analytics, and login throttling.

## Clean non-demo setup

Use a **new database path**. Disabling demo mode does not remove demo accounts from an existing database.

```bash
export DATABASE_PATH=/absolute/private/path/bhoomi-production.db
export BOOTSTRAP_EMAIL=owner@example.com
read -s BOOTSTRAP_PASSWORD
export BOOTSTRAP_PASSWORD
export DEMO_MODE=false
export COOKIE_SECURE=true
export APP_ORIGIN=https://sales.example.com
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Bootstrap password must be at least 12 characters. The first startup creates one master account; subsequent startups keep existing data. Supply secrets through your deployment environment, not committed files. `COOKIE_SECURE=true` requires HTTPS, so leave it false only for local HTTP development.

The frontend uses same-origin requests; there is no permissive CORS configuration. Cookie handling follows the [FastAPI response-cookie documentation](https://fastapi.tiangolo.com/advanced/response-cookies/).

## Repository

```text
app/main.py                 API, permissions, transactional workflows, schema, demo seed
app/images.py               Photo decoding, normalization, and size limits
app/static/location.js      GPS requests and manual-entry fallback messages
app/static/index.html       Application shell
app/static/styles.css       Responsive UI (desktop, tablet, phone)
app/static/app.js           Screen rendering and API-backed interactions
app/static/mark.svg          Brand asset
requirements.txt            Runtime dependency ranges
requirements-dev.txt        Test dependencies
requirements.lock.txt       Exact versions used for verification
scripts/run-demo.sh          Local demonstration launcher
Dockerfile                  Single-service container
compose.yaml                Persistent-volume production configuration
.env.example                Configuration template
```

## Deployment scope and remaining work

This is a functional local MVP, not a completed production rollout. Before client deployment:

- Confirm reserve/commission rules, who can settle sales, and whether equal-to-minimum offers should auto-approve.
- Use the listing photo uploader to replace illustrative photography. Add document verification and legal/title workflows if needed. Photos currently share the SQLite backup lifecycle; move to private object storage when volume warrants it.
- Configure HTTPS, backups with restore testing, monitored hosting, and a private data volume.
- Configure Gmail SMTP for email recovery/invitations; password changes, expiring reset links, admin-issued recovery links, and authenticator MFA with recovery codes are implemented. SMS delivery and managed identity remain optional future integrations.
- Add actual payout tracking/reconciliation, tax/commission rules, and reversal workflows before treating the ledger as an accounting system.
- SQLite is suitable for a small single-service pilot. Plan PostgreSQL and versioned database migrations before multiple application replicas or substantial concurrent usage. Startup includes an idempotent additive upgrade for coordinates, owner names, and the image table, preserving old listings. This is not a general migration framework.
- The UI is responsive and supports mobile browsers; offline sync, push notifications, a native app, Hindi localization, and full CRM lead history are not included.
- Blogger/HR roles establish access boundaries; separate CMS, payroll, and employee lifecycle modules are not included in this sales scope.
- Custom roles can be created, assigned, renamed, edited, and deleted when unassigned; built-in roles are protected. Visit reassignment/rescheduling remains follow-on work. Visits can be cancelled and recreated.
- List APIs currently return the full accessible dataset. Add pagination and query-level filtering for a large inventory.

Browser and API testing are recorded in `VERIFICATION.md`.

### Implementation references for listing details

- [FastAPI form and file uploads](https://fastapi.tiangolo.com/tutorial/request-forms-and-files/)
- [Browser geolocation and permissions](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation/getCurrentPosition)
- [Pillow image orientation](https://pillow.readthedocs.io/en/stable/reference/ImageOps.html#PIL.ImageOps.exif_transpose)

## Cloudflare deployment

See [the deployment guide](deploy/CLOUDFLARE.md) for publishing **shreeramgroupofchitrakut.com**, first as an isolated sandbox and later as production at the same address. The live deployment Compose file is `deploy/compose.cloudflare.yaml`; it uses Cloudflare Tunnel and persistent, separate environment volumes. A hosting server and Cloudflare account setup are still required.

## Owner submissions

Property owners can use **Submit my property** to submit a draft with a contact phone number. Ownership is tied to the signed-in account. Users with `properties.create` can filter by Draft, open a property, select **Review & publish**, correct its details, set the approval minimum, and confirm they contacted the owner. Drafts are excluded from sales metrics and cannot receive quotes or visits. Users with read-only sales access cannot see drafts; users with listing access can review them.

## Property maintenance — 4 October 2026

Available published listings have **Edit property** and **Manage photos** controls in their detail view. The original lister (with listing-creation permission) or a property manager can edit the title, type, address, area, size, asking price, approval minimum, owner/contact, description, and coordinates. Existing quotes and their approval decisions are preserved. Sold listings remain locked; owner drafts continue through Review & publish.

New listings and owner submissions accept multiple photos. Published listings support adding, replacing, and removing photos, up to 10 per listing and 10 MB per input photo. The first photo is the cover; replacement retains its position, and deleting it promotes the next photo. Detail galleries scroll horizontally. Removing all photos restores the illustrative fallback. All photos remain in the local SQLite database and are included in backups; no external photo storage is required.

Legacy single photos are migrated without changing their bytes. The original cover-image URL and single-image creation endpoint remain compatible. Gallery retrieval enforces listing visibility. Photo batches are validated before committing, and failed replacement preserves the existing photo. Listing and photo changes are audited.

## Account recovery and role maintenance — 18 October 2026

See [Gmail setup and account security](deploy/GMAIL.md) for configuring the sending account, password reset/change, email invitations, administrator-issued recovery links, authenticator MFA, and custom-role maintenance. Email delivery requires a privately configured Gmail app password; other recovery/security and role workflows work without SMTP.
