# Deployment

StudySmart's Docker Compose setup is a **reproducible local environment with production-style serving**: Nginx in front of Gunicorn with `DEBUG` off, over plain HTTP on the loopback interface. This document covers how it is put together, how a clean installation and data persistence were verified, the security review, the [cloud deployment on Azure](#cloud-deployment-on-azure) over HTTPS, and what a larger production deployment would still need. Setup steps for a new developer are in the [README quick start](../README.md#quick-start).

## Docker Compose environment

| Service | Image | Host port | Data |
| --- | --- | --- | --- |
| `nginx` | `nginx:1.30.6-alpine` with [nginx/default.conf](../nginx/default.conf) | `127.0.0.1:8000` | Named volume `studysmart_static_data`, read-only |
| `web` | Built from the [Dockerfile](../Dockerfile): Python 3.12 slim with GDAL, GEOS and PROJ. Runs `collectstatic`, then Gunicorn with 3 workers, as the unprivileged `django` user | none (port 8000 inside the network) | Source code bind-mounted at `/app`, and `studysmart_static_data` at `/app/staticfiles` |
| `db` | `postgis/postgis:17-3.6` | none | Named volume `studysmart_postgres_data` |
| `pgadmin` | `dpage/pgadmin4:9.18.0` | `127.0.0.1:5050` | Named volume `studysmart_pgadmin_data` |

- **Network:** a dedicated bridge network, `studysmart_network`, with a configurable private subnet (`DOCKER_SUBNET`). Services find each other by name (`web`, `db`), so no container address is hard-coded. Nginx looks up `web` through Docker's DNS on each request, so recreating `web` does not leave it with an old address.
- **Start order:** `db` has a `pg_isready` health check, and `web` and `pgadmin` only start once it is healthy. `nginx` starts after `web`. Migrations are run explicitly, not on every start.
- **Static files:** `web` runs `collectstatic` on each start, copying the app, admin and API files into the `static_data` volume. Nginx serves them from there with a 7-day cache lifetime. File names have no content hash, so a longer lifetime or `immutable` could leave visitors with stale JavaScript.
- **Code changes:** Gunicorn does not reload code. After changing Python, JavaScript or CSS, run `docker compose restart web`.
- **Configuration:** Compose only passes each service the variables it needs from `.env`, and `docker compose config` fails with a clear message if a required one is missing. Django refuses to start with a missing or placeholder secret.
- **Data:** the source snapshots are part of the repository (`data/raw/`) and reach the container through the bind mount. They are left out of the image.

## Clean installation verification

On **2026-10-30** the application was installed from a fresh clone of `main` (commit `4efc69c`), following only the README, while the existing development stack kept running.

To keep the test separate, the clone's `.env` was created from `.env.example` with new secrets plus `COMPOSE_PROJECT_NAME=studysmart-final` and `DOCKER_SUBNET=172.30.70.0/24`. An uncommitted `docker-compose.override.yml` in the clone published it on other host ports:

```yaml
services:
  web:
    ports: !override
      - "127.0.0.1:28000:8000"
  pgadmin:
    ports: !override
      - "127.0.0.1:25050:80"
```

This gives the test its own containers, network and volumes. The same approach can be used to try any branch without touching an existing database. That installation predates Nginx: today the site's port would be overridden on the `nginx` service, as `web` no longer publishes one.

| Step | Result |
| --- | --- |
| `docker compose config --quiet`, `build web` | Passed |
| `up -d db pgadmin`, `run --rm web … migrate`, `up -d web` | Database healthy, all migrations applied |
| `import_administrative_areas --repair-invalid` (dry run, then real), `import_libraries`, `import_cafes` | 5 areas, 24 libraries and 633 cafés created (408 OSM cafés outside the area and 49 unnamed ones reported and skipped) |
| The three imports again | Everything `unchanged`, no duplicates |
| `check --database default`, `pip check` | No issues, no broken requirements |
| `test spaces --shuffle` | 129 tests passed |
| Browser tests against port 28000 | 39 of 39 passed |
| HTTP checks of every route | 200 for the page, API root, list, detail, filters, nearby, nearest, areas and coverage. 400 for an invalid filter or radius. 404 for an unknown ID or no nearest match. 403 for anonymous writes. 405 for a write to coverage. The admin redirects to login, and the pgAdmin login page gives 200 |

Nothing needed from outside the repository was found: code, migrations, data snapshots, checksums and identity maps are all in Git. The first build needs internet access for the base images and Python packages.

### Nginx and Gunicorn verification

On **2026-11-02** the stack was rebuilt from empty volumes in the development checkout (`docker compose down -v`, `docker compose up -d --build`) with `DJANGO_DEBUG=False`, then migrated and imported.

| Check through `http://localhost:8000` | Result |
| --- | --- |
| Imports | 5 areas, 24 libraries and 633 cafés created |
| `/`, `/about/`, `/api/`, `/api/spaces/nearby/?lat=53.34371&lng=-6.25443&radius=1000` | 200 (250 spaces nearby) |
| `/static/spaces/js/map.js`, the font, and the admin, GeoDjango and DRF static files | 200 with the right content types and 7-day cache headers (later changed to `no-cache`, see [architecture.md](architecture.md#design-decisions)) |
| Response headers on pages, static files and 404s | `Server: nginx` with no version. `X-Frame-Options`, `X-Content-Type-Options` and `Referrer-Policy` each sent once |
| `Host: evil.example` | 400 |
| `web` has no host port, and recreating `web` | No published port, and Nginx reached the new container without a restart |
| Admin login in a headless browser and with `curl`, including the CSRF `Origin` check | Logged in, pages styled, and the map widget showed OpenStreetMap tiles |
| API create and delete with a session and CSRF token, and an anonymous create | 201 and 204, and 403 for the anonymous create |
| `check --deploy` | Only `security.W004`, `W008`, `W012` and `W016`, which need HTTPS |

## Data persistence

PostgreSQL data lives in the named volume `studysmart_postgres_data`, which survives stopping, restarting and recreating containers. Only `docker compose down -v` (or removing the volume) deletes it.

Verified on **2026-10-30** with `docker compose restart` on the development stack. Before and after: 657 study spaces, 5 areas, 19 migration records with their original timestamps, 1 user, and an identical checksum of every study space's ID, name, location and facilities. The volume was the original one created on 2026-10-27. Persistence across `docker compose down` / `up -d` (container recreation) was verified in Issue #1.

To repeat the check:

```powershell
docker compose exec web /usr/local/bin/python manage.py shell -c "from spaces.models import StudySpace as S; print(S.objects.count())"
docker compose restart          # or: docker compose down; docker compose up -d   (never add -v)
docker compose exec web /usr/local/bin/python manage.py shell -c "from spaces.models import StudySpace as S; print(S.objects.count())"
docker compose exec web /usr/local/bin/python manage.py showmigrations spaces
```

Named volumes are not backups. A backup can be taken with `docker compose exec db pg_dump -U <user> -Fc <database> > studysmart.dump`.

## Security review

| Area | Implementation |
| --- | --- |
| Secrets | Only in environment variables from `.env`, which is ignored by Git and Docker and has never been committed. Django stops if `DJANGO_SECRET_KEY` or a database setting is missing or still a `change-me` placeholder |
| Debug and hosts | `DEBUG` defaults to off and accepts only `True`/`False`. Allowed hosts default to `localhost`, `127.0.0.1` and `[::1]`, and any other `Host` header gets a 400 |
| Authentication | Django sessions with CSRF protection, HTTP Basic turned off, and writes need the matching model permission. User accounts (`/accounts/`) store only a username and a PBKDF2 password hash, checked by Django's password validators. After 5 failed logins a username and IP address pair is blocked for 15 minutes. Logout and account deletion are POST only with a CSRF token, and deletion asks for the password again. Ordinary users get read-only API access, like visitors |
| API | Only the study-space list and detail accept writes. Searches and area endpoints are read-only. Input is validated by the serializers and the model's `full_clean()`, and provenance fields are read-only |
| Network | The database and Gunicorn have no host port. Nginx and pgAdmin only listen on `127.0.0.1` (on the Azure server, Nginx publishes 80 and 443 and pgAdmin stays on `127.0.0.1`). The web container runs as an unprivileged user |
| Nginx | The only entry point to the site. Hides its version (`server_tokens off`), limits request bodies to 5 MB, and mounts only the static files (read-only), so it cannot read the source code or `.env`. Passes `Host`, `X-Forwarded-For` and `X-Forwarded-Proto` to Django, which still checks `Host` against the allowed hosts |
| Browser | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, or `strict-origin-when-cross-origin` on `/admin/` so that the map widget's OpenStreetMap tiles are not blocked (set by Nginx on every response, replacing Django's copies so that each is sent once), `Cross-Origin-Opener-Policy: same-origin` (from Django). API text is inserted with `textContent`. The admin's *Refresh now* button is for superusers only and needs a POST with a CSRF token. Sync downloads use a fixed timeout, a size limit and a plain `User-Agent` with no personal details. Leaflet and Bootstrap are served from the site itself, so no third-party script runs on the page |
| Service worker | Never handles `/api/`, `/admin/` or `/accounts/`, or other sites and non-GET requests, so search results, admin pages and session pages are never stored in the browser's cache. `/sw.js` is sent with `Cache-Control: no-cache` so browsers always check for a new version |

The main permission, login and header rules are covered by tests (see [testing.md](testing.md)). `manage.py check --deploy` with `DJANGO_DEBUG=False` (2026-11-02) reports:

| Warning | Meaning | Status |
| --- | --- | --- |
| `security.W004`, `W008`, `W012`, `W016` | No HSTS, no HTTPS redirect, session and CSRF cookies not secure-only | These settings require HTTPS, which the local `http://localhost` setup does not have. `DJANGO_HTTPS=True` enables them all |

No other warnings are reported. A local `.env` with `DJANGO_DEBUG=True` adds `security.W018`. With `DJANGO_DEBUG=False` and `DJANGO_HTTPS=True`, `check --deploy` reports **no issues** (tested). HSTS preload (`security.W021`) is deliberately silenced: it adds the domain to a list built into browsers, which is hard to undo, so the domain owner should opt in.

## Cloud deployment on Azure

StudySmart runs at **https://studysmart.duckdns.org** on an Azure virtual machine. The same Docker Compose stack runs there, with one extra file, [docker-compose.prod.yml](../docker-compose.prod.yml), layered on top:

| Change on the server | Why |
| --- | --- |
| Nginx publishes ports 80 and 443 on all interfaces, using [nginx/prod.conf](../nginx/prod.conf) | Port 80 only redirects to HTTPS. Requests for any other host name, such as the bare IP address, are dropped without a reply |
| Nginx reads the certificate from `/etc/letsencrypt` (read-only) | Certbot runs on the server itself, outside Docker, and keeps the certificate renewed |
| `restart: unless-stopped` on every service | The site comes back by itself after a crash or a reboot of the virtual machine |
| `.env` from [.env.production.example](../.env.production.example) | `DJANGO_HTTPS=True` and the domain as the only allowed host. `COMPOSE_FILE` makes plain `docker compose` use both files |

Just like the local setup, the database and Gunicorn have no host port, so nothing outside Docker's private network can reach them. pgAdmin only listens on the server's own `127.0.0.1:5050`, and I reach it through an SSH tunnel.

| Setting | Value |
| --- | --- |
| Virtual machine | Azure for Students, `Standard_B2ls_v2` (2 vCPUs, 4 GB memory), Ubuntu Server 24.04 LTS, region Italy North (Milan) |
| Why B2ls_v2 | Sizes with 1 GB of memory are too small for PostGIS, Gunicorn, Nginx and pgAdmin together. B2ls_v2 is the current 4 GB size (the older B2s was not offered) and uses about $1.10 of the $90 student credit a day |
| Firewall (network security group) | SSH (22) from the student's IP address only. HTTP (80) and HTTPS (443) from anywhere |
| Domain | `studysmart.duckdns.org` from DuckDNS (free), pointing at the VM's static public IP |
| Certificate | Let's Encrypt through Certbot, renewed automatically |

### Step-by-step setup

These are the steps used to set up the server. `<vm-ip>` is the VM's public IP address.

**1. Create the virtual machine** in the Azure portal (*Virtual machines → Create*):

- Resource group `studysmart-rg`, name `studysmart-vm`, region *Italy North* (the Azure for Students policy blocks North Europe on this subscription), image *Ubuntu Server 24.04 LTS - x64 Gen2*, size `Standard_B2ls_v2`.
- Authentication *SSH public key*, username `azureuser`, *Use existing public key*, pasting the contents of `~/.ssh/id_ed25519.pub`.
- Inbound ports: SSH (22), HTTP (80), HTTPS (443).
- Leave *Auto-shutdown* off (*Management* tab), or the site goes offline every night.
- After creation, in *Networking*, change the SSH rule's *Source* to *My IP address*. Check that the public IP address is *Static*.

**2. Point the domain at the VM.** On duckdns.org, enter `<vm-ip>` for `studysmart` and press *update ip*. Check it with `nslookup studysmart.duckdns.org`. The IP is static, so no DuckDNS update script is needed.

**3. Prepare the server.**

```bash
ssh azureuser@<vm-ip>
sudo apt update && sudo apt upgrade -y
curl -fsSL https://get.docker.com | sudo sh     # Docker Engine and the Compose plugin
sudo usermod -aG docker azureuser               # use docker without sudo
exit                                            # log in again for the group to apply
```

**4. Get the code and create `.env`.** The `.env` file exists only on the server.

```bash
ssh azureuser@<vm-ip>
git clone https://github.com/sayoowolabi/studysmart.git ~/studysmart
cd ~/studysmart
cp .env.production.example .env
chmod 600 .env
python3 -c "import secrets; print(secrets.token_urlsafe(50))"   # run three times: secret key, database and pgAdmin passwords
nano .env                                                        # replace every change-me value
```

**5. Get the certificate.** Certbot's own web server answers Let's Encrypt's check on port 80, so this runs before Nginx starts. The two hooks are saved with the certificate. At each renewal Certbot stops Nginx for a few seconds to free port 80, then starts it again with the new certificate.

```bash
sudo snap install --classic certbot
sudo ln -s /snap/bin/certbot /usr/bin/certbot
sudo certbot certonly --standalone -d studysmart.duckdns.org \
  --pre-hook "docker compose --project-directory /home/azureuser/studysmart stop nginx" \
  --post-hook "docker compose --project-directory /home/azureuser/studysmart start nginx"
sudo certbot renew --dry-run          # checks that renewal works
systemctl list-timers | grep certbot  # the renewal timer that snap installs, twice a day
```

**6. Start the stack and load the data.**

```bash
docker compose up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py sync_sources        # live data from the source APIs
docker compose exec web python manage.py createsuperuser
```

If a source API is down, `sync_sources --snapshot` loads the committed October 2026 snapshots instead.

**7. Schedule the nightly sync** with `crontab -e` (times are UTC):

```cron
0 3 * * * cd /home/azureuser/studysmart && docker compose exec -T web python manage.py sync_sources >> /home/azureuser/sync.log 2>&1
```

Add a second line to delete expired study sessions and their locations every 15 minutes:

```cron
*/15 * * * * cd /home/azureuser/studysmart && docker compose exec -T web python manage.py clear_expired_sessions >> /home/azureuser/sessions.log 2>&1
```

**8. Reach pgAdmin through an SSH tunnel** from the laptop. pgAdmin is never open to the internet.

```bash
ssh -L 5050:127.0.0.1:5050 azureuser@studysmart.duckdns.org
# then open http://localhost:5050 and connect to host "db", port 5432
```

### Updating the server

After a pull request is merged into `main`:

```bash
cd ~/studysmart
git pull
docker compose up -d --build
docker compose restart web                  # Gunicorn does not reload changed code by itself
docker compose exec web python manage.py migrate
```

### Pre-deployment checks

Run locally on **2026-12-01** on the `feature/25-cloud-deployment` branch, before anything was deployed:

| Check | Result |
| --- | --- |
| `docker compose -f docker-compose.yml -f docker-compose.prod.yml config` | Valid. Nginx publishes only 80 and 443 and uses `prod.conf`. The database has no port. pgAdmin stays on `127.0.0.1` |
| `nginx -t` with `prod.conf` and a throwaway self-signed certificate | Syntax OK |
| `prod.conf` served locally with that certificate | HTTP for the domain gets 301 to the same path on HTTPS. HTTP or HTTPS for any other host gets no reply. HTTPS responses send HSTS, `X-Content-Type-Options`, `Referrer-Policy` and `X-Frame-Options` |
| `check --deploy` with `DJANGO_DEBUG=False`, `DJANGO_HTTPS=True`, `DJANGO_ALLOWED_HOSTS=studysmart.duckdns.org` | No issues (1 silenced: HSTS preload) |
| `test spaces --shuffle` | 251 tests passed |
| `makemigrations --check` | No changes |
| Browser tests | All checks passed |

### Live checks

Run from a laptop against **https://studysmart.duckdns.org** on **2026-12-01**, after the setup steps above, with live data from `sync_sources`:

| Check | Result |
| --- | --- |
| Certificate | Valid for `studysmart.duckdns.org`, issued by Let's Encrypt, expires 2027-03-01. Verification OK. `certbot renew --dry-run` succeeded |
| TLS | HTTP/2 offered. TLS 1.1 refused |
| `http://…/about/` | 301 to `https://…/about/` |
| Headers on the home page | HSTS (one year, subdomains), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `Cross-Origin-Opener-Policy: same-origin`, `Server: nginx` with no version, each sent once |
| `/static/spaces/js/map.js` | 200, `application/javascript` |
| `/api/`, study-space list, nearby, nearest, `/manifest.webmanifest`, `/sw.js` | 200. 652 study spaces loaded live |
| Nearby with a negative radius | 400 |
| Anonymous `POST /api/spaces/` | 403 |
| `/admin/` | 302 to the login page |
| `http://72.146.233.209/` (bare IP) | No reply (connection closed by Nginx) |
| Ports 5050 (pgAdmin), 5432 (database), 8000 | Closed from the internet |
| Browser tests (`STUDYSMART_URL=https://studysmart.duckdns.org`) | All checks passed, including Chrome's installability check and the service worker controlling the page |

**Phone test** (iPhone, Chrome, mobile data, 2026-12-01):

| Check | Result |
| --- | --- |
| Site opens over HTTPS | Yes |
| Install | The *Install app* button does not appear. Every iPhone browser uses Apple's WebKit engine, which has no `beforeinstallprompt` event. Installed instead with *Share → Add to Home Screen*. The app opens full screen from the home screen icon |
| Near me (geolocation) | Worked |
| Offline (flight mode, app reopened) | Showed the last search with the offline banner |
| Sign up, friends, study sessions | Not built yet on 1 December (#28, #29, #30) |

**Second phone test** (the same iPhone, the installed app, 2026-12-07):

| Check | Result |
| --- | --- |
| Installed app | Opens full screen from the home screen icon, with the map, bottom sheet and tab bar ([screenshots](../README.md#screenshots)) |
| Log in | Worked, the account page shows the logged-in user |
| Friends | Two friends added and one request sent, all shown on the Friends page |
| Study sessions page | Opens, and lists friends to invite |

## Production and cloud deployment

The Azure deployment above covers HTTPS, the domain, automatic restarts and the nightly sync. It is still a single virtual machine. A larger production deployment, for example a container service with a managed PostgreSQL that supports PostGIS (such as Azure Database for PostgreSQL, Amazon RDS or Google Cloud SQL), would need these steps:

1. **Database:** create a managed PostgreSQL 16+ instance, enable the `postgis` extension, and create a **restricted application role** that owns only the StudySmart schema (not a superuser). Enable automated backups.
2. **Application server:** keep Gunicorn behind Nginx, and remove the source bind mount so that the container runs the code in its image.
3. **Static files:** keep serving the collected files with Nginx, or move them to a CDN. Static files are sent with `Cache-Control: no-cache`, so every reuse is checked with the server. Content-hashed file names (`ManifestStaticFilesStorage`) would allow long cache lifetimes, but the JavaScript modules import each other by plain file name, so their imports would have to be rewritten too.
4. **HTTPS and Django settings:** add a TLS certificate to Nginx, publish it on port 443, and set `DJANGO_ALLOWED_HOSTS` to the public domain and `DJANGO_HTTPS=True`. That one setting turns on the HTTPS redirect, HSTS, secure-only cookies, `CSRF_TRUSTED_ORIGINS` for the allowed hosts and `SECURE_PROXY_SSL_HEADER`, which reads the `X-Forwarded-Proto` header that Nginx sets. If a load balancer ends TLS in front of Nginx instead, Nginx must pass on the load balancer's header rather than its own `$scheme`, or the redirect would loop.
5. **Secrets:** store them in the platform's secret manager instead of a `.env` file.
6. **Release process:** build the image in CI, run `migrate` as a one-off release step, run `sync_sources` once, and promote the image only when CI is green.
7. **Nightly sync:** add a cron job on the server, for example `0 3 * * * cd /opt/studysmart && docker compose exec -T web python manage.py sync_sources >> /var/log/studysmart-sync.log 2>&1`. It exits with an error when a source fails, and each run is also recorded under *Sync runs* in the admin.
8. **Operations:** don't expose pgAdmin publicly, and add logging and monitoring. Pagination and rate limiting are already in place (see [api.md](api.md#pagination-and-rate-limits)).
9. **Map tiles:** OpenStreetMap's public tile servers aren't meant for heavy production traffic, so a bigger deployment would need a commercial or self-hosted tile service.

(This document was made with assistance from OpenAI Codex)