<img src="docs/icon.svg" alt="" width="96" align="right">

# HearthCycle for Home Assistant

Custom integration (installable from the Home Assistant Marketplace) for **HearthCycle**, a
self-hosted menstrual cycle tracker. It exposes cycle day, phase, fertility status, and predicted
period/ovulation dates as sensors, and adds a **HearthCycle** sidebar panel (Today, Calendar,
Insights) that can also log period days.

> [!WARNING]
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

## Auth model — read this first

The integration authenticates with a **per-account API key**, sent as `Authorization: Bearer <key>`.
There is no login, no session cookie and no stored password. You create the key in HearthCycle under
**Settings → API keys**: name it (e.g. "Home Assistant"), choose a scope, and paste it into Home
Assistant; it is shown only once. An account can hold several keys, each revocable on its own.

- **Scope:** pick the smallest one that does what you want. The integration reads the key's scope,
  so the panel only offers what the key allows.

  | Scope | Sensors and panel can… |
  |---|---|
  | `read` | show everything (view only) |
  | `period` | also log period days and flow, and mark or remove a cycle start |
  | `log` | also edit every day field (mood, symptoms, temperature, cervical mucus, sex, pregnancy test, cycle factors, notes) and turn pregnancy mode on or off |
  | `manage` | also register Home Assistant as HearthCycle's **change webhook**, so edits made in HearthCycle show up within seconds instead of within a minute |

  Switch keys any time with Settings → Devices & services → HearthCycle → ⋮ → **Reconfigure**.
- **Timezone and source:** every request names Home Assistant's timezone, so "today" is the same
  day in both. Every change made from the panel is labelled *Home Assistant · <user>*, which
  HearthCycle shows on the day, so a shared account shows who logged what.
- **Updates:** the integration asks HearthCycle's change feed what changed every minute (a tiny
  request) and re-reads predictions, cycles and settings only when something did, and hourly.
  With a `manage` key, HearthCycle also posts a notice to a Home Assistant webhook on each change;
  the notice carries no data and no signature, so Home Assistant only uses it as a cue to ask the
  feed sooner. Removing the account turns the notices off again. The webhook URL uses Home
  Assistant's *internal* URL (Settings → System → Network), which HearthCycle must be able to reach.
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
  with a flow, or today's flow while a period is running. While pregnancy mode is on, a card shows
  the week, trimester, due date and this week's notes from HearthCycle; a `log` key can turn
  pregnancy mode on (from a due date or the last period) and off.
- **Calendar** — a month view of logged period days (shaded by flow), cycle starts, and
  HearthCycle's own forecast: predicted periods, fertile window and peak, and ovulation. Weeks
  start on the day set in HearthCycle unless your Home Assistant profile picks one. Tap a day to set
  or clear its period and flow or start a cycle there; with a `log` key, the same dialog edits
  mood, symptoms, temperature (in the unit set in HearthCycle), cervical mucus, sex, pregnancy test,
  cycle factors and notes, showing only the fields you track in HearthCycle. Every change has an
  Undo.
- **Insights** — average cycle and period length, range, cycles tracked, and HearthCycle's last 12
  cycles as bars (uncertain starts marked with ?). A cog marks a cycle that HearthCycle starts from
  its *last period start* setting rather than a logged period; tap it (or the day in the calendar)
  to remove that start.

The snapshot the panel receives holds period days, forecasts, cycles and settings. A day's other
fields (mood, symptoms, notes…) are read from HearthCycle only when someone opens that day.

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
3. In HearthCycle: Settings → API keys → name it, choose a scope (**Read only** to view, **Period**
   to log period days, **Log** to edit everything, **Manage** for instant updates; see the table
   above) → Create, and copy the key
4. Settings → Devices & Services → Add Integration → "HearthCycle"; give the account a name (e.g.
   `Sam`, which makes entities like `sensor.hearthcycle_sam_current_cycle_day`; leave it empty to
   use the display name from HearthCycle), enter your instance's base URL
   (e.g. `https://cycle.fehlenfusion.com`) and paste the key
5. If setup fails with "Could not connect" and you've confirmed the URL works in a browser,
   your HA instance's DNS may not be resolving the hostname (this can happen on HAOS VMs not
   using the same resolver as other LAN clients). Set the optional **IP override** field to
   the server's LAN IP. This pins only the network connection to that IP, while HTTPS and the
   certificate check still use the real hostname. Setting the base URL to a bare
   `http://ip:port` also works, but then the API key is sent unencrypted on every request.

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

- Services/actions for automations; logging is panel-only for now.
- Adding or renaming symptom types: that stays in HearthCycle (the panel offers the ones you have).
