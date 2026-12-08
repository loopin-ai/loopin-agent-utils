# Troubleshooting

Find the symptom, then the cause. Almost every case is one of: the wrong tag, a stale generated file, the service
not set up for this agent, or the one-minute cache.

## From `manage.py check`
| Message | Cause and fix |
|---|---|
| `loopin_agent.E001 GET /api/x declares no permission` | A route under the prefixes has no tag for that method. Add `@requires(...)`, `@signed_in`, `@public` or `@requires_by_method(...)`. For a function view that serves several methods, list every method. |
| `loopin_agent.E002 ... is missing / out of date` | The frontend constants file does not match the catalogue. Run `python manage.py generate_permission_types` and commit it. |
| `E002` with a name clash | Two codes make the same constant name (`a_b.c` and `a.b_c`). Rename one. |
| `loopin_agent.W001 No route or serializer field uses these permissions` | A catalogue entry is unused. Tag a route with it, gate a field with it, or remove it (removing disables it in the service on the next publish). If a view checks it with `holds()`, declare it `permission(..., in_code=True)`. |

## From the API
| Response | Meaning |
|---|---|
| 403 `permission_not_declared` | The view reached the middleware untagged (or the tag is on the wrong layer: for a function view it goes above `@api_view`). |
| 403 `permission_denied` + `requestable: true` | The user lacks it but may ask; the frontend should show the *Request access* link. |
| 403 `permission_denied` + `requestable: false` | Their role does not include it and cannot request it. A company admin must change the role (or staff, for a predefined role). |
| 403 `no_role` / `user_inactive` / other service code | The service refuses this user for this agent: no role in this agent, disabled, or the company lacks the agent. Fix in the dashboard, not in the agent. |
| 401 `invalid_token` | No Bearer token, an expired token, or the service rejected it. The frontend must send the token; check `AccessProvider`'s `load`. |
| 503 `access_unavailable` | The service is unreachable, failing, or `ACCESS_URL` / `ACCESS_AGENT_KEY` are not set, or the key was rejected (regenerated or wrong agent). Check the logs for the line the kit writes. |
| Company "not set up on this server yet" | The service's company slug has no `Company` in the agent with the same slug. |

## Behaviour that looks like a bug but is not
- **"I changed the role / approved it and nothing changed."** The answer is cached up to 60 seconds. The frontend
  refreshes on tab focus. Wait a minute or switch tabs back.
- **A grant "disappeared".** Its window passed or its uses ran out; or the request failed with 400+ and the use was
  given back (then it still exists). Check the request in the dashboard.
- **A company admin sees everything unlocked and has no role.** Correct: admins hold every permission and are never
  given a role.
- **`can()` is true but the button is not locked.** `can` includes grants. Use `Gate`/`useGate` for locking.
- **A new permission does not appear in the dashboard matrix.** `publish_permissions` has not run against that service,
  or it ran with another agent's key.
- **Permission removed from the catalogue still in roles.** It was disabled, not deleted; it grants nothing now.
- **Audit event missing.** Only signed-in writes (POST/PUT/PATCH/DELETE) are recorded; `QuerySet.update` and
  `bulk_create` send no signals, so use `audit.action(...)`; reads and background threads are not recorded.
- **`generate_permission_types` prints instead of writing.** `types_file` is not set in `configure(...)` and no
  `--output` was given.

## Frontend
- **The page flashes or shows nothing at first.** Intended: `Gate` and `Can` render nothing until the first answer, so a
  locked button never flashes. Show a spinner in `AccessGate`.
- **Locked button popover is cut off.** Pass `align="end"` near the right edge, or check for `overflow: hidden` on
  an ancestor.
- **Type error after regenerating.** A permission was renamed or removed; fix each use.
- **Build fails to fetch the kit.** The lockfile records the git URL; the build environment needs read access to the
  kit repository (a token or deploy key if it is private).

## Useful commands
```
python manage.py check
python manage.py generate_permission_types
python manage.py publish_permissions
curl -H "Authorization: Bearer <token>" $API/api/access/     # what the agent thinks this user may do
```
