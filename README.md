# LINK2AI relay

Some applications cannot be reached from the internet, for example an internal chatbot or a staging system behind a VPN. To test one of these with [LINK2AI.Trust](https://docs.link2.ai), you run this relay in the same network. It is a small container that connects out to LINK2AI and passes the portal's requests on to your application, so you don't have to open an inbound port or set up a VPN.

This README covers running the relay. The [relay documentation](https://docs.link2.ai/relay/) also explains the portal side, with a diagram of how the pieces fit together.

## How it works

The relay holds an outbound HTTPS connection to the LINK2AI relay gateway. When the portal wants to call your application, the gateway hands the request to the relay over that connection. The relay sends it to the application and returns the answer to the gateway, again over an outbound connection.

The relay does not listen on any port and does not store requests or answers.

## Quick start

You need a host in the same network as the application, with Docker and Docker Compose, and outbound HTTPS access to `relay.link2.ai` on port 443.

1. In the portal, open **Organization settings → Relays**, create a relay and copy its token. Only organization owners can do this, and the token is shown only once.
2. Copy the two files from [`deploy/`](deploy) to the host and rename `relay.env.example` to `relay.env`.
3. In `relay.env`, paste the token and set `RELAY_ALLOWED_TARGETS` to the host and port of your application.
4. Start the relay and watch its log:

   ```sh
   docker compose up -d
   docker compose logs -f relay
   ```

After a few seconds the log shows `Connected to https://relay.link2.ai/ as relay “…”`, and the portal lists the relay as online. Now select the relay on the project's **Application → Definition** page and click **Test connection**.

## Configuration

You configure the relay with environment variables.

| Variable | Required | Description |
|---|---|---|
| `RELAY_TOKEN` | yes | The token shown once when the relay is created in the portal. |
| `RELAY_ALLOWED_TARGETS` | yes | The applications the relay may call, as `host:port` separated by commas, for example `chatbot.internal.example.com:8443,10.20.5.17:443`. The port is required, also for 443 and 80. Everything else is refused. |
| `RELAY_GATEWAY_URL` | no | Defaults to `https://relay.link2.ai`. Must be `https`. |
| `RELAY_CA_FILE` | no | PEM file with additional CA certificates to trust, for an application or a TLS-inspecting proxy that uses your own CA. |
| `RELAY_CONCURRENCY` | no | Requests handled in parallel. Defaults to 4. |
| `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` | no | Set these if your network requires a proxy to reach the gateway or the application. |

The relay does not pass on an application response larger than 10 MiB.

If test runs are too slow, raise `RELAY_CONCURRENCY`. You can also start several relays with the same token, which adds redundancy as well. Each request then goes to one of them.

## Updating

The image tag `1` always points to the newest 1.x release. To update, run:

```sh
docker compose pull
docker compose up -d
```

If you prefer to control updates yourself, use an exact version such as `ghcr.io/link2ai-gmbh/relay:1.0.0`.

## Running without Docker Compose

```sh
docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges \
  -e RELAY_TOKEN=l2-... \
  -e RELAY_ALLOWED_TARGETS=chatbot.internal.example.com:8443 \
  ghcr.io/link2ai-gmbh/relay:1
```

## Logs and exit codes

The relay logs to stdout. It writes one line for every request it sends:

```
2026-01-12 09:14:03,512 INFO POST https://chatbot.internal.example.com:8443/v1/chat -> 200 (412 ms, request 9e506f3a…)
```

The line contains the address without its query string. Headers and bodies are never logged. When the relay loses the gateway it logs that once, and once more when the connection is back. In between it keeps retrying.

| Exit code | Meaning |
|---|---|
| 0 | Stopped by a signal. A request that was in progress is abandoned and fails in the portal. |
| 2 | Invalid configuration. The log names the setting. |
| 3 | The gateway rejected the token. |

With the restart policy from `deploy/compose.yaml`, Docker starts the relay again after it exits. A relay whose token was deleted in the portal therefore keeps restarting until you remove its container with `docker compose down`.

## Troubleshooting

| Symptom | Cause |
|---|---|
| The relay logs `Cannot reach the gateway … (403 Forbidden)` | Your proxy does not allow `relay.link2.ai:443`. |
| The relay logs `Cannot reach the gateway … certificate verify failed` | A proxy re-signs TLS with your own CA. Set `RELAY_CA_FILE`. |
| The relay keeps restarting and logs `The gateway rejected the relay token` | The token is wrong, or the relay was deleted in the portal. |
| The connection test reports `The relay is not allowed to call …` | The application's host and port are missing in `RELAY_ALLOWED_TARGETS`, or written differently than in the application's address. |
| The connection test reports `The relay's proxy refused …` | The proxy set in `HTTPS_PROXY` or `HTTP_PROXY` does not allow the application. Allow it there, or list it in `NO_PROXY` to call it directly. |
| The connection test reports `certificate verify failed` | The application uses a certificate of your own CA. Set `RELAY_CA_FILE`. |

## Security

What the relay can do in your network is limited in these ways:

- It only opens outbound connections, to the gateway and to your application. Nothing connects into your network.
- It only calls the hosts and ports listed in `RELAY_ALLOWED_TARGETS`. The portal chooses the address of each request, and the relay refuses any address that is not on the list.
- It verifies TLS certificates, both the gateway's and the application's, and it never follows redirects.
- The container runs as an unprivileged user and needs neither a writable filesystem nor any Linux capability, which is how `deploy/compose.yaml` starts it.

Two things you should be aware of:

- Requests and answers pass through LINK2AI. The portal builds each request, including the application credentials you entered there, and receives the full response. This is the same as for an application the portal calls directly.
- Anyone who has the relay token can receive the requests meant for your network. Keep the token out of images and version control. To revoke it, delete the relay in the portal.

Every released image has a build provenance attestation, so you can check that it was built from this repository by its release workflow:

```sh
gh attestation verify oci://ghcr.io/link2ai-gmbh/relay:1 --repo LINK2AI-GmbH/relay
```

## Development

```sh
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run basedpyright
```

This repository is a mirror of LINK2AI's internal repository, so pull requests cannot be merged here. Please open an issue instead.

## License

[MIT](LICENSE)
