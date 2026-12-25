# Hausbuch for Home Assistant

[Deutsch](README.md)

Hausbuch ("house book") reads your Home Assistant installation and writes a manual from it: **what** exists, **how** it
works, **where** it is programmed and **why** it was built that way. For yourself in two years, and for anyone who has to
take over your smart home.

> **Early test version (0.7.2).** Runs in test installations and in one large real home with more than 4,000 entities, but is
> not widely tested yet. Make a backup before installing. See the [change log](CHANGELOG.md) for what is new.

![Overview with a cutaway house and the topics](docs/images/startseite.webp)

*All pictures show an invented house and the German interface. The interface is also available in English.*

## What is inside
| Page | Content |
|---|---|
| **Overview** | The house at a glance, topics, the five most important open questions, findings and changes |
| **Emergency** | What to do when Home Assistant stops responding, who can help, where the backup is. Made for printing |
| **Rooms** | What belongs to a room and what acts on it from elsewhere |
| **Automations, Scripts, Helpers** | Every routine and calculated value step by step in plain language |
| **Energy** | Every value of the energy dashboard traced back to its meter |
| **YAML** | What is defined in files instead of the interface, with file and line |
| **Systems** | Every integration and app: what it does, how it is set up, who uses it |
| **Entities** | Reference with search and filters |
| **Access** | Where passwords and logins are kept, never the password itself |
| **Findings** | First what is not working right now, then possible traps, then things to tidy up |
| **Changes** | What is different since the last run |

### Routines in plain language
Automations, scripts and scenes are explained step by step, without AI, with a diagram, a direct link to the editor and the
reason why they exist. Descriptions, notes and YAML comments are read too. If a reason is missing, the house book asks you
and remembers the answer. What it cannot put into words safely is shown as code instead of guessed.

![An automation with diagram and steps](docs/images/ablauf.webp)

### For emergencies
Steps, addresses and backup status are filled in for you. Eight questions only you can answer, such as who can help and what
still works without Home Assistant. Print the page: when the system is down, it cannot be seen on a screen.

![Emergency page](docs/images/notfall.webp)

### Where does this value come from?
![Energy page showing the origin of a value](docs/images/energie.webp)

### And also
- Groups related parts into topics that you can rename and rearrange.
- Finds links Home Assistant does not report itself, for example in templates.
- Has no fixed list of integrations. Everything comes from Home Assistant itself, so new ones appear on their own.
- Reads again every month and shows what changed.
- Print view, Markdown and a standalone HTML file. Light and dark, German and English.

![Dark mode](docs/images/dunkel.webp)

## Installation
Requires Home Assistant 2026.11 or newer.

**Marketplace:** open custom repositories, add `https://github.com/Lenor356/ha-Nachlass-Doku` as type *Integration*,
install Hausbuch (restart if asked), then add it under *Settings → Devices & services → Add integration*. There is nothing
to fill in. Open it from the sidebar; only administrators can see it.

**Manual:** copy `custom_components/hausbuch` from the ZIP to `/config/custom_components/hausbuch`, restart, add the
integration.

**After an update:** restart Home Assistant. The old book stays visible at first and is read again by itself about 15 minutes
after the start, once all devices have reported back. The exact time is shown at the top of the page. Your texts are kept.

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
