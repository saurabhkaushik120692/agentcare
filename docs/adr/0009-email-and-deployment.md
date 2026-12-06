# ADR 0009: Email delivery and deployment on EC2

- Status: Accepted
- Date: 2026-12-06

## Decision
### Email
- Send SMTP with `aiosmtplib` behind the `EmailSender` Protocol; provider is chosen by `.env`.
- **Amazon SES** in production (request production access early; new accounts start in a sandbox).
- **Resend** as a fallback provider.
- **Mailpit** container locally (catches all mail, web inbox on port 8025); a fake sender in tests.
- A custom domain with SPF/DKIM records is required before real sending (to be purchased).

### Deployment
- One **EC2 `t3.small`** (x86) on a new AWS account using free credits.
- **Docker Compose** services: `nginx`, `certbot`, `web` (uvicorn with `--proxy-headers`),
  `worker`, `postgres` (named volume), `migrate` (one-shot `alembic upgrade head`),
  plus an `uploads` volume.
- **Nginx** reverse proxy: HTTP → HTTPS redirect, HSTS, `client_max_body_size` raised
  for document uploads, `X-Forwarded-*` headers.
- **Let's Encrypt via certbot** (HTTP-01 challenge, ~90-day certificates, automatic
  renewal and nginx reload). First certificate bootstrapped with an HTTP-only config.
- Until the domain exists, run over HTTP with `SESSION_COOKIE_SECURE=false`.
- Security group opens only 80/443; SSH restricted to one IP or replaced by Session Manager.
- Nightly `pg_dump` to S3.
- Deploy manually first (`git pull` + `docker compose up -d --build`), then GitHub
  Actions: test → build → push to GHCR → server pulls.

## Why
- The SMTP adapter makes the provider a config change.
- Nginx + certbot were chosen over Caddy specifically to learn reverse proxying and
  how certificates are issued and renewed.
- Everything self-hosted in containers is cheap and portable.

## Alternatives considered
- Gmail SMTP (personal sender, low limits, may be blocked).
- Caddy (automatic HTTPS, but hides the learning); Traefik.
- RDS (extra cost), ECS/Fargate or App Runner (more AWS to learn), Lightsail, Kubernetes.
- ARM `t4g` (cheaper, but needs multi-architecture image builds).

## Consequences
- Database and app share one machine, so backups are mandatory.
- Moving hosts later is mostly copying the compose file and volumes.
