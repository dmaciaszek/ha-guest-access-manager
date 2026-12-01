# Guest Access Manager

A small Home Assistant integration that gives a guest (a neighbour feeding the cat,
family, a cleaner) **time-limited access to your door and gate through a web link and
a PIN**. The guest installs nothing and needs no Home Assistant account.

- The guest opens a link, enters a PIN and gets three buttons: **unlock door**,
  **lock door** and (optionally) **open gate**.
- Access works only between the dates you set and inside the access hours you set
  (e.g. `08:00-10:00, 17:00-19:00`). Outside those windows **every portal URL returns 404**.
- After a guest unlock, the door is **locked automatically after 30 minutes**
  (configurable). Any lock action, from any source, cancels the pending relock.
- Every guest action fires an event, so your own notification automation can tell you.

## How it works

```
Guest's phone ──HTTPS──> reverse proxy (guest subdomain, 3 paths only) ──> Home Assistant
                                                                           └─ Guest Access Manager
                                                                              ├─ page + JSON API
                                                                              ├─ link/PIN check, sessions
                                                                              └─ lock / gate entities
```

1. In Home Assistant set **Valid from**, **Valid until** and **Access hours**, then press
   **Create invitation**. A persistent notification shows the link and the PIN.
2. Send the link to the guest (e.g. SMS) and give the PIN separately (e.g. in person).
3. During the access windows the guest opens the link, enters the PIN and sees the
   buttons. A session lasts 15 minutes (configurable), then the PIN is asked again.

Creating a new invitation invalidates the previous link and PIN.
**Revoke invitation** ends access immediately.

## Security model

| Measure | Details |
|---|---|
| Portal hidden outside windows | Page, assets and API answer `404` unless an invitation is active right now. |
| Link token | 256-bit random token in the URL fragment (`#t=…`). Browsers do not send the fragment to servers, so it does not appear in proxy logs. Stored only as a SHA-256 hash. |
| PIN | 6 random digits, stored only as a salted PBKDF2 hash. Shown once, in a persistent notification (or returned by the service). |
| Attempt limit | Progressive delay per client address (3 failures → 60 s, 5 → 5 min, 8 → 15 min). Never a permanent block, so a bot cannot lock your guest out. |
| Leaked link detection | 10 wrong PINs entered with a valid link pause logins for 15 minutes and fire a notification event. |
| Every request re-checked | Each status/action call checks the session, the dates and the hours on the server. Hiding buttons in the page is only cosmetics. |
| Least privilege | The guest can only call unlock/lock on the configured lock and release the configured gate. No other entity, no HA token, no HA account. |
| Browser hardening | Strict Content-Security-Policy (no inline code, no external resources), `no-store`, `no-referrer`, `nosniff`, `X-Frame-Options: DENY`, `noindex`. |
| Owner controls | Status sensor, revoke button, configurable relock and session length. |

Limits you should be aware of:

- The code runs inside Home Assistant Core. Keep it small and reviewed; it is
  intentionally a few hundred lines.
- Access depends on the whole chain (internet, proxy, Home Assistant, the lock's
  radio link). **Keep a physical fallback** (a spare key) for the guest.
- Anyone holding both the link and the PIN has the guest's access until it expires
  or you revoke it.

## Installation (HACS)

1. HACS → ⋮ → **Custom repositories** → add this repository's URL, type **Integration**.
2. Install **Guest Access Manager** and restart Home Assistant.
3. Settings → Devices & services → **Add integration** → *Guest Access Manager*.

### Configuration

| Field | Meaning |
|---|---|
| Lock | The `lock` entity the guest may control. |
| Door sensor (optional) | `binary_sensor` (on = open). The automatic relock waits for the door to close. |
| Gate (optional) | A `switch` (turned on, then off after 2 s as a safety net) or a `button` that releases the gate. |
| Public portal URL | e.g. `https://guest.example.com` – used to build the link. |
| Notification event name | Event fired with `type`, `title`, `message`, `icon`. |
| Automatic relock | Minutes after a guest unlock (default 30). |
| Guest session length | Minutes before the PIN is asked again (default 15). |

All fields can be changed later under **Configure**.

### Entities

| Entity | Purpose |
|---|---|
| `datetime` Valid from / Valid until | Invitation dates. |
| `text` Access hours | `08:00-10:00, 17:00-19:00`; empty = all day; `22:00-02:00` crosses midnight. |
| `button` Create invitation | New link + PIN (persistent notification). |
| `button` Revoke invitation | Invalidates link + PIN. |
| `sensor` Status | `none`, `scheduled`, `active`, `outside_hours`, `expired`; attributes: active sessions, pending relock time, last guest action. |

### Services

- `guest_access_manager.create_invitation` – returns `link`, `pin`, `valid_from`,
  `valid_until`, `access_hours` (use with `response_variable`, e.g. to send the link to
  your own phone).
- `guest_access_manager.revoke_invitation`.

## Reverse proxy

Expose **only** the portal on its own subdomain. See
[`nginx/guest.example.com.conf`](nginx/guest.example.com.conf): it forwards `/`,
`/app.js`, `/app.css` and `/api/guest_access_manager/(login|status|action)` and returns
404 for everything else. It also rate-limits the API.

Home Assistant must trust the proxy (`use_x_forwarded_for` and `trusted_proxies`) so
that the attempt limit sees real client addresses.

## Notifications

Point an automation at the configured event, for example:

```yaml
triggers:
  - trigger: event
    event_type: guest_access_manager_notification
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "{{ trigger.event.data.title }}"
      message: "{{ trigger.event.data.message }}"
```

Event `type` values: `guest_unlock`, `guest_lock`, `guest_gate`, `guest_action_failed`,
`relock_done`, `relock_failed`, `relock_waiting_door`, `suspicious_pin`.
Texts are Polish when Home Assistant's language is Polish, English otherwise.

## Development

The security-relevant pure logic (secrets, hashing, hours, status, attempt limiter) lives
in `core.py` without Home Assistant imports and is unit-tested:

```bash
pip install pytest
pytest -q tests
```

## License

MIT
