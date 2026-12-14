# Scribe

Scribe is a Go gateway for operating legacy Yggdrasil services during the transition to Armorial.

Use the Go toolchain declared in [go.mod](go.mod).

```sh
make build
make verify
```

The binary is written to `dist/scribe`. For the environment file, required services, health endpoints and deployment checks, see the [runbook](docs/runbook.md).
