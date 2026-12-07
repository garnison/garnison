# Score de risque

Chaque agent reçoit une note de **A** (risque très faible) à **F** (risque très élevé), qui
résume ce qu'il a réellement le droit de faire. Elle est affichée dans la liste des agents,
sur leur fiche (avec le détail de chaque point) et dans `gsn get agents` (colonne `RISK`).

La note est calculée sur les **droits effectifs** : policies et sélecteurs appliqués. Elle se
recalcule à chaque lecture, donc modifier un outil ou une policy change aussi la note des agents
concernés.

## Barème

| Ce que l'agent peut faire | Points |
|---|---|
| Action qui écrit ou envoie, **sans** approbation | +8 |
| Action qui peut **supprimer**, sans approbation | +12 |
| Action qui écrit, **avec** approbation humaine | +2 |
| Action en lecture | +1 (10 au plus) |
| Réseau `open` (Internet et réseau local) | +15 |
| Outil qui agit avec un secret (jeton, mot de passe) | +3 par outil |
| Outil qui lit des dossiers de l'hôte | +2 |
| Agent planifié (agit sans qu'un humain le lance) | +3 |
| Plafond du jour au-delà de 5 € / de 20 € | +5 / +10 |

| Note | A | B | C | D | E | F |
|---|---|---|---|---|---|---|
| Points | 0–9 | 10–19 | 20–34 | 35–54 | 55–79 | 80 et plus |

Une action est classée d'après son verbe : `get`, `list`, `read`, `search`, `query`… pour la
lecture ; `delete`, `remove`, `drop`… pour la suppression ; tout le reste, y compris un verbe
inconnu, compte comme une écriture, par prudence.

## Améliorer la note

- Demander une **approbation** pour les actions qui écrivent (`approval.required_for`) : 8 points
  deviennent 2.
- Retirer les actions inutiles, ou les interdire par une **Policy**.
- Garder `network: restricted`.

```bash
gsn describe agent courrier     # « Risque: C (25 points) » et le détail
```
