# Contributing

The integration is in [`custom_components/vedur_is/`](custom_components/vedur_is). Use an isolated Home Assistant instance for setup or upgrade testing.

Run the offline suite in a supported HA image:

```sh
docker run --rm --network=none -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PWD:/work:ro" -w /work --entrypoint python \
  ghcr.io/home-assistant/home-assistant:2026.12.0 \
  -m unittest discover -s tests
```

Podman works too. See the [test workflow](.github/workflows/tests.yml) for the full version matrix and the [upgrade rehearsal](research/rollback_drill.py) for checking registry IDs and history.

- When changing data handling, test the provider response and what Home Assistant records. Preserve timestamps, units, and the distinction between unknown and zero.
- Keep fixtures small and limited to public data. Never include private HA configuration, credentials, tracker locations, or full response archives.
- See the [API evidence](research/README.md) for provider quirks and replay tooling. The [user guide](docs/usage.md) describes supported behavior.
