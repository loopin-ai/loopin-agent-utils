---
name: agent-kit
description: How to use loopin-agent-utils, the shared kit that plugs a Loopin agent (PlanBot and the ones to come) into the central access service so it knows who may do what. Use whenever you work in a Loopin agent repo or touch what a user may do - adding or changing an API endpoint, view, page, button, menu item or permission; creating a new agent or adding the kit to an existing one; `configure()` and loopin_agent in settings; `@requires`, `@requires_by_method`, `@signed_in`, `@public`, `@audited`, `request.access`; `permissions.py`; `generate_permission_types`, `publish_permissions`, `manage.py check` errors E001/E002/W001; `permissions.ts`; `AccessProvider`, `Gate`, `Can`, `useGate`, `usePermissions`; `stub_access` tests; roles, requestable permissions, grants, access requests; 401/403/503 from the access layer; releasing a kit version. Use it even if the user never says "kit": if a change decides who can call an endpoint or see a control in an agent, this applies.
---

# Loopin agent kit

`loopin-agent-utils` is two packages in one repo: a Django app (`loopin_agent`) and a React kit
(`loopin-agent-utils/frontend`). Together they make an agent enforce what the **access service**
(`central-loopin-access`, access.loopinai.co) says a person may do. An agent writes almost no access code
of its own; most of the work is *declaring what each thing needs*.

## The model in one minute

- **Cognito proves who someone is. The access service decides what they may do.** It holds companies,
  agents, permissions, roles, users and access requests. The agent never reads Cognito groups or roles.
- On every API call the kit's middleware forwards the user's Bearer token (plus the agent's key) to the
  service, gets the answer, puts it on `request.access`, and lets the call through only if the view's
  declared permissions are held. The answer is cached up to 60 seconds.
- The answer has three kinds of permission, and keeping them apart avoids most mistakes:
  - **held** (`permissions`): what the user's role gives them;
  - **requestable**: not held, but their role lets them ask their company admin for it;
  - **grants**: an admin approved a requestable one for a time window and a number of uses. A grant is
    *not* in `permissions`; the middleware spends one use when the view runs, and gives it back if the
    response is 400 or higher.
- **Company admins hold every permission and are never given a role.** So a role never needs to list
  anything "for admins", and an admin never appears as a role holder.
- **Default deny.** A view with no tag is refused (`permission_not_declared`), and `manage.py check`
  fails (`E001`). Forgetting a tag is therefore loud, never a silent hole.
- The frontend only *decorates* (hide, lock, link to ask). The backend is the enforcement. Never treat a
  hidden button as protection, and never gate backend behaviour on something the frontend sends.

## Rules that matter (and why)

1. **Every route under `/api/` gets exactly one tag**: `@requires(...)`, `@requires_by_method(...)`,
   `@signed_in` or `@public`. Why: the middleware is default-deny; the tag is how a route says what it needs.
2. **Declare codes once, in the agent's `permissions.py`, and import the constants.** Never write the
   string `'orders.edit'` in a view. Why: `@requires` fails at import on an unknown code, so a typo cannot
   ship - but only if you pass the constant.
3. **After changing the catalogue, run `generate_permission_types` and commit `permissions.ts`.** Why: the
   frontend deploys from git, and `check` fails with `E002` when the file is stale, which stops a bad deploy.
4. **Deploy the backend first** (it runs `publish_permissions`), then the frontend. Why: a code the service
   has never heard of cannot be put in a role, so the frontend would lock a button nobody can unlock.
5. **Reads and writes are different permissions.** Grants are spent on *any* HTTP method, so offer write
   permissions as requestable, not reads.
6. **Anything that acts for a user outside an HTTP route must check permissions itself** (the assistant's
   tools, background jobs, webhooks that act as a person). The middleware cannot see them. PlanBot keeps an
   `ACTION_PERMISSION` table for the assistant's confirmed actions. Why: otherwise the assistant becomes a
   way to do what the user could not do by hand.
7. **Map `request.access` onto the agent's own models in an authentication class**, not a middleware (a
   plain middleware runs before DRF and before the kit's). The kit only sets `request.access`.
8. **Keep the access answer in React state only.** Never copy permissions to localStorage or a cookie.
9. **Never commit `ACCESS_AGENT_KEY`.** It is a secret; it lives in the server environment.
10. **Fields only some people may see get their own permission, gated where the response is built** (`FieldPermissionsMixin`
    on the serializer, or `restrict_fields` on a dict), not a second endpoint and not a hidden control in the frontend.
    Why: the frontend hides nothing, the data still arrives. Always pass `context={'request': request}`; gate derived values too.

## Which workflow?

| The task | Read |
|---|---|
| Add a feature: new endpoint, page or button | **Workflow A** below |
| Add the kit to an existing agent, or build a brand-new agent | `references/new-agent.md` |
| Backend details: decorators, `request.access`, audit, errors, tests | `references/backend.md` |
| Frontend details: provider, `Gate`, `useGate`, routes, menu, errors | `references/frontend.md` |
| Something is refused, stale or failing | `references/troubleshooting.md` |
| Release a kit version, or move an agent to a new one | `references/releasing.md` |

PlanBot is the reference implementation. When unsure how something should look, copy it:
`backend/companies/permissions.py`, `backend/companies/authentication.py`, `backend/config/settings.py`
(bottom), `backend/integrations/assistant.py` (`ACTION_PERMISSION`), `frontend/src/app/ProtectedRoute.tsx`,
`frontend/src/components/ui/Gated.tsx`, `frontend/src/app/router.tsx` (`Needs`), `frontend/src/lib/nav.ts`.

## Workflow A - add a feature (the everyday routine)

Do these in order; each step exists because a later one depends on it.

1. **Decide what it needs.** Is it a read or a write? Is an existing permission right, or is this a new
   capability a company admin might want to give to some roles and not others? Prefer one permission per
   *kind of action* a person could be allowed or refused separately (`orders.view`, `orders.create`,
   `orders.edit`), not one per endpoint. If several endpoints are one capability (for example every edit a
   sales order allows), they share one code.
2. **Backend: declare and tag.** In `permissions.py` add
   `ORDERS_EXPORT = permission('orders.export', 'Export sales orders', 'optional description')`. Codes are
   lowercase words joined by dots; the name is what company admins read in the dashboard, so write it for a
   non-programmer. Then tag the view (see `references/backend.md` for function views, class-based views and
   per-method tags):
   ```python
   @requires(ORDERS_EXPORT)          # function view: above @api_view
   @api_view(['GET'])
   def export_orders(request): ...
   ```
   A view that is only a read of data everyone in the agent may see uses `@signed_in`. Use `@public` only for
   health checks and webhooks that carry their own secret.
3. **Check the audit story.** A write that goes through is recorded automatically for `@audited` models. If it
   changes data through `QuerySet.update` or `bulk_create` (no signals), call `audit.action(...)`.
4. **Run the checks** (from the backend, with the agent's virtualenv):
   `python manage.py check` - it must show no `E001`/`E002`. A `W001` means a catalogue entry no route and no
   `field_permissions` uses: wire it up or remove it. A permission checked only with `holds()` or `spend()` inside a
   view is declared `permission(..., in_code=True)`. `holds()` never spends a grant; for an action that needs a code
   only sometimes, `spend(request, code)` spends one use (given back if the response is an error).
5. **Regenerate the frontend codes:** `python manage.py generate_permission_types`, then commit the file
   it wrote (PlanBot: `frontend/src/permissions.ts`). Do not edit it by hand.
6. **Frontend: draw it by what the user may do.** Use the agent's wrapper around `Gate` for a button, and
   route/menu gating for a page (see `references/frontend.md`):
   ```tsx
   <Gated permission={PERMISSIONS.ORDERS_EXPORT}><Button>Export</Button></Gated>
   ```
   Handle a refused call too: the page can be open while a role changes, so show the `denied(body)` message
   with its request link rather than a generic error.
7. **Test.** Backend tests use `stub_access([...])` (no service needed) and should cover: the allowed role
   succeeds, a role without the permission gets 403 `permission_denied`. Run the typecheck on the frontend.
8. **Ship in order:** backend deploy (`check`, `migrate`, `publish_permissions`), then frontend. The new
   permission now exists in the service. A company admin with no role already holds it; for everyone else a
   company admin adds it to a role (held or requestable) in the dashboard, under Management. Predefined roles
   are changed by Loopin staff in the service's admin.

## Pitfalls that have actually happened

- **Tagging the wrong layer.** For function views the tag goes *above* `@api_view`. For class-based views tag
  each method (a method's tag beats the class's, which beats the function's).
- **Forgetting `permission_classes` on a `@public` view.** DRF's `IsAuthenticated` still applies, so
  public views also need `AllowAny` (`@permission_classes([AllowAny])` under `@api_view`, as PlanBot's webhooks do).
- **A stale `permissions.ts`.** `E002` stops the deploy. Regenerate and commit. The command works even when
  the file is missing or stale (it skips the system checks on purpose).
- **Two codes that map to the same constant name** (`a_b.c` and `a.b_c`) fail generation. Rename one.
- **Reusing a code with a different name or description** fails at import. Change the name in one place.
- **Removing a code from the catalogue** *disables* it in the service on the next `publish_permissions`
  (never deletes it), so roles that listed it stop granting it. Do it deliberately.
- **Expecting instant role changes.** A changed role or approval can take up to a minute to reach an agent.
  The frontend refreshes on tab focus to cover "I just asked, now it is approved".
- **Using `can()` for a requestable button.** `can` is true for held permissions *and* grants. To show a
  locked button with a request link, use `Gate`/`useGate`, which knows the difference.
- **Putting company or role logic in the agent.** The agent asks the service. Do not add Cognito group
  checks, role-name checks or per-company allow-lists; add a permission instead.

## When this skill is not enough

If the need is a change *inside the service or the dashboard* (a new permission rule, the role matrix, the
approvals screens), that is a different repo (`central-loopin-access`, `loopin-app`), and the access-service
API contract is documented in the service's README. Do not change the service API without agreeing it with
the user first.
