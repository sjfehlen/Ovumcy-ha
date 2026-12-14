<img src="docs/icon.svg" alt="" width="96" align="right">

# HearthCycle for Home Assistant

Custom integration (installable from the Home Assistant Marketplace) for **HearthCycle**, a self-hosted menstrual cycle tracker
split from [Ovumcy](https://github.com/ovumcy/ovumcy-web). It exposes cycle day, phase, fertility
status, and predicted period/ovulation dates as sensors, and adds a **HearthCycle** sidebar panel
(Today, Calendar, Insights) that can also log period days.

> [!WARNING]
> **Needs HearthCycle (or an HearthCycle build with API keys).** The integration authenticates with a
> per-account API key. HearthCycle has them; upstream `ovumcy/ovumcy-web` does not, so it will not
> connect to a stock Ovumcy install.
>
> **Not medical advice, and not contraception.** The phases, fertility status and predicted dates
> it shows are estimates calculated by HearthCycle from the data entered. They can be wrong, and
> must not be used to avoid or achieve pregnancy, to diagnose anything, or to make medical
> decisions. Talk to a healthcare professional for any of those.
>
> **Sensitive data.** The entities carry reproductive-health information. Anyone with access to
> your Home Assistant (users, backups, voice assistants, dashboards, automations) may be able to
> see it. See [This is reproductive-health data](#this-is-reproductive-health-data) below.
>
> Provided as is, with no warranty.

> [!NOTE]
> **Coming from the Ovumcy integration (`ovumcy`, 0.4.x and earlier)?** This is the same project
> under a new name and a new domain, `hearthcycle`. Home Assistant treats it as a new integration:
> remove the old Ovumcy entry, add HearthCycle with your API key, and the entities come back as
> `sensor.hearthcycle_*` (history starts fresh).

## Auth model — read this first

The integration authenticates with a **per-account API key**, sent as `Authorization: Bearer <key>`.
There is no login, no session cookie and no stored password. You create the key in HearthCycle under
**Settings → API key**, choose a scope, and paste it into Home Assistant; it is shown only once.

**This needs a build that supports API keys**: HearthCycle does. Upstream `ovumcy/ovumcy-web`
has no API keys, so on a stock Ovumcy install this integration cannot sign in.

- **Scope:** a **read-only** key is enough for the sensors and for viewing the panel. To log
  period days from the panel, use a **period** key: it can also set or clear the period flag
  and flow on a day and mark a cycle start, and nothing else (no notes, symptoms or other data).
  Switch keys any time with Settings → Devices & services → HearthCycle → ⋮ → **Reconfigure**.
- **Revoking or replacing the key** in HearthCycle makes the next poll fail with "rejected", and Home
  Assistant then asks you for a new key (a "Re-authenticate" prompt
  under Settings → Devices & Services) instead of retrying forever.
- **2FA and SSO accounts work**, because a key skips the sign-in step entirely.
- **The key is stored in Home Assistant's config entry**, like any other token. Anyone who can read
  your HA config storage can read it, so treat HA backups accordingly.

If you'd rather not keep a token in Home Assistant, don't install this — use HearthCycle's built-in
webhook reminders or its
`.ics` calendar feed with HA's calendar integration instead.

## This is reproductive-health data

The entities this integration creates report cycle phase, fertility status, and predicted period/
ovulation dates. Two things Home Assistant does **not** do automatically, that you should set up
yourself:

- **Recorder history.** HA integrations cannot opt entities out of the recorder from code —
  add this integration's entities (or the whole `hearthcycle` domain) to your `recorder: exclude:`
  config if you don't want years of cycle history sitting in the HA database:
  ```yaml
  recorder:
    exclude:
      entity_globs:
        - sensor.hearthcycle_*
        - binary_sensor.hearthcycle_*
  ```
- **Voice assistant exposure.** Alexa/Google Assistant/Assist expose newly-added entities based
  on your HA instance's default exposure settings. Check Settings → Voice Assistants after setup
  and explicitly un-expose these entities unless you want your voice assistant able to answer
  "what's her cycle day" out loud.

## The HearthCycle panel

A sidebar panel in the style of Home Assistant's own pages:

- **Today** — a cycle ring (day N of ~average, period and estimated fertile window marked), the
  phase, next period, fertile window and ovulation, and one-tap logging: *Period started today*
  with a flow, or today's flow while a period is running.
- **Calendar** — a month view of logged period days (shaded by flow), cycle starts, the
  predicted period, the estimated fertile window and ovulation. Tap a day to set or clear its
  period and flow, or start a cycle there. Every change has an Undo.
- **Insights** — average cycle and period length, range, cycles tracked, and the last 12 cycles
  as bars.

Only period fields reach the panel: notes, mood, temperature, sex activity and symptoms stay in
HearthCycle.

### Who sees which account

Add the integration once per HearthCycle account (each with that account's own API key and its
own name). Rename an account later with ⋮ → **Reconfigure**: the device and every entity ID still
using the old automatic name follow. Then, for each
account, choose **who can see it**: Settings → Devices & services → HearthCycle → the account's
**Configure** → *People who can see this account*. Pick as many people as you like — the owner, a
partner, and so on. Each person needs a Home Assistant user linked to them (Settings → People).

- The panel shows each user only the accounts that list them, with a switcher if there are
  several. The panel's websocket API enforces the same list, not just the sidebar.
- **Admins are not added automatically.** An account nobody is listed on is admins-only.
- The sidebar entry stays admin-only until some account is shared; after that everyone sees the
  sidebar entry, and anyone not listed on an account gets "No HearthCycle account is shared with you".
- **This controls the panel only.** Home Assistant has no per-user entity permissions: every
  account's sensors remain readable by any logged-in user through dashboards, history and
  developer tools (see the recorder and voice-assistant notes below).

## Installation

Updates arrive through the Marketplace like any other repository: download the new version, then
restart Home Assistant.


1. Settings → **Marketplace** → ⋮ → Custom repositories → add
   `https://github.com/sjfehlen/hearthcycle-ha`, type **Integration**
2. Find "HearthCycle" in the Marketplace, download it, and restart Home Assistant

   > On Home Assistant before 2026.11, the Marketplace is the HACS add-on: the same steps work
   > under HACS → ⋮ → Custom repositories.
3. In HearthCycle: Settings → API key → choose **Read only** → Generate, and copy the key
4. Settings → Devices & Services → Add Integration → "HearthCycle"; give the account a name (e.g.
   `Sam`, which makes entities like `sensor.hearthcycle_sam_current_cycle_day`), enter your instance's base URL
   (e.g. `https://cycle.fehlenfusion.com`) and paste the key
5. If setup fails with "Could not connect" and you've confirmed the URL works in a browser,
   your HA instance's DNS may not be resolving the hostname (this can happen on HAOS VMs not
   using the same resolver as other LAN clients). Set the optional **IP override** field to
   the server's LAN IP — this pins only the network connection to that IP while still using
   the real hostname for HTTPS/cert verification, so it's safe with `COOKIE_SECURE=true`
   deployments (a bare `http://ip:port` base URL is not, since the auth cookie won't persist
   over plain HTTP)

## Entities

| Entity | Enabled by default | Source field |
|---|---|---|
| `sensor.*_current_cycle_day` | Yes | `current_cycle_day` |
| `sensor.*_current_phase` | Yes | `current_phase` (menstrual/follicular/ovulation/luteal/unknown) |
| `sensor.*_current_fertility` | Yes | `current_fertility` (fertile/outside_estimated_window/unknown — never "not fertile") |
| `sensor.*_next_period_start` | Yes | `next_period_start` (projected, may be null) |
| `sensor.*_ovulation_date` | Yes | `ovulation_date` (projected or BBT-confirmed) |
| `binary_sensor.*_period_active` | Yes | derived: `current_phase == "menstrual"` |
| `sensor.*_fertility_window_start` / `_end` | No | fertility window bounds |
| `sensor.*_average_cycle_length` | No | rolling average, in days |
| `sensor.*_luteal_phase` | No | inferred or default luteal phase length |
| `binary_sensor.*_ovulation_confirmed` | No | BBT-confirmed vs. projected |

Any projected field can be `null` — HearthCycle withholds predictions it doesn't have enough history
to stand behind (see `suppression` in the API response) rather than guessing. Sensors will show
`unknown` in that state, which is correct, not a bug.

## Not supported

- Logging anything other than period days and cycle starts. A period key can't write symptoms,
  notes, temperature or mood, so neither can the panel.
- Services/actions for automations; logging is panel-only for now.
