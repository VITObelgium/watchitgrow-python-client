from unittest.mock import Mock

import pytest
import requests

from pywig import Wig
from pywig.auth.auth import Auth


def response(body, status=200):
    result = Mock(status_code=status)
    result.json.return_value = body
    if status >= 400:
        result.raise_for_status.side_effect = requests.HTTPError(str(status))
    return result


@pytest.fixture
def device_flow(monkeypatch):
    clock = [0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr('pywig.auth.auth.time.monotonic', lambda: clock[0])
    monkeypatch.setattr('pywig.auth.auth.time.sleep', sleep)
    post = Mock()
    monkeypatch.setattr('pywig.auth.auth.requests.post', post)
    device = response({'device_code': 'private-device-code', 'user_code': 'ABCD',
                       'verification_uri': 'https://sso.example/device',
                       'expires_in': 60, 'interval': 2})
    return post, device, sleeps


def test_device_login(device_flow, capsys):
    post, device, sleeps = device_flow
    post.side_effect = [device, response({'error': 'authorization_pending'}, 400),
                        response({'error': 'slow_down'}, 400),
                        response({'access_token': 'secret-token'})]
    wig = Wig()
    wig.authenticate_device()
    assert wig._auth.get_token() == 'secret-token'
    assert sleeps == [2, 2, 7]
    assert post.call_args_list[0].args[0].endswith('/openid-connect/auth/device')
    assert post.call_args.kwargs['data'] == {
        'grant_type': 'urn:ietf:params:oauth:grant-type:device_code',
        'client_id': wig._auth._client_id, 'device_code': 'private-device-code'}
    output = capsys.readouterr().out
    assert 'https://sso.example/device' in output and 'ABCD' in output
    assert 'private-device-code' not in output and 'secret-token' not in output


@pytest.mark.parametrize('error,exception', [
    ('access_denied', RuntimeError), ('expired_token', TimeoutError),
    ('invalid_client', requests.HTTPError)])
def test_device_rejected(device_flow, error, exception):
    post, device, _ = device_flow
    post.side_effect = [device, response({'error': error}, 400)]
    auth = Auth()
    with pytest.raises(exception):
        auth.authenticate_device()
    assert auth.get_token() is None


def test_local_expiry(device_flow):
    post, device, sleeps = device_flow
    device.json.return_value['expires_in'] = 3
    post.side_effect = [device, response({'error': 'authorization_pending'}, 400)]
    with pytest.raises(TimeoutError):
        Auth().authenticate_device()
    assert sleeps == [2, 1]
    assert post.call_count == 2


def test_missing_token(device_flow):
    post, device, _ = device_flow
    post.side_effect = [device, response({})]
    with pytest.raises(ValueError, match='access_token'):
        Auth().authenticate_device()


def test_device_flow_disabled(device_flow):
    post, _, sleeps = device_flow
    post.return_value = response({
        'error': 'unauthorized_client',
        'error_description': 'The flow is disabled for the client.',
    }, 400)
    with pytest.raises(requests.HTTPError, match='Enable OAuth 2.0 Device Authorization Grant') as exc:
        Auth().authenticate_device()
    assert exc.value.response.status_code == 400
    assert post.call_count == 1
    assert sleeps == []


def test_network_failure(device_flow):
    post, device, _ = device_flow
    post.side_effect = [device, requests.Timeout()]
    with pytest.raises(requests.Timeout):
        Auth().authenticate_device()


def test_basic_still_works(monkeypatch):
    wig = Wig()
    fetch = Mock(return_value={'access_token': 'basic-token'})
    monkeypatch.setattr(wig._auth._oauth, 'fetch_token', fetch)
    wig.authenticate_basic('user', 'password')
    assert wig._auth.get_token() == 'basic-token'
    assert fetch.call_args.kwargs['username'] == 'user'
    assert fetch.call_args.kwargs['password'] == 'password'


def test_complete_verification_link(device_flow, capsys):
    post, device, _ = device_flow
    device.json.return_value['verification_uri_complete'] = 'https://sso.example/device?code=ABCD'
    post.side_effect = [device, response({'access_token': 'token'})]
    Auth().authenticate_device()
    assert 'https://sso.example/device?code=ABCD' in capsys.readouterr().out


@pytest.fixture
def saved_tokens(monkeypatch, tmp_path):
    entries = {}
    backend = Mock()
    backend.get_password.side_effect = lambda service, key: entries.get((service, key))
    backend.set_password.side_effect = lambda service, key, value: entries.update({(service, key): value})
    backend.delete_password.side_effect = lambda service, key: entries.pop((service, key))
    monkeypatch.setattr('pywig.auth.token_store._system_keyring', lambda: backend)
    monkeypatch.setattr('pywig.auth.token_store.Path.home', lambda: tmp_path)
    return entries


def test_cached_token_reused(device_flow, saved_tokens):
    post, device, _ = device_flow
    post.side_effect = [device, response({'access_token': 'first', 'refresh_token': 'saved'}),
                        response({'access_token': 'fresh', 'expires_in': 300})]
    Wig().authenticate_device(cache=True)
    assert list(saved_tokens.values()) == ['saved']
    post.reset_mock()
    auth = Auth()
    auth.authenticate_device(cache=True)
    assert auth.get_token() == 'fresh'
    assert post.call_count == 1
    assert post.call_args.kwargs['data']['refresh_token'] == 'saved'


def test_refresh_rotation_persisted(device_flow, saved_tokens, monkeypatch):
    post, device, _ = device_flow
    now = [1000]
    monkeypatch.setattr('pywig.auth.auth.time.time', lambda: now[0])
    post.side_effect = [device, response({
        'access_token': 'old', 'refresh_token': 'refresh1', 'expires_in': 60}),
        response({'access_token': 'other', 'refresh_token': 'refresh2', 'expires_in': 300}),
        response({'access_token': 'new', 'refresh_token': 'refresh3', 'expires_in': 300})]
    auth = Auth()
    auth.authenticate_device(cache=True)
    other = Auth()
    other.authenticate_device(cache=True)
    assert other.get_token() == 'other'
    assert post.call_args.kwargs['data']['refresh_token'] == 'refresh1'
    now[0] += 31
    assert auth.get_token() == 'new'
    assert post.call_args.kwargs['data']['refresh_token'] == 'refresh2'
    assert list(saved_tokens.values()) == ['refresh3']


def test_invalid_cached_refresh_restarts_login(device_flow, saved_tokens):
    post, device, _ = device_flow
    post.side_effect = [device, response({
        'access_token': 'old', 'refresh_token': 'expired', 'expires_in': 0})]
    Auth().authenticate_device(cache=True)
    rejected = response({'error': 'invalid_grant'}, 400)
    rejected.raise_for_status.side_effect = requests.HTTPError(response=rejected)
    post.side_effect = [rejected, device, response({'access_token': 'new'})]
    auth = Auth()
    auth.authenticate_device(cache=True)
    assert auth.get_token() == 'new'
    assert not saved_tokens


def test_cached_refresh_network_failure_preserves_session(device_flow, saved_tokens):
    post, device, _ = device_flow
    post.side_effect = [device, response({'access_token': 'first', 'refresh_token': 'saved'})]
    Auth().authenticate_device(cache=True)
    post.reset_mock()
    post.side_effect = requests.Timeout()
    with pytest.raises(requests.Timeout):
        Auth().authenticate_device(cache=True)
    assert post.call_count == 1
    assert list(saved_tokens.values()) == ['saved']


def test_clear_cached_session_removes_saved_token(device_flow, saved_tokens):
    post, device, _ = device_flow
    post.side_effect = [device, response({'access_token': 'first', 'refresh_token': 'saved'})]
    wig = Wig()
    wig.authenticate_device(cache=True)
    assert list(saved_tokens.values()) == ['saved']
    wig.clear_cached_session()
    assert not saved_tokens
    assert wig._auth.get_token() is None


def test_expired_without_refresh(device_flow):
    post, device, _ = device_flow
    post.side_effect = [device, response({'access_token': 'old', 'expires_in': 0})]
    auth = Auth()
    auth.authenticate_device()
    with pytest.raises(TimeoutError, match='authenticate again'):
        auth.get_token()
