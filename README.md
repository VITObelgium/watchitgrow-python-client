# WatchItGrow Python Client

This repository contains the source code for the WatchItGrow Python Client. 
It allows you to interact with the data in WatchItGrow through Python scripts.

## Documentation

Device authentication opens the sign-in flow through a displayed browser link:

```python
from pywig import Wig

wig = Wig()
wig.authenticate_device(cache=True)
```

Session persistence is optional. Install `pywig[session]` and enable
`cache=True` to save a refresh token in your OS keyring for the configured
token endpoint and client ID.

Each run exchanges the saved refresh token for an access token, which stays in
memory. If the saved session is missing or has expired, the library starts a
new browser login. Keycloak must allow the Device Authorization Grant.
If your environment has no supported OS keyring, run with `cache=False` to
sign in for the current run.

Call `wig.clear_cached_session()` to remove the locally saved session before
signing in with a different account.

Information on the usage of the WachtItGrow Python client can be found in [the package documentation](https://vitobelgium.github.io/watchitgrow-python-client/).

## Installation

Python 3.12 or newer is required.

This package is available in the public Terrascope PyPi repository and can be installed using the following command:

```
pip install --index-url=https://artifactory.vgt.vito.be/api/pypi/python-packages-public/simple pywig
```

For local development, install the package and run the tests with:

```sh
python -m pip install -e ".[dev]"
python -m pytest
```


