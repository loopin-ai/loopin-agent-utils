"""An agent's permissions, features and settings, and the rules that say what each view needs."""
import re


class Rule:
    """What a view needs. Used as a decorator, it tags the view with itself; the middleware does the checking.
    Put it above @api_view."""

    public = False  # True: no sign-in at all
    codes = ()      # the permissions needed, all of them
    METHODS = ('GET', 'POST', 'PUT', 'PATCH', 'DELETE')

    def __call__(self, view):
        """Tag a view: a function, a class, or a method of a class-based view."""
        view.loopin_rule = self
        return view

    def resolve(self, method):
        """The rule for one HTTP method (in capitals). Most rules are the same for every method."""
        return self

    @staticmethod
    def of(view_func, method, tag='loopin_rule'):
        """The rule that applies to a request, or None if the view is untagged (or, for a rule that differs by method,
        has none for this method). Django hands over only the resolved view function, so look where a tag can sit: the
        method of a class-based view (or the viewset action), else the class, else the function itself (which is also
        where a tag above @api_view lands)."""
        cls = getattr(view_func, 'cls', None)
        candidates = [view_func]
        if cls is not None:
            action = method.lower()
            if action == 'head' and not hasattr(cls, 'head'):
                action = 'get'  # Django answers HEAD with the view's `get`
            action = (getattr(view_func, 'actions', None) or {}).get(action, action)
            candidates = [getattr(cls, action, None), cls, view_func]
        for candidate in candidates:
            rule = getattr(candidate, tag, None)
            if rule is not None:
                return rule.resolve(method.upper())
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


class RequiresFeatures(Rule):
    """Needs every one of these features in effect for the user's company, else 403 `feature_off`. It goes with the
    view's permission tag (@requires, @signed_in), not instead of it. Made by `requires_feature`."""

    def __init__(self, keys):
        if not keys:
            raise ValueError('requires_feature needs at least one feature key')
        self.features = keys

    def __call__(self, view):
        view.loopin_features = self
        return view


class ByMethod(Rule):
    """A view that needs a different rule for each HTTP method, such as GET to read and POST to create. A method that is
    not listed is refused. Made by `requires_by_method`."""

    def __init__(self, rules):
        self.rules = rules  # method in capitals -> Rule

    def resolve(self, method):
        if method == 'HEAD' and 'HEAD' not in self.rules:
            method = 'GET'  # Django answers HEAD with the view's `get`
        return self.rules.get(method)


class PermissionCatalogue:
    """Each agent lists its permissions once, in its own permissions.py, with `add_permission`, and the features and
    settings a company may have with `add_feature` and `add_setting`."""

    CODE = re.compile(r'^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$')
    KEY = re.compile(r'^[a-z][a-z0-9_]*$')

    def __init__(self):
        self.permissions = {}  # code -> (name, description, key of the feature it belongs to or None)
        self.in_code = set()   # codes checked inside a view or serializer, not on a route (see W001)
        self.features = {}     # key -> (name, description, keys of the features it requires)
        self.settings = {}     # key -> (name, description, choices, default)

    def add_permission(self, code, name, description='', in_code=False, feature=None):
        """Register a permission and return its code, for use in @requires. `in_code=True` says it is checked
        with `holds()` inside a view rather than on a route, so the W001 check does not report it unused.
        `feature`: it belongs to that feature, and nobody holds it in a company where the feature is off."""
        if not self.CODE.match(code):
            raise ValueError(f'"{code}" is not a valid permission code, like orders.edit')
        if feature is not None and feature not in self.features:
            raise ValueError(f'Not a registered feature: {feature}')
        if self.permissions.setdefault(code, (name, description, feature)) != (name, description, feature):
            raise ValueError(f'"{code}" is already registered with a different name, description or feature')
        if in_code:
            self.in_code.add(code)
        return code

    def add_feature(self, key, name, description='', requires=()):
        """Register a feature a company may have or not, and return its key. It is in effect only with every feature
        it `requires`, which must be registered before it (so none can need itself)."""
        if not self.KEY.match(key):
            raise ValueError(f'"{key}" is not a valid feature key, like deflashing_planning')
        if unknown := sorted(set(requires) - self.features.keys()):
            raise ValueError(f'Not a registered feature: {", ".join(unknown)}')
        if self.features.setdefault(key, (name, description, tuple(requires))) != (name, description, tuple(requires)):
            raise ValueError(f'"{key}" is already registered differently')
        return key

    def add_setting(self, key, name, choices, default, description=''):
        """Register a choice each company makes, such as which planner it uses, and return its key. A company that
        has not made it gets `default`."""
        if not self.KEY.match(key) or default not in choices:
            raise ValueError(f'"{key}" needs a key like planner, and a default that is one of its choices')
        if self.settings.setdefault(key, (name, description, tuple(choices), default)) != (name, description, tuple(choices), default):
            raise ValueError(f'"{key}" is already registered differently')
        return key

    def requires_feature(self, *keys):
        """A tag for a view that needs all of these features (as well as its permission tag). An unknown key fails at
        import, so a typo cannot ship."""
        if unknown := sorted(set(keys) - self.features.keys()):
            raise ValueError(f'Not a registered feature: {", ".join(unknown)}')
        return RequiresFeatures(keys)

    def requires(self, *codes):
        """A rule needing all of these permissions. An unknown code fails at import, so a typo cannot ship."""
        unknown = [code for code in codes if code not in self.permissions]
        if unknown:
            raise ValueError(f'Not in the permission catalogue: {", ".join(unknown)}')
        return Requires(codes)

    def requires_by_method(self, **methods):
        """One tag for a function view that serves several HTTP methods and needs something different for each:
        `@requires_by_method(GET=ORDERS_VIEW, POST=ORDERS_CREATE)`. A value is a permission code, a tuple of codes (all
        needed), or `signed_in` / `public`. A method that is not listed is refused. Put it above @api_view."""
        if not methods:
            raise ValueError('requires_by_method needs at least one method, like GET=ORDERS_VIEW')
        rules = {}
        for method, need in methods.items():
            if method not in Rule.METHODS:
                raise ValueError(f'"{method}" is not one of {", ".join(Rule.METHODS)} (in capitals)')
            if isinstance(need, ByMethod):
                raise ValueError(f'{method} cannot itself be a requires_by_method')
            rules[method] = need if isinstance(need, Rule) else self.requires(*([need] if isinstance(need, str) else need))
        return ByMethod(rules)

    def typescript(self):
        """The codes as TypeScript constants, for the agent's frontend. Two codes that would get the same
        constant name (`a_b.c` and `a.b_c`) raise ValueError."""
        names = {}
        for code in sorted(self.permissions):
            name = code.replace('.', '_').upper()
            if name in names:
                raise ValueError(f'"{names[name]}" and "{code}" would both be called {name}. Rename one.')
            names[name] = code
        features = ['', 'export const FEATURES = {', *(f"  {key.upper()}: '{key}'," for key in sorted(self.features)),
                    '} as const', '', 'export type FeatureKey = (typeof FEATURES)[keyof typeof FEATURES]'] if self.features else []
        return '\n'.join(['// Generated by `manage.py generate_permission_types`. Do not edit.',
                          'export const PERMISSIONS = {', *(f"  {name}: '{code}'," for name, code in names.items()), '} as const', '',
                          'export type PermissionCode = (typeof PERMISSIONS)[keyof typeof PERMISSIONS]', *features, ''])


catalogue = PermissionCatalogue()
