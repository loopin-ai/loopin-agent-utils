# Adding the kit to an agent (new or existing)

Contents: what must exist in the service and dashboard · backend steps · frontend steps · adopting the kit in an agent that
already has its own users and roles · go-live checklist.

## 1. What must exist outside the agent first

These live in other repos and are done by people with access; check with the user that they are done (or do them with
the user), because the agent cannot work without them.

1. **In the access service's Django admin** (Loopin staff):
   - an **Agent** with the key you will use everywhere (`planbot`), a name, a description and the **URL where people
     open it**;
   - **generate its API key** (shown once; only a hash is stored) - this becomes `ACCESS_AGENT_KEY`;
   - a **CompanyAgent** row for each company that uses it (the company's slug must equal the agent's own `Company.slug`).
2. **In the dashboard** (`loopin-app`, `src/agents.ts`): an entry with the **same `key`**, so the agent's card appears
   on "My Agents". A person can open only the agents the service lists for them; the rest show as locked.
3. **Roles and users** are made in the dashboard by each company's admin (Management → Users, Agents → roles and the
   permission matrix). Permissions only appear there after `publish_permissions` has run.

## 2. Backend steps

Follow `backend.md` "Setup", in this order:
1. Add the dependency pinned to a tag.
2. Create `permissions.py` (the catalogue). Start by listing the *capabilities* of the agent, not its endpoints; see the
   sizing advice below.
3. `configure(globals(), permissions=..., types_file=...)` at the bottom of `settings.py`; CORS before it.
4. `path('api/', include('loopin_agent.urls'))` in `urls.py`.
5. Tag **every** route under `/api/` (`manage.py check` lists the ones you missed as `E001`).
6. Write the authentication class that maps `request.access` onto the agent's company (and set it in
   `REST_FRAMEWORK`), and make public endpoints `AllowAny`.
7. Gate non-HTTP paths (assistant tools, jobs) with an explicit permission table.
8. Decorate models that should be in the audit log with `@audited`.
9. Add `stub_access`-based test fixtures; run `migrate`.
10. Set `ACCESS_URL` and `ACCESS_AGENT_KEY` in the server environment (never in git), then deploy with
    `check` → `migrate` → `publish_permissions`.

### Sizing the catalogue

Aim for the smallest set a company admin can reason about when building roles. A good permission is something a
role might plausibly have or lack on its own. For a typical agent that is: a `view` and an `edit` per area
(`customers.view`, `customers.edit`), an extra permission only for the dangerous or sensitive operations
(`catalogue.delete`, `day.close`, `day.revert`), `settings.edit`, `reports.view`, `assistant.use`. Merge things a role
would never separate (all the edits a sales order allows are one `orders.edit`). If the agent has switched-off screens,
give them a single code (`enquiries.manage`) so they can be turned on later without re-planning.

Write the **name** for a company admin ("Close the day", not "POST /day/close"), and use the description for the
consequence ("Report the day and re-plan every open order").

## 3. Frontend steps

Follow `frontend.md`: install pinned; `generate_permission_types` and commit the file; wrap the signed-in app in
`AccessProvider`; add the agent's `Gated` wrapper; gate routes with `Needs` and give menu items a `permission`; gate
buttons with `Gated`; handle refused calls with `denied`. Run the typecheck.

## 4. Adopting the kit in an agent that already has its own users, roles or Cognito checks

Do it as one deliberate migration, not piecemeal:
1. Inventory every place the agent decides what a user may do (decorators, role checks, group checks, `is_staff`,
   per-company flags, frontend `if (user.role === ...)`). Each becomes a permission, or disappears.
2. Map old roles to permissions in a table and agree it with the user. The roles themselves are *not* built in the
   agent any more: they become roles in the service (the user or staff creates them).
3. Remove the old machinery once the new one works: Cognito group/role code, local `Membership`/role tables,
   login middleware, and write routes that no screen uses (an unused write route is an unguarded hole).
   Ask before deleting code that is only *possibly* dead.
4. If there is no existing production data to preserve, say so and skip data migration; if there is, plan how people
   are created in the service (the service/dashboard creates users and invites them through Cognito).
5. Keep the company mapping by slug; make sure each company's slug matches the service.

## 5. Go-live checklist

- [ ] Agent, key and CompanyAgent exist in the service; the dashboard `agents.ts` has the same key.
- [ ] `ACCESS_URL` and `ACCESS_AGENT_KEY` set on the server; they are not in git.
- [ ] `check` passes (no E001/E002), `migrate` and `publish_permissions` ran in the deploy.
- [ ] At least one company admin can sign in, open the agent and use everything (admins hold every permission).
- [ ] A test user with a narrow role is refused where expected (403 `permission_denied`) and sees locked buttons with a
      working *Request access* link; approving in the dashboard unlocks it on returning to the tab.
- [ ] The frontend's `AccessGate` shows a readable message when the user has no role in the agent.
- [ ] Frontend deployed after the backend.
