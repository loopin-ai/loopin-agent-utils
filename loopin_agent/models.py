import uuid

from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class AuditEvent(models.Model):
    """One thing a signed-in user did in this agent. Written by `AuditLogger`, never edited.

    The same shape as the access service's AuditEvent, so events can be gathered centrally later.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    # Shared by everything recorded during one request.
    request_id = models.UUIDField()
    # Who, as the access service named them at the time.
    actor_id = models.CharField(max_length=64, blank=True, default='')
    actor_username = models.CharField(max_length=150, blank=True, default='')
    company_id = models.CharField(max_length=64, blank=True, default='')
    company_slug = models.CharField(max_length=64, blank=True, default='')
    role = models.CharField(max_length=255, blank=True, default='')
    # `created`, `updated`, `deleted`, a name given to `audit.action`, or `request` for a write nothing else described.
    action = models.CharField(max_length=64)
    method = models.CharField(max_length=8, blank=True, default='')
    route = models.CharField(max_length=255, blank=True, default='')
    # The permission codes the view required.
    permissions = models.JSONField(default=list, blank=True)
    target_type = models.CharField(max_length=40, blank=True, default='')
    target_id = models.CharField(max_length=64, blank=True, default='')
    # The target's name at that moment.
    target_label = models.CharField(max_length=255, blank=True, default='')
    # Updated: {field: [old, new]}. Created: new values. Deleted: old values. A many-to-many: {field: {added|removed: [ids]}}.
    changes = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    # What `audit.action` was given.
    details = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['company_slug', '-created_at'], name='loopin_audit_company_when'),
            models.Index(fields=['actor_id', '-created_at'], name='loopin_audit_actor_when'),
            models.Index(fields=['target_type', 'target_id'], name='loopin_audit_target'),
        ]

    def __str__(self):
        return f'{self.actor_username or "system"} {self.action} {self.target_type} {self.target_label}'.strip()
