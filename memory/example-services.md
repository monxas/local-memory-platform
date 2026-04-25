# Example Services

## Media stack
- Path: `/srv/stacks/media/docker-compose.yml`
- Services: Sonarr, Radarr, Jellyfin, Prowlarr
- API headers use `X-Api-Key` with values stored in environment variables.

## Cloudflare tunnel troubleshooting
If a site returns 502, check cloudflared health, upstream container state, DNS route, and tunnel logs.
