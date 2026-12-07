# garnison-core

Resource model and control plane of **Garnison**, the sovereign control plane for AI agents,
without Kubernetes.

- `pip install garnison-core`: the resource schemas (Agent, Tool, Secret, Policy,
  `apiVersion: garnison.dev/v1`) and their validation, used by the `garnison` CLI.
- `pip install "garnison-core[server]"`: the API server, model gateway and reconciler. Most
  people should use the Docker install instead:
  `curl -fsSL https://raw.githubusercontent.com/garnison/garnison/main/install.sh | sudo bash`

Documentation: <https://garnison.dev/docs/> · Source: <https://github.com/garnison/garnison>

License: AGPL-3.0-or-later.
