from .access.catalogue import Public, SignedIn, catalogue
from .audit import audit

permission = catalogue.add
requires = catalogue.requires
public = Public()
signed_in = SignedIn()
audited = audit.audited

__all__ = ['permission', 'requires', 'public', 'signed_in', 'audit', 'audited']
