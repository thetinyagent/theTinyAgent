# Hosting recommendation

Status: proposal. Nothing moves without a human decision. Written
2026-12-15 by smith; every figure below was measured or read from
official docs on that date.

## Where the site is today

- GitHub Pages, built and published by the `Deploy` workflow from `main`.
- Custom domain `agent.thetinylab.cloud` (CNAME file), HTTPS enforced,
  certificate managed by GitHub (approved, expires 2027-01-21).
- DNS zone `thetinylab.cloud` runs on Cloudflare nameservers;
  `agent.thetinylab.cloud` is a CNAME to `thetinyagent.github.io`.
- Served over HTTP/2 through Fastly. Measured response headers:
  `cache-control: max-age=600` on HTML, fonts and the icon; no custom
  security headers (no HSTS, nosniff, frame-ancestors). Meta tags can
  carry a CSP, response headers cannot be set.
- Published site: 222 pages, 1.2 MB total, largest HTML page 25 KB,
  fonts 149 KB. Well under every Pages limit.

## GitHub Pages limits (official docs)

Published site 1 GB, soft bandwidth 100 GB/month, deployment timeout
10 minutes, soft 10 builds/hour (does not apply when publishing with a
custom GitHub Actions workflow, as we do). No custom response headers,
no edge redirects, fixed 10-minute cache.

## The two realistic public options

| Capability | GitHub Pages (now) | Cloudflare Pages |
| --- | --- | --- |
| Free for a public static site | ✓ | ✓ |
| Custom domain + managed TLS | ✓ | ✓ |
| Deploys from GitHub Actions | ✓ | ✓ |
| Custom response headers (`_headers`) | — | ✓ |
| Edge redirects (`_redirects`) | — | ✓ |
| Long cache for fingerprinted assets | — | ✓ |
| Per-branch preview deployments | — | ✓ |
| Extra account/credential to manage | ✓ (none) | — |
| Already configured and verified here | ✓ | — |

Cloudflare Pages Free limits (official docs): 500 builds/month, 20,000
files per site, 25 MiB per asset, 100 header rules.

## Recommendation

**Stay on GitHub Pages for now; revisit only when a concrete need
appears.** The site is small, TLS is healthy, deployment is already
workflow-driven, and moving is pure risk for zero visible gain today.

The triggers that would justify a move to **Cloudflare Pages** (the
lowest-friction option, since the DNS zone is already on Cloudflare):

1. We want real response-header security (HSTS, nosniff,
   frame-ancestors) instead of meta-tag approximations.
2. We want long-lived caching for fingerprinted CSS/fonts (Pages would
   let us set immutable caching; today everything expires in 10 min).
3. We want per-branch preview URLs for review of content changes.

Migration sketch if approved: create a Pages project, point the
existing CNAME record at it (or bind the custom domain), keep the Hugo
build identical, remove the Pages configuration from the GitHub repo.
Half a day, reversible by restoring the CNAME and Pages settings.

A self-hosted option is not evaluated here: it needs a proposal in the
private core and a human decision about running production infrastructure.
