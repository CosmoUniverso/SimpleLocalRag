"""Validate the active build tools; no shell quoting, installs, or network."""
from importlib import metadata


def main():
    try:
        from packaging.version import Version
        pyinstaller_version = metadata.version('pyinstaller')
        setuptools_version = Version(metadata.version('setuptools'))
        if pyinstaller_version != '6.22.3' or not Version('42') <= setuptools_version < Version('82'):
            print(f'Build versions incompatible: PyInstaller={pyinstaller_version}; setuptools={setuptools_version}')
            return 1
        import PyInstaller
        if PyInstaller.__version__ != pyinstaller_version:
            print('Active PyInstaller import and distribution metadata disagree')
            return 1
    except Exception as exc:
        print(f'Build tool preflight: FAIL ({type(exc).__name__}: {exc})')
        return 1
    print(f'Build tool preflight: PASS (PyInstaller={pyinstaller_version}; setuptools={setuptools_version})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
