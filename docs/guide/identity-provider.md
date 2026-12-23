# Use an identity provider as a first layer

::: tip TL;DR
Your host app already signs people in with Entra ID (or Okta, Keycloak, any
OIDC provider) before they reach Graph Lagoon. Hand the roles that sign-in
returned to Graph Lagoon, and an admin can grant permissions to them.

- **Use it when** Graph Lagoon is mounted in your own FastAPI app and that app
  sits behind an identity provider whose roles or groups should decide who
  does what.
- **Not needed when** you deploy as a [Databricks App](./databricks-apps.md)
  and your Entra groups are provisioned into the workspace (SCIM). They already
  work as [Databricks groups](./permissions.md#databricks-groups).
- **Optional by design:** without this layer nothing changes. Groups keep
  working through emails and Databricks groups.
:::

## How it fits

```
browser ──► identity provider (Entra ID)   layer 1: who may enter, which roles
        ──► your host app                  validates the IdP token, keeps a session
              └─ graphlagoon (mounted)     your user_provider returns
                                           ExternalIdentity(email, claims, idp_email)
```

- **The e-mail stays the identity.** It owns explorations, matches superusers
  and receives shares. When Graph Lagoon queries Databricks as the user (U2M),
  this is the Databricks login's e-mail.
- **Claims only add group memberships.** A group member of type *IdP claim*,
  `roles:graph.analyst`, matches anyone whose sign-in carried that role.
- **Nothing travels in a header.** Your app validated the IdP token, and the
  provider runs in the same process. A header would only add a way to forge
  the roles.

## 1. Define the roles in the identity provider

**Entra ID (recommended: app roles).**

1. *App registrations* → your app → **App roles** → *Create app role*. For
   example, display name *Graph analyst*, value `Graph.Analyst`, allowed member
   types *Users/Groups*. Repeat for each role you need (`Graph.Admin`, …).
2. *Enterprise applications* → the same app → **Users and groups** → assign
   Entra groups (or people) to each role.
3. Assigned roles appear in the id_token's `roles` claim, with no extra token
   configuration.

Prefer app roles to the `groups` claim:

| | `roles` (app roles) | `groups` |
|---|---|---|
| Value in the token | The role's value, e.g. `Graph.Analyst` | Group object ids (GUIDs) |
| Size | Only this app's roles | Every group of the user; cut off past 200 (*overage*), and then the groups silently go missing |
| Who maintains it | Whoever owns the app registration | Whoever owns the directory |

If you still want groups: *Token configuration* → *Add groups claim*, and use
`groups:<object id>` members.

**Other providers** (Okta, Keycloak, Auth0): any claim that carries a list of
strings works. Pick the one your provider uses for roles (`roles`,
`groups`, `realm_access.roles` flattened by your app, …).

## 2. Hand the claims to Graph Lagoon

In the host app, read what your sign-in stored and return an
[`ExternalIdentity`](./python-api.md#claims-from-an-identity-provider-externalidentity):

```python
from fastapi import FastAPI, Request
from graphlagoon import ExternalIdentity, create_mountable_app

def user_provider(request: Request):
    email = databricks_session_email(request)    # who queries the data (U2M)
    entra = read_entra_session(request)           # validated by your app at login
    if entra is None:
        return email                              # no first layer: as before
    return ExternalIdentity(
        email=email,
        claims={"roles": entra["roles"], "groups": entra.get("groups", [])},
        idp_email=entra["email"],
    )

app = FastAPI()
app.mount("/graphlagoon", create_mountable_app(user_provider=user_provider))
```

- **`idp_email`** lets Graph Lagoon check that the IdP's session and the
  Databricks login are the **same person**. They are two separate sign-ins, and
  on a shared browser they can belong to two people. A mismatch is refused with
  `401 IDENTITY_MISMATCH`.
- **Keep the session short.** Claims are a snapshot from sign-in: a role
  removed in Entra stops counting when your app's session ends.
- **`AuthMiddleware` is required.** `create_mountable_app` installs it. If your
  host turns it off (`install_auth_middleware=False`), install it yourself;
  without it an `ExternalIdentity` answers `500 AUTH_MISCONFIGURED` instead of
  silently ignoring the claims.
- Claims are lowercased and stored as `claim:value`, at most 500 per request.

## 3. Map the roles to groups

As a superuser: **Admin → Groups & permissions → New group** (or *Edit*).

1. Name it, e.g. `analysts`.
2. Member type **IdP claim**, value `roles:graph.analyst`, then *Add*. The
   value is `claim:value`, matched exactly and case-insensitively. A value
   without the `claim:` prefix is refused.
3. Save, then give the group a rule in *Permissions*. For example, set
   `context.create` to *restricted* and allow `analysts`.

A group may mix member types: emails, Databricks groups and IdP claims.
Someone belongs to it through any of them. See [Groups & Permissions](./permissions.md)
for modes and rules.

## 4. Check it

**Admin → Groups & permissions → Inspector**, then enter an e-mail. The report
shows:

- **IdP claims** and where they came from: *on this request* (you inspecting
  yourself), *persisted, 2 h ago*, or *expired, not counted*;
- each group the person belongs to, *via idp:roles:graph.analyst*;
- every permission with the rule that decided it.

## 5. Decide the settings

| Variable | Default | Change it when |
|---|---|---|
| `GRAPH_LAGOON_AUTH_IDP_EMAIL_MUST_MATCH` | `true` | The IdP's e-mail legitimately differs from the Databricks one (UPN ≠ mail, guest accounts). Only then set `false`, and make sure your provider links the two sessions some other way. |
| `GRAPH_LAGOON_AUTH_IDP_CLAIMS_MAX_AGE_SECONDS` | `28800` (8 h) | Agent tokens or the inspector need a person's roles while that person isn't using the app. Their last-seen claims count this long, then count as none. |

**Where to put deny rules.** When a person's claims expire, an *allow* through
a claim stops matching, which is safe. So does a *deny*, which is not. Put
rules that must always hold (contractors may not run agents, for example) on
**email** or **Databricks group** members. Use IdP claims for *allow*.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `401 IDENTITY_MISMATCH` | The IdP's session and the Databricks login are different people, or the e-mails differ in more than case. | Sign out of both and sign in again. If the e-mails legitimately differ, see `GRAPH_LAGOON_AUTH_IDP_EMAIL_MUST_MATCH`. |
| `500 AUTH_MISCONFIGURED` | The provider returns `ExternalIdentity` but `AuthMiddleware` isn't installed. | Use `create_mountable_app` defaults, or add `AuthMiddleware` to your app. |
| The inspector shows *IdP claims: none* | The person hasn't used the app since claims were introduced, or the provider returns a bare e-mail. | Have them open the app once, then check that your provider returns `ExternalIdentity`. |
| The person has the role in Entra but the group doesn't match | The value in the group differs from the token (`roles:graph.analyst` vs `roles:graph-analyst`), or you used a group's display name where the token carries its object id. | Compare with the claims the inspector shows, character for character. |
| Their agent token gets 403 but the browser works | Their claims expired (`*expired, not counted*`). | They open the app once, or raise `GRAPH_LAGOON_AUTH_IDP_CLAIMS_MAX_AGE_SECONDS`. |
