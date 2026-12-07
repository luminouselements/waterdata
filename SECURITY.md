# Security Policy

## Reporting a vulnerability

Please do not report security vulnerabilities in public issues or discussions.
Use GitHub's private vulnerability reporting for this repository:

<https://github.com/luminouselements/scripts/security/advisories/new>

If private reporting is unavailable, contact the repository maintainers through
their GitHub profile to request a private reporting channel. Do not include
exploit details in a public issue.

Include the affected file or component, impact, and steps to reproduce where
safe to do so. Do not include API keys, node credentials, private network
details, or other secrets in a report.

## Deployment guidance

- Keep API keys in environment variables or an untracked `.env` file.
- Restrict the Meshtastic TCP interface to trusted hosts and networks.
- Do not expose cache files or logs publicly; they may reveal operational
  details.
- Treat these threshold alerts as informational, not as official emergency
  warnings.
