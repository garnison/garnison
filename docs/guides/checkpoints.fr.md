# Checkpoints et reprise

Le runtime sauvegarde l'état du run (conversation avec le modèle, compteurs, temps écoulé) :

```yaml
  checkpoint:
    every: tool_call     # tool_call (défaut) | step | manual
    retain: 10           # checkpoints gardés par run
    maxResumes: 3        # reprises automatiques
```

Si le conteneur disparaît (coupure, crash, pause, mise à jour), le run est remis en file et
reprend depuis son dernier checkpoint : les appels d'outils déjà faits ne sont pas rejoués, et
les limites (tokens, délai) portent sur tout le run.

```bash
gsn checkpoints 56                     # les checkpoints d'un run
gsn resume veille --from 2             # relancer depuis le checkpoint 2
gsn resume veille --from 2 --run 56    # un run précis, même terminé en échec
```

!!! note
    Un appel d'outil en cours au moment de la coupure peut être rejoué. Pour une action qui
    écrit, demande une [approbation](approbations.md) : elle n'est exécutée qu'une fois.
