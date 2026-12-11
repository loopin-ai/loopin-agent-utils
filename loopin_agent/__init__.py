from .access.catalogue import Public, SignedIn, catalogue
from .access.fields import (FieldPermissionsMixin, has_feature, holds, restrict_fields, setting_value, spend,
                            using_features)
from .audit import audit

permission = catalogue.add_permission
requires = catalogue.requires
requires_by_method = catalogue.requires_by_method
feature = catalogue.add_feature
setting = catalogue.add_setting
requires_feature = catalogue.requires_feature
public = Public()
signed_in = SignedIn()
audited = audit.audited

__all__ = ['permission', 'requires', 'requires_by_method', 'feature', 'setting', 'requires_feature', 'public', 'signed_in',
           'audit', 'audited', 'FieldPermissionsMixin', 'holds', 'spend', 'restrict_fields', 'has_feature', 'setting_value',
           'using_features']
