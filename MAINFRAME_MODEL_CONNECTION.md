# StoryBuilder: Mainframe Qwen connection

**Status:** Client implementation is in GitHub main and covered by automated tests. Per-laptop SSH settings have not yet been configured or live-tested.

## What this connection does

StoryBuilder can select **Mainframe · Qwen** as its Planner or Writer model. It opens a managed SSH local forward on the laptop:

- Laptop listener: **127.0.0.1:18091** by default.
- Mainframe destination: **127.0.0.1:8091**, the existing loopback-only Qwen service.
- Model requests use the OpenAI-compatible /v1/models and /v1/chat/completions endpoints through the SSH channel.
- The model weights and inference remain on the mainframe. StoryBuilder sends prompts and receives generated text.
- The tunnel binds only to laptop loopback. The model service is not opened on Wi-Fi, LAN, Tailscale, or the public internet.

The model API is used only for inference. StoryBuilder does not use the central Evara chat/session API, memory database, or memory gateway for novel writing.

The connection is stateless: each generation supplies its own Writer or Planner system prompt and explicit task prompt. There is no hidden model conversation to carry from one scene to another.

## Required existing access

Use only the already provisioned, per-laptop **Qwen model-tunnel SSH key** used by that laptop's approved Evara remote launcher.

- Do not use the restricted central-memory gateway key. That key deliberately prohibits forwarding.
- Do not copy Laptop 3's private key to Laptop 5 or vice versa.
- Do not create or authorize a new SSH key, edit authorized_keys, change sshd settings, or change the Qwen service as part of this client setup.
- Before enabling StoryBuilder, confirm the chosen key is already authorized specifically for the existing Qwen forwarding path to 127.0.0.1:8091. If the existing key does not permit that path, stop and review a dedicated, narrowly restricted key separately.
- Host-key verification is mandatory. Do not use StrictHostKeyChecking=no, accept an unknown key automatically, or bypass known_hosts.

The client invokes OpenSSH with a fixed target, a fixed remote destination, local loopback binding, no shell command, no TTY, no agent forwarding, and no SSH configuration file. It does not log the key, API key, or prompt.

## Per-laptop settings

Create ~/.config/storybuilder/mainframe.env with owner-only permissions (chmod 600). Its parent directory should be owner-only as well (chmod 700 ~/.config/storybuilder).

Example (replace the SSH key path with the exact existing Qwen model-tunnel key on that laptop):

~~~ini
STORYBUILDER_MAINFRAME_SSH_TARGET=tony@mini-server
STORYBUILDER_MAINFRAME_SSH_KEY_FILE=~/.ssh/REPLACE_WITH_EXISTING_QWEN_TUNNEL_KEY
STORYBUILDER_MAINFRAME_KNOWN_HOSTS_FILE=~/.ssh/known_hosts
STORYBUILDER_MAINFRAME_LOCAL_PORT=18091
STORYBUILDER_MAINFRAME_API_KEY_FILE=~/.config/evara/llm-api-key
STORYBUILDER_MAINFRAME_MODEL=qwen
~~~

The defaults are the SSH target tony@mini-server, host-key alias mini-server, local port 18091, remote loopback destination 127.0.0.1:8091, and API key file ~/.config/evara/llm-api-key. If the mainframe's model alias is not qwen, set STORYBUILDER_MAINFRAME_MODEL to the exact alias already reported by the Qwen /v1/models endpoint.

Use the existing Qwen API key file. Do not paste its contents into the settings file, command line, terminal output, or repository. The key file and SSH private key must be regular files owned by the logged-in user with permissions 0600 or stricter. The known-hosts file must be a regular file owned by that user.

The settings file is a strict KEY=value file. It is parsed as data, never sourced or executed. Unknown and duplicate settings are rejected. Environment variables with the same names override file values.

## Using the model in StoryBuilder

Once the per-laptop settings exist and pass validation:

1. Launch the PySide6 Writer.
2. Refresh Models.
3. Choose **Mainframe · Qwen [qwen]** for the Writer, Planner, or both.
4. Load the Writer as usual. StoryBuilder opens the SSH tunnel and checks the authenticated /v1/models endpoint before marking the model ready.
5. Generate as usual. The tunnel is closed when the model session is stopped or StoryBuilder exits.

If the key, host key, API key, SSH forwarding permission, or Qwen service is unavailable, the mainframe model fails visibly. It does not silently fall back to a laptop model or OpenRouter.

The local GGUF models and OpenRouter remain available as separate, explicitly selected backends. Selecting a local model still runs inference on the laptop.

## Data and privacy behavior

- Prompts, the Writing Guide, relevant Story Bible context, and generated text travel through the SSH tunnel to the mainframe Qwen service.
- Model weights are not downloaded to the laptop.
- Prompt traces remain local and retain the existing manual-upload-only behavior.
- The API key is read from the owner-only file and never copied into GitHub.
- No manuscript or Story Bible content is written by this model-connection layer.
- Stopping generation closes the active HTTP stream. Stopping the model session also terminates the SSH tunnel.

## Current limitation

This implementation is a client-side connector only. It does not change Evara's deployment, Qwen's systemd service, the mainframe firewall, Tailscale, SSH daemon configuration, or either laptop. CI tests use mocked SSH and model responses; a live test still needs to verify the existing per-device Qwen tunnel key, API key file, host-key entry, and exact model alias on each laptop.
