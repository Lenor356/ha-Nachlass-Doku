# Hausbuch for Home Assistant

[Deutsch](README.md)

Hausbuch ("house book") reads your Home Assistant installation and writes a manual from it: **what** exists, **how** it
works, **where** it is programmed and **why** it was built that way. For yourself in two years, and for anyone who has to
take over your smart home.

> **Early test version (0.7.0).** Checked in test installations with made-up data, not yet widely in real homes.
> Make a backup before installing.

![Start page](docs/images/startseite.webp)

## Features
- Explains automations, scripts and scenes step by step in plain language, without AI.
- Shows file and line, or opens the editor in Home Assistant with a direct link.
- Finds links Home Assistant does not report itself, for example in templates.
- Groups related parts into topics that you can rename and rearrange.
- Asks you for reasons and remembers your answers and notes.
- The **Systems** page describes every integration and app: what it does, how it is set up, what it controls and which
  automations, scripts and dashboards use it. The details come from Home Assistant itself, without a list of known
  integrations, so new ones appear on their own.
- **Emergency page:** what to do when Home Assistant no longer runs, who can help, where the backup is. Steps and addresses are
  filled in for you, you add the rest. Made for printing.
- The **Access** page shows where passwords and logins are kept (file, line, integration, account), never the password.
- Search with filters for kind, status and source.
- Rebuilds the book every month and shows what changed.
- Print view, Markdown and a standalone HTML file. German and English.

## Installation
Requires Home Assistant 2026.11 or newer.

**Marketplace:** open custom repositories, add `https://github.com/Lenor356/ha-Nachlass-Doku` as type *Integration*,
install Hausbuch (restart if asked), then add it under *Settings → Devices & services → Add integration*. There is nothing
to fill in. Open it from the sidebar; only administrators can see it.

**Manual:** copy `custom_components/hausbuch` from the ZIP to `/config/custom_components/hausbuch`, restart, add the
integration.

## Safety and privacy
- Read-only: it switches nothing and does not change your configuration.
- Secrets are removed while reading. This is thorough but no guarantee; proofread before sharing an export. Device names
  and your own texts stay readable.
- Nothing leaves your home unless you turn on AI (off by default). AI uses an AI Task entity you already have; the monthly
  run then uses it too, which may cost money with cloud providers.

## Limits
Logic outside Home Assistant (KNX direct links, Node-RED, device settings) stays invisible, and the book says so. It relies
on internal Home Assistant structures and may need updates after major releases.

## License
[MIT](LICENSE), see [THIRD_PARTY.md](THIRD_PARTY.md).
