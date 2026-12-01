from setuptools import setup, find_packages

_version = {}
with open('pywig/_version.py') as fp:
    exec(fp.read(), _version)

tests_require = ['pytest>=7.4']
session_require = ['keyring', 'filelock']

name = 'pywig'
setup(name=name,
      version=_version['__version__'],
      author='VITO',
      description='Python Client API for WatchItGrow',
      url="https://watchitgrow.be",
      python_requires=">=3.12",
      packages=find_packages(),
      install_requires=[
          'requests',
          'oauthlib',
          'requests_oauthlib',
          'shapely>=2.0.4'
      ],
      include_package_data=True,
      package_data={
          "": ["**/*.conf"],
      },
      extras_require={
          "dev": tests_require + session_require,
          "session": session_require,
      },
      )
