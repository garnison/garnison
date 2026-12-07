# Piloter Garnison depuis Claude (MCP)

`gsn mcp` expose Garnison comme serveur [MCP](https://modelcontextprotocol.io) : depuis Claude
Desktop, Claude Code ou tout client MCP, tu demandes « quel agent a coûté le plus aujourd'hui ? »
ou « mets l'agent veille en pause ».

## Outils exposés

| Outil | Rôle | Accès |
|---|---|---|
| `overview` | état général : agents, coût du jour, runs, points d'attention | lecture |
| `list_agents` | agents, note de risque, coût du jour, planification | lecture |
| `describe_agent` | droits effectifs, détail du risque, budget | lecture |
| `list_runs`, `get_run` | runs et leur résultat | lecture |
| `audit` | journal d'audit | lecture |
| `list_approvals` | demandes en attente, arguments exacts | lecture |
| `pause_agent`, `resume_agent` | pause et reprise | `--allow pause,resume` |
| `run_agent` | lancer un run | `--allow run` |
| `approve`, `deny` | décider d'une approbation | `--allow approve,deny` |

**Lecture seule par défaut.** Une action en écriture n'existe pour le client que si tu l'as
autorisée. Chaque action est tracée dans l'audit sous l'acteur `mcp:<nom>` (option `--name`),
distinct de « admin » : tu sais ce qu'un assistant a fait en ton nom.

## Brancher

`gsn` doit connaître ton serveur : `gsn config set-context` ou les variables `GARNISON_URL` et
`GARNISON_TOKEN`.

=== "Claude Code"
    ```bash
    claude mcp add garnison -- gsn mcp --allow pause,resume --name claude-code
    ```
=== "Claude Desktop"
    Dans `claude_desktop_config.json` :
    ```json
    {
      "mcpServers": {
        "garnison": {
          "command": "gsn",
          "args": ["mcp", "--allow", "pause,resume", "--name", "claude-desktop"]
        }
      }
    }
    ```

!!! warning "Approuver depuis un assistant"
    `--allow approve` permet à l'assistant de valider des actions à ta place. Ne l'autorise que
    si tu relis toi-même chaque demande dans la conversation : c'est l'humain dans la boucle
    qui donne sa valeur à l'approbation.
