# WatchItGrow Python Client

This repository contains the source code for the WatchItGrow Python Client. 
It allows you to interact with the data in WatchItGrow through Python scripts.

## Documentation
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


