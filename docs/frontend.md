# A frontend in front of CTFd

Some events keep CTFd private and give players another site: a custom scoreboard, a game, a mobile
app. That site signs the players in, calls CTFd's API for them (usually with each player's own API
token), and serves every page and file itself.

CTFd then has one client, the site. Left alone, Warden would log the site's address and
`User-Agent` for everything, and it would never see a request the site refuses on its own, such
as an AI assistant fetching a link a player pasted into it.

With a **frontend key**, the site tells Warden whose browser each call is for, and reports the
requests CTFd never sees.

## Set it up

1. **Admin → Warden → A frontend in front of CTFd → Make a frontend key.** Copy the key: only its
   digest is stored, and it is shown once. (Or set `WARDEN_FRONTEND_KEY` in CTFd's environment.)
2. Give the key to the frontend as a server-side secret. It must never reach a browser.
3. Send the headers below on every call the frontend makes to CTFd for a player.

Requests without the key are handled as before, and the `X-Warden-Client-*` headers on them are
ignored: a player who reaches CTFd directly cannot set them.

## What the frontend sends

On each call to CTFd made for a player (with the player's token in `Authorization` as usual):

| Header | Value |
| --- | --- |
| `X-Warden-Frontend-Key` | The key. |
| `X-Warden-Client-IP` | The player's address, as the frontend sees it. |
| `X-Warden-Client-User-Agent` | The player's `User-Agent`, unchanged. Empty if the browser sent none. |
| `X-Warden-Client-Accept-Language` | The player's `Accept-Language`. |
| `X-Warden-Client-Sec-CH-UA` | The player's `Sec-CH-UA`. |
| `X-Warden-Client-Signature-Agent`, `X-Warden-Client-Signature-Input` | Passed on when present (signed agents). |
| `X-Warden-Client-Referer` | The player's `Referer`, optional. |
| `X-Warden-Client-Device` | A stable id for the player's browser: 32 lowercase hex characters, kept by the frontend in a long-lived, HTTP-only cookie. Used for the Shared devices page. |

Forward the values as received. Do not clean them up: a missing `Accept-Language` or an odd
`User-Agent` is the signal.

A call with the key but **no** `X-Warden-Client-IP` is taken as the frontend's own work (a sync, a
scheduled job) and nothing is recorded for it.

```js
// Node, in the frontend's server code. `req` is the player's request to the frontend.
function wardenHeaders(req, deviceId) {
  const pass = (name) => req.headers[name.toLowerCase()] ?? "";
  return {
    "X-Warden-Frontend-Key": process.env.WARDEN_FRONTEND_KEY,
    "X-Warden-Client-IP": req.socket.remoteAddress, // or your proxy's verified client address
    "X-Warden-Client-User-Agent": pass("User-Agent"),
    "X-Warden-Client-Accept-Language": pass("Accept-Language"),
    "X-Warden-Client-Sec-CH-UA": pass("Sec-CH-UA"),
    "X-Warden-Client-Signature-Agent": pass("Signature-Agent"),
    "X-Warden-Client-Signature-Input": pass("Signature-Input"),
    "X-Warden-Client-Device": deviceId,
  };
}

await fetch(`${CTFD}/api/v1/challenges/attempt`, {
  method: "POST",
  headers: { Authorization: `Token ${playerToken}`, "Content-Type": "application/json", ...wardenHeaders(req, deviceId) },
  body: JSON.stringify({ challenge_id, submission }),
});
```

## What changes in Warden

- **Client activity** judges the player's client, not the frontend. An AI agent or a script that
  goes through the frontend is logged as such, with the player's address. Ordinary browsers going
  through the frontend are logged as *through the frontend* (sampled, as before), which keeps the
  request history and its addresses.
- **API token** now means what it says: a call with a player's token that did **not** come
  through the frontend. Behind a frontend, that is a player using their token on their own.
- **Shared devices** uses `X-Warden-Client-Device`. Warden sets no cookie on the frontend's calls.
- **Lockouts, flag sharing and honeypot hits** record the player's address.
- **Browser automation marks** keep working: run the checks in your own pages and post the result
  to `/warden/client-signal` with the player's token, as CTFd's pages do.

## Files: keep links attributable

CTFd's file links carry a signed token (`/files/<path>?token=…`) that names the player and works
for one hour without a session. That is what makes this visible: a player pastes the link into an
assistant, the assistant fetches it itself, under its own `User-Agent`, and the token says whose
link it was. Warden records every download made with a signed link against that player.

A frontend that serves files only to a signed-in browser loses this: the assistant's request is
refused before anyone knows whose it was. Two ways to keep it:

1. **Pass signed links through.** Give players the link CTFd gives you (through your own address),
   and forward `GET /files/<path>?token=…` to CTFd without asking for a session, with the headers
   above. Warden attributes and records it.
2. **Report what you refuse.** If you keep your own links, tell Warden about the requests you turn
   away (next section). If your link is tied to a player, send their id and the request is theirs.

## Report requests CTFd never sees

```
POST /warden/frontend/event
X-Warden-Frontend-Key: <key>
X-Warden-Client-IP, X-Warden-Client-User-Agent, …   (the client's, as above)
Content-Type: application/json

{"path": "/files/brief.zip", "method": "GET", "status": 401, "user_id": 12}
```

| Field | |
| --- | --- |
| `path` | What was asked for. The query string is dropped. |
| `method`, `status` | Optional: the request's method and the status the frontend answered. |
| `user_id` | CTFd's id of the player, when the frontend knows whose request it is. Leave it out otherwise: the request is listed under *No account*, with its address and time. |
| `kind`, `label` | Optional: the frontend's own verdict, `"ai"` or `"automation"`, and a short name for it. Used when Warden finds nothing itself. |

Warden classifies the client from the forwarded headers and records the request only when it is
an AI agent or automation, at most once a minute for the same client, kind and path. Ordinary
browsers are not recorded, so the frontend can report every request it refuses without filling
the log. The answer says what was found:

```json
{"success": true, "recorded": true, "kind": "ai", "label": "ChatGPT agent"}
```

## Limits

- The key lets its holder write events and set the client address Warden records. Keep it on the
  server, send it only to CTFd, and make a new one if it leaks.
- Warden records what the frontend forwards. A frontend that sends its own `User-Agent` or address
  for every player hides them from Warden.
- CTFd's own IP tracking (**Admin → Users → IP addresses**) is separate: it follows CTFd's
  `REVERSE_PROXY` setting and `X-Forwarded-For`.
- Traffic to challenge instances never passes CTFd or the frontend, in any setup.
