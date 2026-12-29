# Log in with your own sign-in service

Someone who runs several apps can log in to VibeSynergy with a sign-in service of their own
(OpenID Connect), as an extra way next to the password, the login link and passkeys. Off by
default: an install without such a service sees no change.

## What you see

- **Login page**: one extra button under the existing ways, "Log in with {name}". The page never
  waits for the service. When it does not answer, only that button fails, and says so.
- **Settings → Account**: "Log in with {name}", with Connect or Disconnect. Both ask for the
  VibeSynergy password. After the service answers, the page shows the name it gave and connects
  only after a yes. A mail tells the account's address, as for a passkey.
- On another address of the portal than the canonical one the buttons are greyed, with the
  reason: the service sends the browser back to the canonical address only.

## Decisions

- **Who it is**: the issuer and the subject together, nothing else. Never a name or an e-mail
  address. Nobody is connected or created by signing in; an unknown subject gets a message.
- **One connection per account**, and one account per subject; the database guards both.
- **Always another way in**: connecting needs a password on the account, and the other ways stay.
- **The second step**: a sign-in that the service calls strong replaces it, like a passkey. Which
  `acr` values mean that is part of the set-up (`--strong`); by default none does. After any
  other sign-in the second step is asked as usual.
- **How long**: at most an hour on one answer of the service. VibeSynergy then asks the service
  again (a refresh). A no ends the session. When the service cannot be reached, the session stays
  closed until it can. When the question may have arrived but the answer was lost, it is not
  asked again: a renewal token works once, and a second use can look like theft. The person then
  signs in again.
- **Sign-out at the service** ends the sessions that came through it (back-channel logout).
  Sessions from the other ways go on. Connected AI apps keep their own access.
- **Ended is ended**: disconnecting, switching off and a sign-out at the service also stop a
  sign-in that is on its way or waits for its second step. The same sign-out message once
  more (the same `jti`) leaves a later sign-in alone; a new message always counts. What came
  first is judged by the clock of this computer, never by those of the service.
- **A slow service costs nobody else**: questions to it have a total time limit, after which the
  connection is cut, and threads of their own. The other ways in never ask it anything.
- **What someone may do** is decided by VibeSynergy, not by the service.
- **Setting it up** is a command on the machine (`vibesynergy sign-in-service`), not a screen:
  it decides who can get in, and the secret goes straight into the encrypted store.
- `password-reset --reset-mfa` also disconnects the service: it is a full way in.

## Checks on every answer

Authorization code with PKCE (`S256`), a new `state` and `nonce` each time, bound to the browser
by a short-lived cookie and used once. A maintained library (PyJWT) checks the signature, `iss`,
`aud`, `exp` and `iat`. Connecting uses `prompt=login`, must come back in the same session, and
`auth_time` must be of that moment. The yes counts only for the name the page showed. Every
address of the service must be on the issuer's own origin, over https; redirects are not followed.

## What the service must do

- The code flow with PKCE (`S256`), HTTP Basic for the client secret, the scopes `openid profile`,
  and a new sign-in for `prompt=login` with `max_age=0`.
- ID tokens signed with RS256, ES256 or EdDSA, for this client alone, with `sub`, `iat`, `exp`,
  the `nonce` and `auth_time`.
- It is reached directly, never through a proxy: the client secret goes nowhere else.
- Refusals as in RFC 6749, 5.2: `400` with `invalid_grant` when a sign-in is over, and an error
  about the client or the question only when the token in it was not used.
- A refresh token, and a new ID token with every refresh. A new refresh token replaces the old
  one; without a new one the old one goes on.
- Sign-out messages of the type `logout+jwt` with `jti` and `sid` or `sub`. A repeat of a message
  keeps its `jti`, and a message is good for 30 days at most. An answer 503 means: send it again
  later. A `sid` stays the same through a refresh. Later sign-ins from the same session at the
  service may share it: a message ends what came before it, never a sign-in after it.
