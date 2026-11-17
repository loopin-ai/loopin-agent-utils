"""An agent's permissions and the rules that say what each view needs."""
import re


class Rule:
    """What a view needs. Used as a decorator, it tags the view with itself; the middleware does the checking.
    Put it above @api_view."""

    public = False  # True: no sign-in at all
    codes = ()      # the permissions needed, all of them

    def __call__(self, view):
        """Tag a view: a function, a class, or a method of a class-based view."""
        view.loopin_rule = self
        return view

    @staticmethod
    def of(view_func, method):
        """The rule that applies to a request, or None if the view is untagged. Django hands over only the
        resolved view function, so look where a tag can sit: the method of a class-based view (or the viewset
        action), else the class, else the function itself (which is also where a tag above @api_view lands)."""
        cls = getattr(view_func, 'cls', None)
        candidates = [view_func]
        if cls is not None:
            method = method.lower()
            if method == 'head' and not hasattr(cls, 'head'):
                method = 'get'  # Django answers HEAD with the view's `get`
            action = (getattr(view_func, 'actions', None) or {}).get(method, method)
            candidates = [getattr(cls, action, None), cls, view_func]
        for candidate in candidates:
            rule = getattr(candidate, 'loopin_rule', None)
            if rule is not None:
                return rule
        return None


class Public(Rule):
    """Needs no sign-in, such as the health check."""
    public = True


class SignedIn(Rule):
    """Needs a signed-in user with access to the agent, and no particular permission."""


class Requires(Rule):
    """Needs a signed-in user holding all of these permissions, at least one (use SignedIn for none)."""

    def __init__(self, codes):
        if not codes:
            raise ValueError('Requires needs at least one permission code; use @signed_in for none')
        self.codes = codes


class PermissionCatalogue:
    """Each agent lists its permissions once, in its own permissions.py, with `add`."""

    CODE = re.compile(r'^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$')

    def __init__(self):
        self.permissions = {}  # code -> (name, description)

    def add(self, code, name, description=''):
        """Register a permission and return its code, for use in @requires."""
        if not self.CODE.match(code):
            raise ValueError(f'"{code}" is not a valid permission code, like orders.edit')
        if self.permissions.setdefault(code, (name, description)) != (name, description):
            raise ValueError(f'"{code}" is already registered with a different name or description')
        return code

    def requires(self, *codes):
        """A rule needing all of these permissions. An unknown code fails at import, so a typo cannot ship."""
        unknown = [code for code in codes if code not in self.permissions]
        if unknown:
            raise ValueError(f'Not in the permission catalogue: {", ".join(unknown)}')
        return Requires(codes)


catalogue = PermissionCatalogue()
