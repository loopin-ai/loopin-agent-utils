# loopin-agent-utils

Common code for Loopin agents (PlanBot and the ones to come). It plugs an agent into
[central-loopin-access](https://github.com/loopin-ai/central-loopin-access), which says who a person is and
what they may do, so an agent writes almost no access code of its own. Python package: `loopin_agent`.

Built so far: the **access** part and the **audit log**. Deployment tooling and a frontend kit are planned.

## Plugging an agent in

1. **Install it**, pinned to a tag, in the agent's `requirements.txt`:
   `loopin-agent-utils @ git+https://github.com/loopin-ai/loopin-agent-utils.git@v0.1.0`
2. **Call `configure` at the bottom of `settings.py`:**
   ```python
   from loopin_agent.settings import configure
   configure(globals(), permissions='companies.permissions')
   ```
   It adds the app and the middleware (after yours, so put CORS first) and reads `ACCESS_URL` and `ACCESS_AGENT_KEY` from the environment (the key says which agent this is).
3. **Add the health route** in `urls.py`: `path('api/', include('loopin_agent.urls'))` gives `/api/health/`.
4. **List the agent's permissions once**, in the module named above:
   ```python
   from loopin_agent import permission

   ORDERS_VIEW = permission('orders.view', 'View sales orders', 'See the sales orders.')
   ORDERS_EDIT = permission('orders.edit', 'Edit sales orders')
   ```
5. **Tag every view:**
   ```python
   from loopin_agent import public, requires, signed_in

   @requires(ORDERS_VIEW)             # a function view; put it above @api_view
   def orders(request): ...

   class OrderDetail(APIView):
       @requires(ORDERS_VIEW)         # or tag each method of a class-based view
       def get(self, request): ...
       @requires(ORDERS_EDIT)
       def patch(self, request): ...

   @signed_in                         # any signed-in user with access to this agent
   @public                            # no sign-in at all (health, webhooks)
   ```
   `@requires` needs at least one code, and several codes are all required. A tag on a method wins over the class's, which wins over
   the function's. An unknown code fails at import, so a typo cannot ship. A view with no tag is refused.
6. **Map the answer onto the agent's own models, in the agent's own code.** The kit only sets `request.access`
   (user, company, role, `permissions`, `is_company_admin`). An agent that keeps its own company and user
   rows (PlanBot: find the `Company` by `request.access.company['slug']`, make the local user) does it in its
   own DRF authentication class, which runs after the middleware, so `request.access` is there. A plain
   middleware would run too early: the check happens when the view is resolved.
7. **Publish the catalogue on every deploy:** `python manage.py publish_permissions` (it needs the agent's key).

## What the middleware does

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as Agent (with the kit)
    participant S as access service

    B->>A: API call, Authorization: Bearer token
    Note over A: the view's tag says what it needs<br/>(untagged: refused)
    A->>S: GET /api/v1/access, the token + X-Agent-Key<br/>(only if not remembered for this token)
    S-->>A: user, company, role, permissions,<br/>requestable, grants, expires_at
    Note over A: request.access is set,<br/>the request passes only if every needed permission is held
    A-->>B: the view's response, or a refusal
```

- **Default deny:** a view under the protected prefixes with no tag is refused (`permission_not_declared`).
- **Cache:** the service's answer is kept in Django's cache (in memory per process unless `CACHES` says
  otherwise, for example Redis to share it between processes) under a hash of the token, for the shorter of
  60 seconds and the token's expiry. A refusal is never remembered. A failed connection is retried once; a slow
  answer is not (connect timeout 2 s, read timeout 3 s). Every "unavailable" is logged as a warning or error.
- **Refusals** are JSON `{"error": "<message>", "code": "<code>"}`:

| Status | Code | When |
|---|---|---|
| 401 | `invalid_token` | no Bearer token, or the service says it is not valid |
| 403 | the service's code (`no_role`, `user_inactive`, ...) | the service refuses this user for this agent |
| 403 | `permission_denied` (plus `permission` and `requestable`) | the user lacks a permission the view needs and has no grant for it; `requestable` says whether they may ask for it |
| 403 | `permission_not_declared` | the view has no tag |
| 503 | `access_unavailable` | the service is unreachable, failing, not set up, or rejected this agent's key |

The middleware also sets `request.access` (user, company, role, `permissions`, `requestable`, `grants`, `is_company_admin`) for views.

### One-time grants

A role can list permissions its holders do not have but may ask their company admin for (`requestable`). When an admin
approves, the user gets a **grant**: the permission for a time window and a number of uses (default one). A grant is
not in `permissions`; the middleware spends it:

1. The user lacks a permission the view needs, but `access.grants` has it: the middleware calls the service's
   `POST /api/v1/access/consume` (the user's token and the agent's key), which spends one use atomically.
2. If the response is then 400 or higher (the action failed), it calls `POST /api/v1/access/release` to give the use back.
   A 2xx or 3xx keeps it spent. Only the response status counts: work that fails later in a background thread has
   already used the grant.
3. If the view needs several permissions, grants are spent only when they cover every one the user lacks (all or none), and
   all are given back if one cannot be spent. A failed release is logged and never changes the response.
4. Otherwise the 403 says `permission_denied` with `requestable: true|false`, so a UI can show "Request access" (the
   request screen is in the dashboard, which also lets admins approve).

Neither call is retried (a repeat could spend or give back twice, so a lost call fails safe), and after either call
the client forgets its cached answer so the next request sees the new grants. If the service cannot be reached the
request is refused with 503.

## Audit log: who did what

The kit records which signed-in user did what, in the agent's own database (`loopin_agent.AuditEvent`; the
agent's `migrate` creates the table). Each row has the user (id, username, company, role), the request (method,
route, the permissions the view needed, address, and a `request_id` shared by everything one request did), the
target (type, id, label), and `changes` or `details`.

```python
from loopin_agent import audit, audited

@audited                              # every create, update and delete of this model is recorded,
class Product(models.Model): ...      # as {field: [old, new]}; `@audited(exclude=['notes'])` leaves fields out

audit.action('quote.approved', quote, note='ok by finance')   # a named action that is not a plain change

with audit.acting_as('whatsapp:+91...', 'prabhat'):           # work with no signed-in user, such as a webhook
    ...
```

- **When it records:** only during a signed-in user's write request (POST, PUT, PATCH, DELETE) or inside
  `acting_as`. Reads, public views and background work are not recorded.
- **Every write is visible:** a write that went through (status below 400) and produced no model event and no
  `audit.action` gets one generic `request` event with the method and route.
- **Many-to-many fields** of an audited model are recorded as an update: `{field: {added: [ids]}}`.
- **Left out of `changes`:** fields set automatically (`auto_now`), fields whose name has `password`, `token`,
  `secret` or `api_key`, and anything in `exclude`. Long text is cut at 500 characters and JSON over 500 characters
  becomes a short note, but a change is still noticed (values are compared whole, and as the database holds them, so
  `"40"` set on a field holding `40.00` is not a change). Put `exclude` on big JSON blobs. Request bodies are never stored.
- **Same transaction:** an event is written with the change, so a rolled-back request leaves no event. If writing
  an event fails, the error is logged and the request is not affected.
- **Not recorded:** `QuerySet.update` and `bulk_create` (they send no signals; use `audit.action`), refused
  requests, and writes by code with no user context, including a background thread (it starts with none).
  `QuerySet.delete` is recorded, row by row, and so are audited rows removed by a cascade.

## Checks and tests

- `python manage.py check` fails with `loopin_agent.E001` for any route under the prefixes without a tag, and
  warns (`W001`) about catalogue entries nothing uses. Run it in the deploy.
- In an agent's tests, `with stub_access(['orders.view']):` (from `loopin_agent.access.testing`; it also works as
  a decorator) makes every request come from a user holding exactly those permissions, with no service needed.
  `refusal=AccessRefused(403, 'no_role', '...')` makes the service refuse instead. `requestable=[...]` and
  `grants=[...]` (codes) set the user's requestable codes and one-time grants; spending a grant always works and
  giving it back does nothing.

## Publishing

`publish_permissions` sends the catalogue to the service, which creates new codes, updates names, reactivates
returning codes and **disables** codes no longer listed (never deletes). It prints what changed and exits non-zero
on failure, so a deploy stops when the catalogue cannot be published.

## Limits

Answers are cached for up to a minute, so a changed role or a disabled user takes up to that long to show. Roles are made by staff in the service's admin.
