# Gryphon Linux release

This document specializes [Part 05 — CI, releases and local updates](https://github.com/psewdon1m-exocortex/general/blob/main/PART_05_CI_RELEASES_AND_LOCAL_UPDATES.md); that central contract remains authoritative.

The signed release archive contains the compiled `dist/` tree, `package.json`,
the bundled Node.js runtime and this directory. Servitor verifies the release
and runs `install.sh` from the extracted archive. Subsequent updates replace
the application and systemd unit together, verify health and restore the
previous version if startup fails.
