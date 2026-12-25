# Mod file HTTP transport

These are unmodified, platform-independent wheels from the official PyPI distributions of httpcore, h11, h2, hpack, hyperframe and certifi. SHA256SUMS pins the published wheel hashes; each wheel retains its license and distribution metadata. They are imported only by the mod backend, not installed into the user's Python. The subsystem uses the operating system's TLS trust and proxy settings.

Both portable packages must include this directory under their tools/third_party tree. Test the *packaged* Python with a loopback transfer and tests/test_wonder_mod_download.py before release. To update a wheel, verify its SHA-256 against the version-specific PyPI metadata, check its dependencies and licenses, replace the corresponding pin and run both platform tests. Keep the wheels pure Python; no native executables or install scripts belong here.
