# Self-hosted libraries

These files are served by StudySmart itself so the service worker can cache them and the app works offline. They are byte-for-byte copies of the published files. Each was checked against the Subresource Integrity hash the templates used when they loaded the files from the CDN (27 November 2026).

| File | Downloaded from | Hash |
| --- | --- | --- |
| `leaflet/leaflet.js` | https://unpkg.com/leaflet@1.9.4/dist/leaflet.js | `sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=` |
| `leaflet/leaflet.css` | https://unpkg.com/leaflet@1.9.4/dist/leaflet.css | `sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=` |
| `leaflet/images/*.png` | https://unpkg.com/leaflet@1.9.4/dist/images/ | Not published with hashes |
| `bootstrap/bootstrap.min.css` | https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css | `sha384-QWTKZyjpPEjISv5WaRU9OFeRpok6YctnYmDr5pNlyT2bRjXh0JMhjY6hW+ALEwIH` |

Licences: Leaflet is BSD 2-Clause (`leaflet/LICENSE`) and Bootstrap is MIT (`bootstrap/LICENSE`).

To check a file again, for example with OpenSSL:

```
openssl dgst -sha256 -binary leaflet/leaflet.js | openssl base64 -A
```
