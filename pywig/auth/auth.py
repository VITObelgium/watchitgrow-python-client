import logging
import time
from contextlib import nullcontext

import requests

from oauthlib.oauth2 import LegacyApplicationClient
from requests_oauthlib import OAuth2Session

from pywig.auth.token_store import TokenStore
from pywig.config import Config


class Auth:
    def __init__(self, env: str = 'prod'):
        """
        Initialize the authentication object for WatchItGrow
        :param env: Environment to use (dev, prod). Default is set to prod
        """
        self._config = Config(env).read_config()
        self._client_id = self._config['auth']['client_id']
        self._token_url = self._config['auth']['token_url']
        self.client = LegacyApplicationClient(client_id=self._client_id)
        self._oauth = OAuth2Session(client=self.client)
        self._token = None
        self._token_data = {}
        self._token_store = None
        self._logger = logging.getLogger('auth')

    def authenticate_basic(self, username: str, password: str) -> str:
        """
         Authenticate using a username and password
        :param username: Username to use for the authentication
        :param password: Password of the user to authenticate
        """

        self._logger.debug('Authenticating user %s' % username)

        try:
            token = self._oauth.fetch_token(token_url=self._token_url,
                                           username=username, password=password, client_id=self._client_id)
            self._store_token(token)
        except ValueError as e:
            self._logger.error('Could not authenticate user', exc_info=True)
            raise e

    def authenticate_device(self, cache: bool = False) -> None:
        """Sign in through a browser using Keycloak device authorization.

        Prints the verification URL and user code, then blocks until login is
        completed or the code expires. Device authorization must be enabled
        for the configured Keycloak client. Network errors propagate to callers.
        """
        self._clear_token()
        store = TokenStore(self._token_url, self._client_id) if cache else None
        with store.lock if store is not None else nullcontext():
            token = self._refresh_saved_token(store) if store is not None else None
            if token is None:
                token = self._request_device_token()
            self._store_token(token, store)
        if store is not None and not self._token_data.get('refresh_token'):
            self._logger.warning('WatchItGrow issued no refresh token. This session cannot be saved.')

    def clear_cached_session(self) -> None:
        """Remove the locally saved device session for this client."""
        store = TokenStore(self._token_url, self._client_id)
        with store.lock:
            store.delete()
            if self._token_store is not None:
                self._clear_token()

    def _clear_token(self):
        self._token = None
        self._token_data = {}
        self._token_store = None

    def _request_device_token(self):
        device_url = self._token_url.rsplit('/', 1)[0] + '/auth/device'
        response = requests.post(device_url, data={'client_id': self._client_id}, timeout=30)
        if response.status_code == 400:
            try:
                error = response.json()
            except ValueError:
                error = {}
            if isinstance(error, dict) and error.get('error') == 'unauthorized_client':
                raise requests.HTTPError(
                    f'Device authorization is not allowed for Keycloak client '
                    f'{self._client_id!r}. Enable OAuth 2.0 Device Authorization Grant '
                    f'for this client in Keycloak. '
                    f'Server message: {error.get("error_description", "unauthorized_client")}',
                    response=response,
                )
        response.raise_for_status()
        device = response.json()
        try:
            device_code = device['device_code']
            user_code = device['user_code']
            verification_uri = device['verification_uri']
            expires_in = float(device['expires_in'])
            interval = float(device.get('interval', 5))
            if (not all(isinstance(value, str) and value for value in
                        (device_code, user_code, verification_uri))
                    or not 0 < expires_in < float('inf')
                    or not 0 < interval < float('inf')):
                raise ValueError('Invalid device authorization response')
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError('Invalid device authorization response') from exc

        deadline = time.monotonic() + expires_in
        complete_uri = device.get('verification_uri_complete')
        print(f'Open {complete_uri} to authenticate' if complete_uri else
              f'Open {verification_uri} and enter code: {user_code}', flush=True)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Device authorization expired; start authentication again')
            time.sleep(min(interval, remaining))
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Device authorization expired; start authentication again')
            response = requests.post(self._token_url, data={
                'grant_type': 'urn:ietf:params:oauth:grant-type:device_code',
                'client_id': self._client_id,
                'device_code': device_code,
            }, timeout=min(30, remaining))
            # OAuth polling responses use HTTP 400 for pending authorization.
            if response.status_code == 400:
                error = response.json().get('error')
                if error == 'authorization_pending':
                    continue
                if error == 'slow_down':
                    interval += 5
                    continue
                if error == 'expired_token':
                    raise TimeoutError('Device authorization expired; start authentication again')
                if error == 'access_denied':
                    raise RuntimeError('Device authorization was denied')
            response.raise_for_status()
            return response.json()

    def _store_token(self, token, store=None):
        token = dict(token)
        if not isinstance(token.get('access_token'), str) or not token['access_token']:
            raise ValueError('Token response does not contain an access_token')
        if 'expires_in' in token:
            token['expires_at'] = time.time() + float(token['expires_in'])
        refresh_token = token.get('refresh_token')
        if refresh_token is not None and (not isinstance(refresh_token, str) or not refresh_token.strip()):
            raise ValueError('Token response contains an invalid refresh_token')
        if store is not None and refresh_token:
            store.write(refresh_token)
        self._token_data = token
        self._token = token['access_token']
        self._token_store = store if refresh_token else None

    def _request_refresh(self, refresh_token):
        response = requests.post(self._token_url, data={
            'grant_type': 'refresh_token', 'client_id': self._client_id,
            'refresh_token': refresh_token,
        }, timeout=30)
        response.raise_for_status()
        token = response.json()
        token.setdefault('refresh_token', refresh_token)
        return token

    def _refresh_saved_token(self, store):
        # The caller holds the lock. Another process may have rotated the token.
        refresh_token = store.read()
        if not refresh_token:
            return None
        try:
            return self._request_refresh(refresh_token)
        except requests.HTTPError as exc:
            response = exc.response
            if response is None or response.status_code != 400:
                raise
            try:
                error = response.json()
            except ValueError:
                error = None
            if not isinstance(error, dict) or error.get('error') != 'invalid_grant':
                raise
            store.delete()
            return None

    def get_token(self) -> str:
        expires_at = self._token_data.get('expires_at')
        if expires_at is not None and time.time() >= float(expires_at) - 30:
            store = self._token_store
            with store.lock if store is not None else nullcontext():
                if store is not None:
                    token = self._refresh_saved_token(store)
                else:
                    refresh_token = self._token_data.get('refresh_token')
                    token = self._request_refresh(refresh_token) if refresh_token else None
                if token is None:
                    self._clear_token()
                    raise TimeoutError('Session expired or was removed; authenticate again')
                self._store_token(token, store)
        return self._token
