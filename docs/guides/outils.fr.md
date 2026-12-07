# Outils MCP

Un `Tool` est un serveur [MCP](https://modelcontextprotocol.io). Trois façons de le déclarer :

=== "Externe"
    ```yaml
    spec:
      type: mcp
      transport: http
      url: http://mon-serveur-mcp:8000/mcp
    ```
=== "Image gérée"
    ```yaml
    spec:
      type: mcp
      transport: http
      image: docker.gitea.com/gitea-mcp-server:1.13.0
      command: ["/app/gitea-mcp", "-t", "http", "-p", "8000", "-r"]
      env: { GITEA_HOST: https://gitea.example.org }
      secretRef: gitea-token
    ```
=== "stdio (npx, uvx…)"
    ```yaml
    spec:
      type: mcp
      transport: stdio
      command: ["npx", "-y", "@modelcontextprotocol/server-filesystem@2.4.0", "/data"]
      mounts:
        - { hostPath: /srv/partage, path: /data }   # toujours en lecture seule
    ```

Les outils gérés tournent dans des conteneurs `garnison-tool-<nom>`, sur le réseau des outils.

## Restreindre qui peut l'utiliser

```yaml
  allowedAgents:
    selector: { equipe: infra }
```

## Le secret de l'outil

`secretRef` : la passerelle MCP ajoute `Authorization: Bearer <valeur>` à chaque requête. Ni
l'agent ni le conteneur de l'outil ne reçoivent la valeur par une variable d'environnement.

## Voir ce qu'un serveur expose

```bash
gsn describe tool gitea    # actions exposées et agents qui y ont accès
gsn calls --agent veille   # appels réels, acceptés et refusés
```
