# Mod download HTTP transport

These are unmodified, platform-independent Python wheels from the official PyPI releases below. Each retains its upstream package metadata, copyright and license notices inside its distribution archive.

- [httpcore 1.0.9](https://pypi.org/project/httpcore/1.0.9/) (BSD-3-Clause).
- [h11 0.16.0](https://pypi.org/project/h11/0.16.0/) (MIT).
- [h2 4.4.1](https://pypi.org/project/h2/4.4.1/) (MIT).
- [hpack 4.2.0](https://pypi.org/project/hpack/4.2.0/) (MIT).
- [hyperframe 6.2.1](https://pypi.org/project/hyperframe/6.2.1/) (MIT).
- [certifi 2026.11.20](https://pypi.org/project/certifi/2026.11.20/) (MPL-2.0).

The SHA-256 of each original wheel is pinned in SHA256SUMS and was checked against the corresponding version-specific PyPI release metadata. No wheel has been rebuilt or modified. The local README and SHA256SUMS document and verify the bundle. There is no single upstream archive for these separate projects.

The Windows and Linux Builders carry these wheels in their tools/third_party/mod-http directories. The shared mod downloader verifies the wheels and imports them from that directory without installing packages on the player's PC. HTTPS uses the operating system's trust store; normal HTTP/1.1 proxy support is preserved.

tree-sha256: a99fccbad49e54969107ee92488ec252fdc37661568442df15a760380c6fa834
