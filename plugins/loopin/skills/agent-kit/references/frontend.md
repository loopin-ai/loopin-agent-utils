# Frontend reference

Contents: install · generated codes · wrapping the app · `Gate` · `useGate` · `Can` and `RequestAccess` ·
`usePermissions` · gating a page and the menu · handling a refused call · the agent's own wrapper · notes.

The frontend kit only decorates the UI: it hides, locks and links. The backend refuses what a user may not do
whatever is on screen. The access answer lives in React state, never in localStorage or a cookie.

## Install and typed codes

- `package.json`: `"loopin-agent-utils": "github:loopin-ai/loopin-agent-utils#vX.Y.Z"` (React 18+ peer). It is TypeScript
  source compiled by the agent's own Vite and checked by its own `tsc`; there is no build step in the kit.
  Import from `'loopin-agent-utils/frontend'`.
- After installing from git, `package-lock.json` records the resolved commit. Bump the tag in `package.json` *and*
  let npm refresh the lockfile (or edit the `resolved` hash); use `npm ci` in builds.
- `python manage.py generate_permission_types` writes the constants (PlanBot: `frontend/src/permissions.ts`):
  ```ts
  export const PERMISSIONS = { ORDERS_EDIT: 'orders.edit', ... } as const     // a typo now fails to compile
  export type PermissionCode = ...
  ```
  Commit it. Always pass `PERMISSIONS.X`, never a string literal.

## Wrap the app once

Inside the signed-in part of the app (there must be a token before `load` runs):
```tsx
import { AccessProvider, usePermissions, type AccessAnswer } from 'loopin-agent-utils/frontend'

<AccessProvider load={() => apiGet<AccessAnswer>('/access/')} dashboardUrl={appUrl} agent="planbot">
  <AccessGate><App /></AccessGate>     {/* show nothing until the answer arrives; show the error with a retry if it fails */}
</AccessProvider>
```
- `load` is the agent's own function: fetch `GET /api/access/` the way the app calls its API, with the token. The kit
  does not know how to sign requests.
- `dashboardUrl` is where people ask for access (e.g. `https://app.loopinai.co`; PlanBot: `VITE_APP_URL`).
- `agent` is this agent's key in the service (`planbot`); it ends up in the request link.
- The provider asks again when the tab regains focus (at most every 5 s) so an approval shows up on return, and when
  the earliest grant expires so the screen locks. If loading fails, `error` is set and the last answer is kept.
- If `/access/` itself is refused (no role in this agent, the company does not have it, the service is down), the
  user must read why; do not bounce them to sign-in again (that loops between two sites).

## `<Gate permission>` - the default way to draw one action

```tsx
<Gate permission={PERMISSIONS.DAY_CLOSE} popoverClassName="..." linkClassName="...">
  <Button>Close the day</Button>
</Gate>
```
| User's state | What shows |
|---|---|
| holds it | the child, untouched |
| temporary grant | the child as it is; hovering or tabbing to it shows "Temporary access · 3 uses left · until 6:00 pm" |
| may ask for it | the child stays **in its own place**, dimmed and unclickable; hovering or tabbing opens a popover with the reason and a *Request access* link (new tab, so nothing they are doing is lost) |
| cannot get it | nothing |
| loading | nothing (so a locked button never flashes) |

The kit owns the behaviour (disabled fieldset, pointer capture, focus and Escape handling, ARIA), and the popover
floats so the layout never moves; it is drawn on the page (a portal), so a scrolling dialog or table never clips it. The agent owns the look: `popoverClassName`, `linkClassName`; and `message`,
`linkText`, `align` (`start` | `center` | `end`; use `end` near the screen edge).

## `useGate(code)` - when you need to draw it differently

Returns `{ state, grant, grantLabel, requestUrl }`, no styling. `state` is `loading | allowed | grant | requestable | denied`.
Use it for things `Gate` does not fit: a whole page, a menu item, a tab, a card.

## `Can` and `RequestAccess`

```tsx
<Can permission={PERMISSIONS.REPORTS_VIEW} fallback={<RequestAccess permission={PERMISSIONS.REPORTS_VIEW} />}>…</Can>
<Can permission={[A, B]}>…</Can>          {/* an array: all are needed */}
```
`Can` renders nothing until the first answer. `RequestAccess` renders a link only if the user may ask. Prefer `Gate`
for buttons; `Can` is for show/hide of larger blocks.

## `Feature` - what the company has

```tsx
<Feature feature={FEATURES.DEFLASHING}>…</Feature>       {/* an array: all are needed */}
```
Shows nothing until the first answer. `usePermissions().hasFeature(key)` and `.setting(key)` are the same as values. A
route refused because the company lacks the feature answers 403 with `code: 'feature_off'`.

## `usePermissions()`

`{ can(code), hasFeature(key), setting(key), grant(code), requestUrl(code), denied(body), answer, loading, error, refresh }`.
- `can(code)` is true for held permissions **and** grants. It does not tell you whether a locked state should show.
- `requestUrl(code)` is `<dashboardUrl>/requests/new?agent=<agent>&permission=<code>` or `null` if they cannot ask.
- `denied(body)` takes the JSON body of a failed call and returns `{permission, requestUrl}` when it is this kit's
  `permission_denied` refusal (else `null`).
- `describeGrant(grant)` formats a grant for display.

## Gate a page and the menu

PlanBot pattern (`router.tsx`): a `Needs` component around each routed page.
```tsx
function Needs({ permission, children }) {
  const { state, requestUrl } = useGate(permission)
  if (state === 'allowed' || state === 'grant') return <>{children}</>
  return <EmptyState icon={Lock} title="You do not have access to this page"
           hint={requestUrl ? 'Ask your company admin for access.' : 'Your role does not include it.'}
           action={requestUrl && <a href={requestUrl} target="_blank" rel="noopener noreferrer">Request access</a>} />
}
{ path: 'reports', element: <Needs permission={PERMISSIONS.REPORTS_VIEW}><Reports /></Needs> }
```
Menu: give each nav item an optional `permission` (`lib/nav.ts`). The sidebar shows it locked, with a way to ask, when
the user may ask for it, and hides it when they cannot. Without `permission` it is always shown. A page gated only in
the menu is still reachable by URL, so gate the route too.

The server refuses a page's data as well; the gate only keeps people off an empty screen.

## Handle a refused call

The user can have a page open while their role changes, or a grant can run out. Where an action fails:
```tsx
const { denied } = usePermissions()
try { await save() } catch (e) {
  const d = denied(e.body)      // however the agent's http helper exposes the JSON body
  if (d) toast(d.requestUrl ? <>No permission. <a href={d.requestUrl} target="_blank">Ask for access</a></> : 'Your role does not allow this.')
  else toast(e.message)
}
```
After approval, `refresh()` (or just returning to the tab) updates the screen.

## The agent's own wrapper

Keep one small wrapper that passes the agent's styling, and use that everywhere (PlanBot's `components/ui/Gated.tsx`):
```tsx
export function Gated({ permission, children }) {
  return <Gate permission={permission}
      popoverClassName="rounded-lg border border-ink-200 bg-white px-3 py-2 text-[12px] text-ink-600 shadow-lg"
      linkClassName="font-medium text-brand hover:underline">{children}</Gate>
}
```
This keeps the look consistent and means a new agent gets the same behaviour by writing ~10 lines of styling.

## Notes

- Gate the *action* at the smallest sensible element (the button), not the whole toolbar, so the rest stays usable.
- A control that is never allowed for anyone in the agent can be a `Gate` too: users who can neither hold nor request
  it see nothing, which is right.
- Typecheck after regenerating the constants: a removed permission now fails to compile where it was used.
