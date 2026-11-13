from .access.catalogue import Public, SignedIn, catalogue

permission = catalogue.add
requires = catalogue.requires
public = Public()
signed_in = SignedIn()

__all__ = ['permission', 'requires', 'public', 'signed_in']
