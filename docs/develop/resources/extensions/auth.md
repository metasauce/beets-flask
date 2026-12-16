# Auth extension

The auth extension provides authentication with external services for beets
plugins that need it. Some plugins only work after the user has authenticated
with a service (e.g. Tidal, Plex or Discogs), which normally means running a
command like `beet tidal --auth` or `beet plexupdate --auth`, or answering the
Discogs plugin's OAuth prompt, on the command line. The auth extension exposes
the same flows through the `/auth` API endpoints, so authentication can happen
in the browser from the beets-flask web UI.

## How it works

Authentication is a two-step browser flow. The provider's flow state model
selects the flow type:

- `PkceData` (`pkce`) — OAuth PKCE flow (RFC 7636): the user logs in, the
  service redirects back with an authorization code, and the caller passes that
  redirect URL to the completion step.
- `OAuth1Data` (`oauth1`) — OAuth1 flow: the provider fetches a
  request token, the user authorizes it on the service page and receives a
  verifier code, and the caller passes that code to the completion step.
- `PinData` (`pin`) — PIN flow: the provider creates a pending login and the
  completion step polls the service until the user approves access.

Providers implement both steps with their Pydantic flow state model:

1. `start_authentication()` returns the flow state and the URL the user must
   visit. The caller stores the state server-side and hands the client only an
   opaque `flow_id` and the flow type.
2. `complete_authentication()` advances the flow. For `pkce` and `oauth1`
   flows the caller also passes the redirect URL or verifier code; for a `pin`
   flow it returns `False` while the login is still pending. Once credentials
   are saved it returns `True`, and the caller deletes the stored flow state.

Each provider subclasses `AuthExtension[PkceData]`, `AuthExtension[OAuth1Data]`
or `AuthExtension[PinData]` and sets `flow_state_type` to its model. The API
serializes the state with `model_dump()` and validates it back with
`model_validate()`. The extension itself does not persist any state; the
provider is responsible for persisting the token once the flow is complete.

## Adding a provider

Providers live in `beets_flask/extensions/providers/`. A provider subclasses
one of the auth extension types and implements `name`, `flow_state_type`,
`is_enabled()`, `is_authenticated()`, `start_authentication()` and
`complete_authentication()`, then registers in the `AUTH_EXTENSIONS` list in
`beets_flask/extensions/providers/__init__.py`.

For examples, see `beets_flask/extensions/providers/tidal.py` (PKCE flow,
reusing the OAuth session of beets' tidal plugin),
`beets_flask/extensions/providers/plexupdate.py` (PIN flow, reusing the session
of beets' plexupdate plugin) and `beets_flask/extensions/providers/discogs.py`
(OAuth1 flow, using the same Discogs client settings as beets' discogs plugin).

The PKCE and OAuth1 flow states are sensitive and single-use: the code
verifier or request token secret must never reach the client, and a completed
or expired `flow_id` cannot be replayed.
