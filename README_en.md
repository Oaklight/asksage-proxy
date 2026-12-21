# asksage-proxy

![PyPI - Version](https://img.shields.io/pypi/v/asksage-proxy)
![GitHub Release](https://img.shields.io/github/v/release/Oaklight/asksage-proxy)

An OpenAI-compatible proxy for the AskSage API at Argonne National Laboratory.

**Since 1.0 this package is a migration signpost.** The proxy itself is
[`llm-rosetta-gateway`](https://github.com/Oaklight/llm-rosetta); the AskSage
wire quirks and the migration live in the
[`asksage` extension](https://github.com/Oaklight/llm-rosetta-ext-argonne).
`asksage-proxy` prints the commands to install the extension, migrate your old
`config.yaml` or initialize a fresh config, and start the gateway. With `--run`
it performs those steps for you. Stop any old server yourself first. The bespoke
aiohttp server that 0.3.x shipped is gone; it stays available at tag
[`v0.3.0`](https://github.com/Oaklight/asksage-proxy/tree/v0.3.0).

What that buys you: one proxy that speaks OpenAI Chat Completions, OpenAI
Responses, Anthropic Messages and Google generateContent in *and* out, an admin
panel with request logs and metrics, and key rotation — instead of a server
that grew one endpoint at a time.

## Install

```bash
pip install asksage-proxy
```

That installs `llm-rosetta` and `llm-rosetta-gateway`; this package is a thin
command on top. The AskSage shims are **not** on PyPI. The guide names the
extension index to use, and the migrated config asks the gateway to install
them from it on start (see [Shims](#shims)).

## Quick start

```bash
asksage-proxy                      # print the migration guide
asksage-proxy /path/to/config.yaml # or name the legacy file
asksage-proxy --run                # install, configure and start the gateway
asksage-proxy --show               # print the migrated gateway config
asksage-proxy --edit               # edit it in $EDITOR
asksage-proxy --host 0.0.0.0 --port 50733 --verbose
```

On a fresh install with no legacy YAML or gateway config, run `asksage-proxy --run`
in a terminal. It installs the extension if needed, runs
`llm-rosetta asksage init --output <config>` interactively, then starts the gateway. With
noninteractive stdin it exits before installing the extension. For automation,
pass a legacy YAML or supply a prepared gateway config with `--output`.

The admin panel is at `http://<host>:<port>/admin`.

## Migration

The translation is owned by the extension, not by this package: the proxy
shells out to `llm-rosetta asksage migrate`, so there is one implementation to
maintain. By default the migration targets the
gateway's one config file, `~/.local/share/llm-rosetta/config.jsonc` on Linux
(mode `0600`); `LLM_ROSETTA_HOME` moves the whole ROOT. A fresh setup uses the
same file: `llm-rosetta asksage init` writes it, models and keys can be added
in the admin panel, and
`llm-rosetta gateway update` updates the installation:

| Legacy `config.yaml`        | Gateway `config.jsonc`                                        |
| --------------------------- | ------------------------------------------------------------- |
| `host` / `port`             | `server.host` / `server.port`                                 |
| `api_keys` (with weights)   | one `providers.asksage-<name>` per key, weights on each model |
| `api_key` (deprecated)      | one `providers.asksage`                                       |
| `asksage_server_base_url`   | `base_url` = `<server>/openai/v1`                             |
| `timeout_seconds`           | `server.upstream_timeout`                                     |
| `cert_path`                 | `SSL_CERT_FILE` in the gateway's environment                  |
| `available_models.json`     | the `models` map                                              |

To import into an existing gateway, run `asksage-proxy /path/to/config.yaml --run`.
This adds missing providers, model routes and extension selectors, keeping the
gateway's server settings and other entries. Identical entries can be imported
again. If a provider or model name already has a different definition, the
helper reports the name, leaves the config unchanged and does not start the
gateway. Resolve the conflict or choose a separate destination with `--output`.
As with other gateway config edits, a write reformats JSONC; the previous file
is kept beside it as `config.jsonc.prev` (or `<output>.prev`).

`asksage-proxy --run` without a named legacy file reuses an existing gateway
config. **`--force` replaces the entire destination** with the migration,
including server settings, and drops unrelated providers and models. The legacy
YAML is read only.

The model list is not in the old YAML. The extension copies the ids from the old
server's validated cache when it exists; otherwise it makes one free
`GET /models` call. If neither works, the generated file has an empty `models`
map — open the admin panel, use **Fetch models**, then add the ids.

To migrate to a new destination by hand:

```bash
llm-rosetta ext install asksage \
  --index https://github.com/Oaklight/llm-rosetta-ext-argonne/releases/latest/download/index.json
llm-rosetta asksage migrate /path/to/config.yaml
llm-rosetta gateway serve --config ~/.local/share/llm-rosetta/config.jsonc
```

## Retiring the old service

Nothing in this package stops a service. Stop the old server once:

```bash
systemctl --user stop asksage-proxy    # or: sudo systemctl stop asksage-proxy
ss -ltnp | grep ':50733'               # find a stray process instead
```

Then start the gateway:

```bash
llm-rosetta gateway serve \
  --config ~/.local/share/llm-rosetta/config.jsonc
```

`asksage-proxy --run` prints the guide before starting the gateway.

## Shims

Every provider in the generated file uses the `asksage--chat_completions` shim
and declares the extension install:

```jsonc
"extensions": {
  "sources": ["argonne"],
  "install": ["argonne:asksage"]
}
```

On start the gateway reads the `argonne` index, installs the newest
`llm-rosetta-ext-asksage` release this core supports (sha256-checked) and caches
it under its data directory. Offline remedies:

```bash
# 1. install the extension wheel you carried over
llm-rosetta ext install /path/to/llm_rosetta_ext_asksage-*.whl

# 2. or point the config at a plain directory of provider.yaml files
{ "shims": { "paths": ["/path/to/providers"] } }

# 3. or run once where GitHub is reachable; the cache makes later runs offline
```

### The token exchange

AskSage inference lanes take a short-lived access token, which the extension
mints from your account key (`POST /user/get-token-with-api-key`). The gateway
runs that exchange on start, on the shim's declared interval and after a 401.
Enter your account email during `asksage init`, set **Account email** on the
provider in the admin panel, or set this variable in the gateway's environment:

```bash
export ASKSAGE_TOKEN_EMAIL=you@anl.gov
```

Without an account email the exchange fails and the admin panel shows why.

## Endpoints

All of these are served by the gateway; the old server had only the first two.

| Path | Format |
| ---- | ------ |
| `POST /v1/chat/completions` | OpenAI Chat Completions |
| `GET /v1/models` | OpenAI model list |
| `POST /v1/responses` | OpenAI Responses |
| `POST /v1/messages` | Anthropic Messages |
| `POST /v1beta/models/{model}:generateContent` | Google generateContent |
| `POST /v1/embeddings`, `/v1/rerank` | embeddings / rerank, once a model type is configured |
| `GET /health` | liveness |
| `GET /admin` | admin panel: config, logs, metrics, keys |

A request in any of those formats is converted to the provider's own lane
(`chat/completions` for the generated config) and back.

Removed with the bespoke server, no replacement planned here:

- `GET /version` — use `asksage-proxy --version`, or the admin panel's changelog.
- `POST /v1/messages/count_tokens` — never shipped; tracked upstream.
- `--refresh-available-models` — the admin panel's **Fetch models** owns the list.
- `--dry-run` — the default already prints the start command.

## Rollback

```bash
pip install "asksage-proxy==0.3.0"
```

The 0.3.x server reads `config.yaml` as before and ignores the gateway config.

## License

MIT — see [LICENSE](LICENSE).
