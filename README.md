# loopin-agent-utils

Common code for Loopin agents (PlanBot and the ones to come). It plugs an agent into
[central-loopin-access](https://github.com/loopin-ai/central-loopin-access), which says who a person is and
what they may do, so an agent writes almost no access code of its own. Python package: `loopin_agent`.

Built so far: the **access** part. Deployment tooling and a frontend kit are planned.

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
    S-->>A: user, company, role, permissions, expires_at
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
| 403 | `permission_denied` (plus `permission`) | the user lacks a permission the view needs |
| 403 | `permission_not_declared` | the view has no tag |
| 503 | `access_unavailable` | the service is unreachable, failing, not set up, or rejected this agent's key |

The middleware also sets `request.access` (user, company, role, `permissions`, `is_company_admin`) for views.

## Checks and tests

- `python manage.py check` fails with `loopin_agent.E001` for any route under the prefixes without a tag, and
  warns (`W001`) about catalogue entries nothing uses. Run it in the deploy.
- In an agent's tests, `with stub_access(['orders.view']):` (from `loopin_agent.access.testing`; it also works as
  a decorator) makes every request come from a user holding exactly those permissions, with no service needed.
  `refusal=AccessRefused(403, 'no_role', '...')` makes the service refuse instead.

## Publishing

`publish_permissions` sends the catalogue to the service, which creates new codes, updates names, reactivates
returning codes and **disables** codes no longer listed (never deletes). It prints what changed and exits non-zero
on failure, so a deploy stops when the catalogue cannot be published.

## Limits

Answers are cached for up to a minute, so a changed role or a disabled user takes up to that long to show. Roles are made by staff in the service's admin.
