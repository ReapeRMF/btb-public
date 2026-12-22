"""bcrypt for the test stubs on every supported Python.

Python 3.13 removed the `crypt` module, so the stubs use the `bcrypt` package.
When it is not installed, try `crypt`. When neither exists, AVAILABLE is False
and the test file skips cleanly. Only the tests use this; the role itself calls
the htpasswd binary.
"""
try:
    import bcrypt as _bcrypt
except ImportError:  # pragma: no cover
    _bcrypt = None

if _bcrypt is None:
    import warnings

    warnings.filterwarnings("ignore", category=DeprecationWarning)
    try:
        import crypt as _crypt
    except ImportError:  # pragma: no cover
        _crypt = None
else:
    _crypt = None

AVAILABLE = _bcrypt is not None or _crypt is not None


def hash_password(password, cost):
    data = password.encode()
    if _bcrypt is not None:
        return _bcrypt.hashpw(data, _bcrypt.gensalt(rounds=cost)).decode()
    return _crypt.crypt(password, _crypt.mksalt(_crypt.METHOD_BLOWFISH, rounds=2**cost))


def verify_password(password, hashed):
    if not hashed.startswith("$2"):
        return False
    if _bcrypt is not None:
        try:
            return _bcrypt.checkpw(password.encode(), hashed.encode())
        except ValueError:
            return False
    return _crypt.crypt(password, hashed) == hashed
