# loopin-agent-utils

The shared kit for Loopin agents (PlanBot and the ones to come). It plugs an agent into
[central-loopin-access](https://github.com/loopin-ai/central-loopin-access), so an agent writes almost no access code of its own.

- **Python package** `loopin_agent` (Django): checks every API request, records who did what, publishes the agent's permissions.
- **Frontend kit** (React): shows, hides and locks parts of the screen by what the user may do.

**How access works.** Cognito proves who someone is. The access service decides what they may do: it holds companies, roles,
permissions and approvals. The agent never looks at Cognito or at roles. It forwards the user's token to the service, then
enforces the answer: *held permissions*, plus *requestable* ones the user may ask their company admin for, plus approved
temporary *grants*.

| You want to | You use |
|---|---|
| Declare what an API needs | `@requires(...)`, `@requires_by_method(...)`, `@signed_in`, `@public` |
| Know who is calling | `request.access` (user, company, role, permissions) |
| Record who changed what | `@audited`, `audit.action(...)`, `audit.acting_as(...)` |
| Hide or lock UI | `<Gate>`, `<Can>`, `useGate()`, `usePermissions()`, `<RequestAccess>` |
| Test without the service | `stub_access([...])` |

## Backend setup (once per agent)

1. **Install**, pinned to a tag, in `requirements.txt`:
   `loopin-agent-utils @ git+https://github.com/loopin-ai/loopin-agent-utils.git@<tag>`
2. **Configure** at the bottom of `settings.py`, and put CORS before it in `MIDDLEWARE`:
   ```python
   from loopin_agent.settings import configure
   configure(globals(), permissions='companies.permissions', types_file='../frontend/src/permissions.ts')
   ```
   It adds the app and the access and audit middleware. Set these environment variables:
   `ACCESS_URL` (the service) and `ACCESS_AGENT_KEY` (staff generate it in the service's admin; it also says which agent this is).
   `types_file` is optional, see [Frontend setup](#frontend-setup).
3. **Add the routes** in `urls.py`: `path('api/', include('loopin_agent.urls'))` gives `/api/health/` and `/api/access/`.
4. **List the agent's permissions once**, in the module named in step 2:
   ```python
   from loopin_agent import permission

   ORDERS_VIEW = permission('orders.view', 'View sales orders', 'See the sales orders.')   # code, name, description
   ORDERS_EDIT = permission('orders.edit', 'Edit sales orders')
   ```
   Codes are lowercase words joined by dots. Reusing a code with a different name fails at import.
5. **Tag every view:**
   ```python
   from loopin_agent import public, requires, signed_in

   @requires(ORDERS_VIEW)             # function view: put it above @api_view
   def orders(request): ...

   class OrderDetail(APIView):
       @requires(ORDERS_VIEW)         # class-based view: tag each method (or the class)
       def get(self, request): ...
       @requires(ORDERS_EDIT)
       def patch(self, request): ...

   @signed_in                         # any signed-in user who has this agent
   @public                            # no sign-in at all (health check, webhooks)
   ```
   A function view that serves several methods and needs something different for each takes one tag that lists them
   (put it above `@api_view`). A value is a code, a tuple of codes (all needed), or `signed_in` / `public`; **a method you do not
   list is refused**, and `manage.py check` reports it (`E001`) if the view allows it:
   ```python
   @requires_by_method(GET=ORDERS_VIEW, POST=ORDERS_CREATE)
   @api_view(['GET', 'POST'])
   def orders(request): ...

   @requires_by_method(GET=signed_in, PUT=SETTINGS_EDIT)      # anyone signed in may read, only editors may write
   ```
   Several codes in one `@requires` are all required, and at least one is needed. A method's tag wins over the class's, which wins
   over the function's. An unknown code fails at import, so a typo cannot ship. **A view with no tag is refused** (default deny).
6. **Map the answer onto the agent's own models**, in the agent's code. The kit only sets `request.access` (`user`, `company`,
   `role`, `permissions`, `requestable`, `grants`, `is_company_admin`). An agent with its own company and user rows (PlanBot:
   find the `Company` by `request.access.company['slug']`) does that in a DRF authentication class. A plain middleware would run too early.
7. **On every deploy** run `python manage.py check`, `migrate` (creates the audit table) and `python manage.py publish_permissions`.

## Frontend setup

The frontend kit only decorates the UI. The backend refuses what the user may not do, whatever is on screen. The answer lives in
React state, never in localStorage or a cookie.

1. **Install** (React 18+ is a peer dependency): `npm i git+https://github.com/loopin-ai/loopin-agent-utils.git#<tag>`.
   It is TypeScript source, compiled by the agent's own Vite and checked by its own `tsc`.
2. **Generate the typed codes:** `python manage.py generate_permission_types` writes the file named by `types_file`
   (or `--output path`; with neither it prints):
   ```ts
   export const PERMISSIONS = { ORDERS_EDIT: 'orders.edit', ... } as const   // a typo now fails to compile
   ```
   **Commit it.** The frontend is deployed from what is in git. With `types_file` set, `manage.py check` fails with
   `loopin_agent.E002` when the file is missing or no longer matches the catalogue (line endings are ignored), so a deploy with a stale
   file stops. If the frontend is in another repo, leave `types_file` unset and run the command with `--output`.
3. **Wrap the app.** `load` is yours: fetch `GET /api/access/` the way the app already calls its API, with the user's token.
   ```tsx
   import { AccessProvider, Can, Gate, RequestAccess, useGate, usePermissions } from 'loopin-agent-utils/frontend'

   <AccessProvider load={() => apiGet<AccessAnswer>('/access/')} dashboardUrl="https://app.loopinai.co" agent="planbot">
     <Can permission={PERMISSIONS.DAY_CLOSE}                       // or an array: all are needed
          fallback={<RequestAccess permission={PERMISSIONS.DAY_CLOSE} />}>
       <CloseDayButton />
     </Can>
   </AccessProvider>

   const { can, grant, requestUrl, answer, loading, error, refresh } = usePermissions()
   ```

| | |
|---|---|
| `can(code)` | true if the user holds the permission **or has a temporary grant** for it |
| `grant(code)` | `{id, expires_at, uses_left}` for the access label (see `describeGrant`), else `null` |
| `requestUrl(code)` | `<dashboardUrl>/requests/new?agent=<agent>&permission=<code>`, or `null` if the user cannot ask for it |
| `<RequestAccess permission>` | a link to that page (new tab); extra props such as `className` go to the `<a>` |
| `<Can>` | renders nothing until the first answer arrives, so a locked button never flashes |
| `denied(body)` | for the JSON body of a failed call: `{permission, requestUrl}` if it is a `permission_denied` refusal (`requestUrl` is `null` if the user cannot ask), else `null`. Use it for a message with a link |
| `describeGrant(grant)` | `Temporary access · 3 uses left · until 6:00 pm` |

**`<Gate permission>`** is the ready-made way to draw one button. Allowed: the button as it is. Temporary grant: the button as it is, and hovering or
tabbing to it shows how much access is left (*Temporary access · 3 uses left · until 6:00 pm*). Locked but requestable: the button stays in its own place, dimmed and unclickable, and hovering or tabbing to it
opens a popover with the reason and a *Request access* link (new tab). Otherwise nothing. The popover floats, so nothing in the layout
moves, and it is drawn on the page (under the action, or over it when there is no room below), so a dialog or table
that scrolls does not clip it; it closes when anything scrolls. It needs `react-dom`. The kit does the behaviour; pass `popoverClassName` and `linkClassName` for the look, and `message`, `linkText` or
`align` (`start`, `center`, `end`) to change the text or the side.

**`useGate(code)`** returns everything one button or page needs, with no styling, so each agent draws it in its own look:
`state` is `loading`, `allowed`, `grant` (works through a temporary grant), `requestable` (show it locked, with a link to ask) or `denied`
(nothing to offer); plus `grant`, `grantLabel` (the text above, only in the `grant` state) and `requestUrl` (only in `requestable`).

It asks again when the tab regains focus (at most every 5 seconds), so a user who asked for access in the dashboard sees the approval
on return, and when the earliest grant runs out, so the screen locks. If loading fails, `error` is set and the last answer is kept.

## Adding a feature (the everyday routine)

1. **Backend:** add `permission('orders.export', 'Export sales orders')`, then tag the new view `@requires(ORDERS_EXPORT)`.
2. **Regenerate** the frontend codes: `python manage.py generate_permission_types`, and commit the file.
3. **Frontend:** wrap the new button in `<Gate permission={PERMISSIONS.ORDERS_EXPORT}>` (or `<Can ... fallback={<RequestAccess .../>}>`); gate a new page's route and menu entry with `useGate`.
4. **Deploy the backend first.** `publish_permissions` makes the code appear in the service, where staff add it to roles as *held* or *requestable*.
   Until a role lists it, only company admins (who hold every permission) have it. A company admin then adds it to their roles in the
   dashboard (app.loopinai.co, Management), as *held* or *requestable*; predefined roles are changed by Loopin staff in the service's admin.

## Hiding single fields of a response

`@requires` decides who may call a view. When one broad endpoint serves everyone but a few fields (costs, prices) are for some
people only, give those fields their own permission and gate them where the response is built, rather than writing a second endpoint:

```python
from loopin_agent import FieldPermissionsMixin, restrict_fields

class SKUSerializer(FieldPermissionsMixin, serializers.ModelSerializer):      # the mixin goes first
    field_permissions = {'standardCost': COSTING_VIEW, 'listPrice': COSTING_VIEW}

SKUSerializer(qs, many=True, context={'request': request}).data           # the request is required

restrict_fields(data, request, {'price': COSTING_VIEW})                   # a dict or a list of dicts, not a serializer
```

- A field is shown to a person who holds the permission, or has an approved temporary grant for it. Reading a field does not spend the grant.
  `holds(request, code)` is that same check as a plain yes/no, for a flag or a branch in a view. It never spends a grant:
  for an action, use `spend(request, code)` (see Temporary access).
  A code checked only that way is declared `permission(..., in_code=True)`, so `W001` does not report it unused.
- For a person without it the field is **not there**: left out of what is returned, and silently ignored in what is sent (no 403).
- **Without `context={'request': request}` every gated field is dropped**, so a call that forgot it hides data rather than leaking it.
- A code not in the catalogue fails at import (the mixin) or on first use (`restrict_fields`). `restrict_fields` copies the data and only looks at top-level keys.
- Gate what is *derived* from a hidden field too (a total, a margin), and the other routes to the same data (reports, assistant, exports): the kit cannot see those.
- In the frontend a missing field is `undefined`; show nothing for it, not `0`.

## Features and settings: what a company has

A **permission** is what a person may do; a **feature** is what their company has (deflashing, OEE, SAP sync), the same for
everyone in it; a **setting** is a choice the company makes (which planner it uses). Loopin staff set each company's
features and settings in the access service's admin: a **plan** lists features, and each company can switch single
ones on or off. Declare them in `permissions.py`, before the permissions that belong to them:

```python
DEFLASHING = feature('deflashing', 'Deflashing')
OEE = feature('oee', 'OEE and plan adherence', requires=[DEFLASHING])   # what it needs comes first
PLANNER = setting('planner', 'Planner', choices=['standard', 'talbros'], default='standard')
CLOSE_DEFLASHING = permission('close.deflashing', 'Fill in deflashing', feature=DEFLASHING)
```

- A feature is **in effect** only when it is on and everything it `requires` is too. A permission with `feature=` is held by
  nobody in a company where that feature is not in effect; roles keep it, so it comes back when the feature does.
- **Routes:** `@requires_feature(OEE)` above the permission tag: refused with 403 `{"code": "feature_off", "feature": ...}`.
- **Fields:** `field_features = {'platenLengthMm': MOULD_FIT}` on a `FieldPermissionsMixin` serializer, like `field_permissions`.
- **Logic:** `has_feature(DEFLASHING)` and `setting_value(PLANNER)` answer for the company of the request being served,
  anywhere in the code it runs. Business rules read these, never a person's permissions. Outside a request (a background job
  started by one) they raise `LookupError`: run the job inside `using_features(features, settings)`, with the values the
  starting request had (`request.access.features`, `request.access.settings`).
- `publish_permissions` sends features and settings too, and each new feature starts in **no** plan: add it to the plans
  before deploying code that reads it. An agent that declares none publishes exactly as before.
- Typos fail at import. `generate_permission_types` also writes `FEATURES`. Tests: `stub_access(features=[...], settings={...})`.

## Work that is not an API route

The middleware protects the routes under the prefixes and nothing else. Anything that acts for a person elsewhere (an AI assistant's
tool calls, a background job started by a request, a webhook acting as someone) must check permissions itself, or it becomes a way
to do what the user could not do by hand. Keep a table from each action to the permission it needs and test it
against `request.access.permissions` (PlanBot: `ACTION_PERMISSION` in `integrations/assistant.py`).

## Setting up an agent, end to end

| Where | What |
|---|---|
| Access service admin (Loopin staff) | create the **Agent** (key, name, the URL people open it at), generate its **API key** (`ACCESS_AGENT_KEY`), add a **CompanyAgent** for each company that uses it |
| Dashboard `src/agents.ts` | add the agent with the **same key**, so its card shows on My Agents |
| The agent's server | set `ACCESS_URL` and `ACCESS_AGENT_KEY`; deploy with `check`, `migrate`, `publish_permissions` |
| Dashboard (company admin) | create users, build roles from the published permissions, approve access requests |

The agent's own `Company.slug` must equal the service's company slug: that is how `request.access.company` is matched to the agent's data.

## How a request is checked

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as Agent (with the kit)
    participant S as access service

    B->>A: API call, Authorization: Bearer token
    Note over A: the view's tag says what it needs (untagged: refused)
    A->>S: GET /api/v1/access, the token + X-Agent-Key (unless remembered for this token)
    S-->>A: user, company, role, permissions, requestable, grants, expires_at
    Note over A: sets request.access, lets the request through only if every needed permission is held or granted
    A-->>B: the view's response, or a refusal
```

- **Cache:** the answer is kept in Django's cache for the shorter of 60 seconds and its `expires_at` (token expiry, or an earlier
  grant expiry). In memory per process unless `CACHES` says otherwise (use Redis to share it). Refusals are never kept.
- **Timeouts:** connect 2 s, read 3 s. A failed connection is retried once, a slow answer is not. Every "unavailable" is logged.
- **Refusals** are JSON `{"error": "<message>", "code": "<code>"}`:

| Status | Code | When |
|---|---|---|
| 401 | `invalid_token` | no Bearer token, or the service says it is not valid |
| 403 | the service's code (`no_role`, `user_inactive`, ...) | the service refuses this user for this agent |
| 403 | `permission_denied` (plus `permission`, `requestable`) | the user lacks a needed permission and has no grant; `requestable` says whether they may ask |
| 403 | `permission_not_declared` | the view has no tag |
| 503 | `access_unavailable` | the service is unreachable, failing, not set up, or rejected this agent's key |

## Temporary access (requests and grants)

A role can list permissions its holders do not have but may ask their company admin for (*requestable*). The user asks in the
dashboard, an admin approves for a time window and a number of uses (default one use, 8 hours), and the user then holds a **grant**.
A grant is not in `permissions`. The middleware spends it:

1. A view needs a permission the user lacks, but `access.grants` has it: the middleware calls the service's `POST /access/consume`,
   which spends one use atomically. If the view needs several permissions, grants are spent only when they cover **every** missing
   one (all or none), and all are given back if one cannot be spent.
2. If the response is then 400 or higher (the action failed), it calls `POST /access/release` to give the use back. A 2xx or 3xx keeps it spent.
3. Neither call is retried, because a repeat could spend or give back twice, so a lost call fails safe. If the service cannot be reached,
   the request is refused with 503. A failed release is logged and never changes the response.

A permission an action needs only sometimes cannot be on the route (every call would need it). The view checks it with
`spend(request, code)` where it decides the action needs it: True when the role holds it, or after spending one use of a grant
for it, which is given back like the middleware's if the response is an error; False otherwise. Call it once per action.

Grants are spent on **any** HTTP method, so grant write permissions, not reads. Only the response status counts: work that fails
later in a background thread has already used the grant.

## Audit log: who did what

Recorded in the agent's own database (`loopin_agent.AuditEvent`; `migrate` creates the table): the user (id, username, company, role),
the request (method, route, the permissions the view needed, address, and a `request_id` shared by everything one request did),
the target (type, id, label), and `changes` or `details`.

```python
from loopin_agent import audit, audited

@audited                              # every create, update and delete of this model, as {field: [old, new]}
class Product(models.Model): ...      # `@audited(exclude=['notes'])` leaves fields out

audit.action('quote.approved', quote, note='ok by finance')   # a named action that is not a plain change

with audit.acting_as('whatsapp:+91...', 'prabhat'):           # work with no signed-in user, such as a webhook
    ...
```

- **When:** only during a signed-in user's write request (POST, PUT, PATCH, DELETE) or inside `acting_as`. Reads, public views and
  background work are not recorded. A write that went through (status below 400) and produced no model event and no `audit.action`
  gets one generic `request` event with the method and route.
- **Many-to-many fields** of an audited model are recorded as an update: `{field: {added: [ids]}}`.
- **Left out of `changes`:** `auto_now` fields, fields whose name has `password`, `token`, `secret` or `api_key`, and anything in `exclude`.
  Long text is cut at 500 characters and JSON over 500 characters becomes a short note, but a change is still noticed (values are compared
  whole, as the database holds them, so `"40"` set on a field holding `40.00` is not a change). Put `exclude` on big JSON blobs.
  Request bodies are never stored.
- **Same transaction:** the event is written with the change, so a rolled-back request leaves none. If writing an event fails, the
  error is logged and the request is not affected.
- **Not recorded:** `QuerySet.update` and `bulk_create` (they send no signals: use `audit.action`), refused requests, and writes by code
  with no user context, including a background thread. `QuerySet.delete` is recorded row by row, and so are audited rows removed by a cascade.

## Checks, tests and publishing

- **`python manage.py check`** (run it in the deploy):
  `E001` a route under the protected prefixes has no tag; `E002` the frontend constants file is missing or stale (only with `types_file`);
  `W001` a catalogue entry no route (`@requires`) and no serializer field (`field_permissions`) uses, and not declared `in_code=True`.
- **`python manage.py publish_permissions`** sends the catalogue to the service: new codes are created, names updated, returning
  codes reactivated, and codes no longer listed are **disabled** (never deleted). It prints what changed and exits non-zero on failure,
  so a deploy stops when the catalogue cannot be published.
- **Tests:** `with stub_access(['orders.view']):` (from `loopin_agent.access.testing`, also a decorator) makes every request come from
  a user holding exactly those permissions, with no service. Options: `refusal=AccessRefused(403, 'no_role', '...')` makes the service
  refuse; `requestable=[...]` and `grants=[...]` set requestable codes and temporary grants (spending one always works).

## Claude skill (a Claude Code plugin)

This repo is also a Claude Code **plugin marketplace** (`loopin-ai`) with one plugin, `loopin`, whose skill `agent-kit` teaches Claude how to use
this kit properly: the access model, the rules that matter and why, the everyday workflow for adding an endpoint, page or button, setting
up a new agent or adopting the kit in an existing one, deploy order, tests, and a troubleshooting guide.

**Install it** (once per person, in Claude Code):
```
/plugin marketplace add loopin-ai/loopin-agent-utils
/plugin install loopin@loopin-ai
```
or in one step: `/plugin install loopin --marketplace loopin-ai/loopin-agent-utils`. From a shell: `claude plugin marketplace add loopin-ai/loopin-agent-utils`
then `claude plugin install loopin@loopin-ai`. Claude then uses the skill by itself whenever the work touches permissions or access in an agent;
you can also run it by name as `/loopin:agent-kit`.

- **Private repository:** the clone uses the person's own git credentials, with no prompts. For GitHub, `gh auth login` then `gh auth setup-git` is enough.
- **A whole agent repo:** run `claude plugin marketplace add loopin-ai/loopin-agent-utils --scope project` in it once and commit the `.claude/settings.json` it writes,
  so everyone who opens the repo is offered the marketplace. Each person still runs the install.
- **Updates:** people get a new skill only when the plugin's `version` changes. They run `/plugin marketplace update loopin-ai`, or turn on
  *Enable auto-update* for the marketplace under **Marketplaces** in `/plugin`.

The plugin lives in `plugins/loopin/` (`.claude-plugin/plugin.json`, `skills/agent-kit/SKILL.md` and its `references/`); the marketplace file is
`.claude-plugin/marketplace.json`. When you change how the kit works, change the skill in the same commit, and check both with
`claude plugin validate .`.

## Versions and releasing

Agents use the kit by **git tag**, never by branch. Keep `pyproject.toml`, `package.json` and `plugins/loopin/.claude-plugin/plugin.json` at the same version (the plugin's version is what makes the skill reach people), commit, then
`git tag vX.Y.Z && git push origin main vX.Y.Z`. Never move a tag that agents may be pinned to; fix forward with a new one.
To move an agent: change the pin in `requirements.txt` and the tag in `package.json`, refresh `package-lock.json` (check its `resolved`
hash points at the new tag's commit), `npm ci`, typecheck. Details are in the skill's `references/releasing.md`.

## Good to know

- A changed role, approval or disabled user can take up to a minute to reach an agent (the cache). The tab-focus refresh in the
  frontend covers the usual "I just asked, now it is approved" case.
- Company admins create users, roles (which permissions are held or requestable) and approvals in the dashboard, with no Loopin staff
  needed. Only the predefined roles are changed by staff in the service's admin. Company admins hold every permission and are never given a role.
- The agent key is a secret: keep it in the environment, never in git.
