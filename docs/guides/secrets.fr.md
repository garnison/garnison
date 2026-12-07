# Secrets

```bash
gsn secret create anthropic-key        # saisie masquée (ou --stdin, --from-env VAR)
gsn secret rotate anthropic-key        # pris en compte aussitôt, sans redémarrage
gsn secret list                        # source, version, rotation — jamais la valeur
```

- Les valeurs sont chiffrées en base (AES-256-GCM) avec une **clé maître** générée au premier
  démarrage. **Sauvegarde-la** (`install.sh backup`) : sans elle, les secrets sont perdus.
- Seules les passerelles déchiffrent, au moment de l'appel. Aucun conteneur d'agent ne voit une
  clé.
- Les valeurs connues et les formes de clés (`sk-ant-…`, `Bearer …`, JWT) sont masquées dans les
  événements et résultats des runs.
- Un manifeste ne contient jamais de valeur : `value:` est refusé par la validation.

```yaml
apiVersion: garnison.dev/v1
kind: Secret
metadata:
  name: gitea-token
spec:
  source:
    store: true      # ou env: VARIABLE, file: /chemin
```
