# crysta builds

This repository builds [crysta](https://github.com/enhantica/edi/blob/dev/docs/dev/adrs/0148-crysta-built-in-its-own-public-repository.md),
the diffraction library behind [edi](https://github.com/enhantica/edi), tests it and publishes the archives edi installs.

It holds the build recipe only. crysta's own source is private and is not in this repository, its logs or its archives,
apart from the public headers an archive needs.

Each release is named `build-<crysta commit>` and carries the archives for Linux, macOS, Windows and the browser with
their checksums. A published release never changes.

Questions and problems belong in [edi's issues](https://github.com/enhantica/edi/issues).
