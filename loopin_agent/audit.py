"""Records which signed-in user did what, for the models an agent marks with `@audited` and for the
actions it names with `audit.action`.

Recording is on only while there is someone to blame: a signed-in user's write request (POST, PUT, PATCH,
DELETE), or a block run with `audit.acting_as(...)`. Events are written in the same transaction as the change.
`QuerySet.update` and `bulk_create` send no signals, so they are not recorded; use `audit.action` for those.
(`QuerySet.delete` is recorded, row by row.)
A failure to record is logged and never fails the request.
"""
import json
import logging
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.fields.files import FieldFile
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save

from .access.catalogue import Rule

logger = logging.getLogger(__name__)

WRITE_METHODS = ('POST', 'PUT', 'PATCH', 'DELETE')


class AuditContext:
    """The work in progress: the request, if any, and who is behind it."""

    def __init__(self, request=None, actor=None, explicit=False, request_id=None):
        self.request = request
        self.explicit = explicit  # set by acting_as: record whatever the method
        self.request_id = request_id or uuid.uuid4()
        self.recorded = False
        self._actor = actor

    @property
    def actor(self):
        """Who is acting, or None. The access service's answer for a signed-in user."""
        if self._actor:
            return self._actor
        access = getattr(self.request, 'access', None)
        if access is None:
            return None
        return {'actor_id': str(access.user.get('id', '')), 'actor_username': access.user.get('username', ''),
                'company_id': str(access.company.get('id', '')), 'company_slug': access.company.get('slug', ''),
                'role': (access.role or {}).get('name') or ''}

    @property
    def active(self):
        return self.actor is not None and (self.explicit or self.request.method in WRITE_METHODS)

    @property
    def where(self):
        """The request's method, route, permissions and address (empty outside a request)."""
        request = self.request
        if request is None:
            return {'method': '', 'route': '', 'permissions': [], 'ip_address': None}
        match = request.resolver_match
        rule = Rule.of(match.func, request.method) if match else None
        return {'method': request.method, 'route': ((match.route if match else '') or request.path)[:255],
                'permissions': list(rule.codes) if rule else [],
                # Cloudflare passes the client address in this header.
                'ip_address': request.META.get('HTTP_CF_CONNECTING_IP') or request.META.get('REMOTE_ADDR') or None}


class AuditLogger:
    """Records changes to the models marked `@audited`. `connect` is called once, at startup."""

    # Never logged, by field name.
    secret_words = ('password', 'token', 'secret', 'api_key')
    # Longest text, or JSON, stored for one value.
    max_value = 500

    def __init__(self):
        self.models = {}  # model class -> field names left out
        self._context = ContextVar('loopin_audit_context', default=None)

    def audited(self, cls=None, *, exclude=()):
        """Mark a model so every create, update and delete of it is recorded. Fields set automatically
        (`auto_now`) and fields named like a secret are left out; `exclude` names more."""
        def mark(model):
            self.models[model] = set(exclude)
            return model
        return mark(cls) if cls is not None else mark

    @contextmanager
    def serving(self, request):
        """Attribute what happens inside the block to this request's user."""
        token = self._context.set(AuditContext(request))
        try:
            yield
        finally:
            self._context.reset(token)

    @contextmanager
    def acting_as(self, actor, company=''):
        """Attribute what happens inside the block to `actor` (a name such as 'whatsapp:+91...') and the
        company slug `company`, for work with no signed-in user, such as a webhook."""
        outer = self._context.get()
        context = AuditContext(request=outer.request if outer else None, explicit=True,
                               request_id=outer.request_id if outer else None,
                               actor={'actor_id': '', 'actor_username': actor, 'company_id': '',
                                      'company_slug': company, 'role': ''})
        token = self._context.set(context)
        try:
            yield
        finally:
            self._context.reset(token)

    def action(self, name, target=None, **details):
        """Record something the user did that is not a plain change, such as approving a quote."""
        self._write(name, target, details=details)

    def finish(self, response):
        """After a request: a write that went through and was not otherwise recorded gets one generic event."""
        context = self._context.get()
        if context and context.active and not context.recorded and response.status_code < 400:
            self._write('request')

    def connect(self):
        for model in self.models:
            uid = f'loopin-audit-{model._meta.label_lower}'
            pre_save.connect(self._remember_before, sender=model, dispatch_uid=f'{uid}-pre', weak=False)
            post_save.connect(self._saved, sender=model, dispatch_uid=f'{uid}-save', weak=False)
            post_delete.connect(self._deleted, sender=model, dispatch_uid=f'{uid}-delete', weak=False)
            for field in model._meta.many_to_many:
                m2m_changed.connect(self._links_changed, sender=field.remote_field.through,
                                    dispatch_uid=f'{uid}-{field.name}', weak=False)

    def snapshot(self, instance):
        left_out = self.models.get(type(instance), set())
        return {f.attname: self._value(f, getattr(instance, f.attname)) for f in instance._meta.concrete_fields
                if not f.primary_key and not getattr(f, 'auto_now', False) and not getattr(f, 'auto_now_add', False)
                and f.name not in left_out and not any(word in f.name.lower() for word in self.secret_words)}

    @staticmethod
    def _value(field, value):
        """The value as the database will hold it, so "40" assigned to a decimal field that holds 40.00
        does not look like a change."""
        if isinstance(value, FieldFile):
            return value.name
        try:
            return field.to_python(value)
        except ValidationError:
            return value

    def _clip(self, value):
        """What is stored for a value: long text is cut, and JSON that is too long becomes a short note."""
        if isinstance(value, str) and len(value) > self.max_value:
            return value[:self.max_value] + '...'
        if isinstance(value, (dict, list)):
            size = len(json.dumps(value, default=str))
            if size > self.max_value:
                return f'<{size} characters of JSON, not recorded>'
        return value

    @staticmethod
    def _label(instance):
        try:
            return str(instance)[:255]
        except Exception:  # str() may touch a related row that is already deleted
            return f'{instance._meta.model_name} {instance.pk}'

    def _write(self, action, target=None, changes=None, details=None):
        context = self._context.get()
        if context is None or not context.active:
            return
        from .models import AuditEvent
        try:
            with transaction.atomic():  # a failure here must not poison the request's own transaction
                AuditEvent.objects.create(
                    request_id=context.request_id, **context.actor, **context.where, action=action[:64],
                    target_type=target._meta.model_name if target is not None else '',
                    target_id=str(target.pk) if target is not None else '',
                    target_label=self._label(target) if target is not None else '',
                    changes=changes or {}, details=details or {})
            context.recorded = True
        except Exception:
            logger.exception('Could not record the audit event "%s"', action)

    def _active(self):
        context = self._context.get()
        return context is not None and context.active

    # Signal handlers

    def _remember_before(self, sender, instance, raw=False, **kwargs):
        if raw or not self._active():
            return
        stored = None if instance._state.adding else sender._base_manager.filter(pk=instance.pk).first()
        instance._audit_before = self.snapshot(stored) if stored else None

    def _saved(self, sender, instance, created, raw=False, **kwargs):
        if raw or not self._active():
            return
        after = self.snapshot(instance)
        if created:
            self._write('created', instance, {name: self._clip(value) for name, value in after.items()})
            return
        before = getattr(instance, '_audit_before', None) or {}
        changes = {name: [self._clip(before.get(name)), self._clip(value)]
                   for name, value in after.items() if before.get(name) != value}
        if changes:
            self._write('updated', instance, changes)

    def _deleted(self, sender, instance, **kwargs):
        if self._active():
            self._write('deleted', instance, {name: self._clip(value) for name, value in self.snapshot(instance).items()})

    def _links_changed(self, sender, instance, action, reverse, pk_set, **kwargs):
        """A many-to-many of an audited model changed: recorded as an update of that model."""
        if reverse or type(instance) not in self.models or action not in ('pre_clear', 'post_add', 'post_remove'):
            return
        if not self._active():
            return
        field = next(f for f in type(instance)._meta.many_to_many if f.remote_field.through is sender)
        if action == 'pre_clear':
            key, pks = 'removed', list(getattr(instance, field.name).values_list('pk', flat=True))
        else:
            key, pks = ('added' if action == 'post_add' else 'removed'), list(pk_set)
        if pks:
            self._write('updated', instance, {field.name: {key: sorted(str(pk) for pk in pks)}})


audit = AuditLogger()


class AuditMiddleware:
    """Tells the audit logger which request is being served, and records the writes nothing else described."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with audit.serving(request):
            response = self.get_response(request)
            audit.finish(response)
        return response
