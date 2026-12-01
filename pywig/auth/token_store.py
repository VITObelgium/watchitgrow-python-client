import hashlib
import json
from pathlib import Path


_SYSTEM_KEYRINGS = {
    'keyring.backends.Windows',
    'keyring.backends.macOS',
    'keyring.backends.SecretService',
    'keyring.backends.kwallet',
    'keyring.backends.libsecret',
}


def _system_keyring():
    import keyring
    from keyring.backends.chainer import ChainerBackend

    active = keyring.get_keyring()
    backends = active.backends if isinstance(active, ChainerBackend) else (active,)
    for backend in backends:
        if type(backend).__module__ in _SYSTEM_KEYRINGS:
            return backend
    raise RuntimeError('No supported OS keyring is available for saving the WatchItGrow session')


class TokenStore:
    _service = 'pywig'

    def __init__(self, token_url, client_id):
        try:
            from filelock import FileLock

            self._keyring = _system_keyring()
        except ImportError as exc:
            raise RuntimeError('Install pywig[session] to save WatchItGrow sessions') from exc

        identity = json.dumps([token_url, client_id])
        self._key = hashlib.sha256(identity.encode()).hexdigest()
        lock_dir = Path.home() / '.pywig' / 'locks'
        lock_dir.mkdir(parents=True, exist_ok=True)
        self.lock = FileLock(lock_dir / f'{self._key}.lock', timeout=60)

    def read(self):
        return self._keyring.get_password(self._service, self._key)

    def write(self, refresh_token):
        self._keyring.set_password(self._service, self._key, refresh_token)

    def delete(self):
        if self.read() is not None:
            self._keyring.delete_password(self._service, self._key)
