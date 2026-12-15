---
name: Capability Ports
description: A files-port call that fails closed until the host allowlists a root.
runtime: strict
---

# Capability Ports

The page calls an MCS method that reads `note.txt` through the `files` port.
With the default host configuration the port is disabled and the call fails with
`CAPABILITY_UNAVAILABLE`; the Space still compiles and the page still renders.
