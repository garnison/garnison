# Tableau de bord

`/ui` sur ton serveur. Connexion avec le jeton admin : une session de 12 h s'ouvre (cookie
httpOnly, SameSite=Strict ; changer le jeton admin ferme toutes les sessions).

| Page | Pour |
|---|---|
| **Vue d'ensemble** (accueil) | indicateurs du jour (agents, coût, runs, appels de modèle et d'outils, approbations), coût et runs sur 14 jours, ce qui demande attention, prochains runs planifiés, activité récente |
| **Agents** | statut, coût du jour, dernier run ; lancer, pause, reprise |
| **Fiche d'agent** | droits effectifs, configuration, runs, audit |
| **Run** | fil des actions en direct, résultat, checkpoints et reprise |
| **Approbations** | décider, avec les arguments en clair ; historique |
| **Carte des accès** | quels agents peuvent appeler quoi |
| **Bancs d'essai** | la même tâche sur plusieurs modèles, le moins cher qui réussit |
| **Catalogue** | des agents prêts à l'emploi, installés en un clic |
| **Audit** | recherche, direct, export CSV/JSON, vérification de la chaîne |
| **Outil** | état du conteneur, actions exposées par le serveur, agents qui y ont accès |
| **Ressources** | outils, secrets, policies, clés API ; appliquer un YAML |

## Créer et modifier

Chaque objet (agent, outil, secret, policy) se crée et se modifie par un formulaire, ou
directement en YAML (onglets synchronisés). **Valider** montre ce qui changerait sans rien
enregistrer ; **Créer / Enregistrer** applique, exactement comme `gsn apply`, et la modification
est tracée dans l'audit.

- **Agent** : modèle et clé, consignes, outils avec leurs actions à cocher (lues dans le
  catalogue du serveur MCP) et la case « approbation », déclenchement, limites, réseau,
  checkpoints.
- **Outil** : serveur existant (URL), image Docker gérée ou commande stdio ; variables,
  dossiers en lecture seule, secret, agents autorisés.
- **Secret** : la valeur est saisie masquée et chiffrée ; elle n'est jamais réaffichée.
- **Policy** : agents concernés, modèles autorisés, actions interdites, réseau, plafonds.

Le bouton **Arrêt d'urgence** coupe immédiatement tous les agents.

## Langue

Le tableau de bord existe en anglais et en français. Il suit la langue du navigateur ; le
sélecteur **Langue**, en bas du menu, la change (choix gardé dans le navigateur). Dates et
nombres suivent la langue choisie, et l'API répond dans la même langue.

## Sur téléphone

Sous 900 px, la navigation passe dans un menu (☰, fermeture par Échap) et le nombre
d'approbations en attente reste visible dans la barre du haut. Sous 640 px, les tableaux
deviennent des cartes et toutes les zones tactiles font au moins 44 px.

![Avant / après](../images/avant-apres-telephone.png)

## Discuter avec un agent

L'onglet **Chat** de la fiche d'un agent ouvre une conversation. Chaque message est exécuté
comme une tâche de l'agent, dans son conteneur et sous ses règles : outils accordés, policies,
budget du jour, approbations, checkpoints, audit. Les appels d'outils s'affichent dans le fil
(dépliables) ; un refus de la passerelle ou d'un humain apparaît en rouge, et la conversation
continue. Une demande d'approbation se décide directement dans le fil. L'agent garde le
contexte d'un message à l'autre ; chaque tour affiche ses tokens et son coût.

API : `POST /v1/agents/{nom}/sessions`, `POST /v1/sessions/{id}/messages`, et le flux
`GET /v1/sessions/{id}/stream` (SSE : `message`, `tool_call`, `tool_result`, `approval`,
`cost`, `status`).

## Rejouer une conversation ou un run

Le bouton **▶ Rejouer** (dans le chat ou sur la page d'un run) ouvre le lecteur : lecture et
pause (espace), pas à pas (← →), vitesse ×1 ou ×4, barre de progression. Les longs silences
(attente d'une approbation) sont raccourcis. Chaque étape indique le checkpoint qui la couvre.

**Partager** crée un lien en lecture seule, sans connexion, valable 7 jours et révocable
(`/ui/partage/<jeton>`). Les valeurs des secrets et les formes de clés connues sont masquées
partout.

!!! warning "Ce que l'expurgation ne couvre pas"
    Seuls les secrets sont masqués : le reste de la conversation (noms de machines, contenu
    des résultats d'outils) est visible tel quel par quiconque a le lien. Relis le replay avant
    de partager.

## Carte des accès

L'onglet **Graphe** montre qui est branché à quoi : agents → outils → serveurs MCP. Chaque lien
a une couleur **et** un motif de trait selon les droits (lecture, écriture, sur approbation,
refusé) et une étiquette qui détaille les actions. À chaque appel d'outil, le lien s'allume
(⚡) en moins d'une seconde. Cliquer un agent ou un outil ouvre sa fiche. Sur téléphone, la
carte laisse la place au tableau.

L'onglet **3D** montre la même carte en volume : agents (sphères, couleur = note de risque),
outils (cubes), serveurs MCP (cylindres). Glisser pour tourner, molette ou pincement pour
zoomer, clic sur une forme ou son nom pour ouvrir la fiche ; une impulsion parcourt le lien à
chaque appel d'outil. La vue tourne doucement tant qu'on ne la touche pas (jamais si le système
demande moins d'animations).

## Planifier un agent

La carte **Planification**, dans l'aperçu de l'agent, permet de planifier sans écrire
d'expression cron :

- **préréglages** : chaque matin à 8 h, en semaine à 8 h, chaque heure, toutes les 15 min,
  chaque lundi à 9 h, le 1er du mois ;
- **constructeur** : chaque jour, en semaine, une fois par semaine, une fois par mois (à une
  heure choisie), toutes les N heures ou toutes les N minutes ;
- **cron libre** (avancé), avec la traduction affichée au fil de la frappe
  (« du lundi au vendredi à 7 h ») et les 5 prochaines exécutions, dans le fuseau du serveur
  (`GARNISON_TIMEZONE`).

Enregistrer modifie `spec.trigger.schedule` comme un `apply` : nouvelle version de l'agent
(onglet Versions) et évènement `agent.schedule_set` dans l'audit. **Lancer maintenant** crée un
run manuel sans toucher à la planification. Le tableau **Exécutions planifiées** liste les 20
dernières, avec leur statut, le retard entre l'échéance et le démarrage, la durée et le coût.

Une nouvelle planification ne rattrape pas une échéance déjà passée : planifier « chaque jour
à 8 h » à 15 h donne un premier run le lendemain à 8 h.

API : `GET /v1/schedule/preview?expr=…`, `GET|PUT /v1/agents/{name}/schedule`.

## Page de statut publique

`/status` (ou `/statut`) montre que les agents tournent, **sans authentification** et sans rien
de sensible. Chaque agent est **désactivé par défaut** ; on le publie depuis la carte
**Page de statut publique** de son aperçu, ou dans le manifeste :

```yaml
spec:
  publicStatus:
    enabled: true
    name: Veille infrastructure      # obligatoire : le nom interne n'apparaît jamais
    description: Contrôle le parc chaque matin.
```

La page affiche le nom public, l'état (opérationnel, perturbé, incident, en pause, démarrage)
et la disponibilité sur 30 jours : la part des runs réussis, jour par jour. Elle ne contient
ni nom interne, ni outils, ni modèle, ni coûts, ni journaux, ni messages d'erreur, ni
JavaScript. Elle est calculée côté serveur et mise en cache 60 s (`GARNISON_STATUS_CACHE_S`),
rendue dans la langue du visiteur (anglais ou français), et son titre se règle avec
`GARNISON_STATUS_TITLE`. La même chose en JSON :
`GET /v1/public/status`.

!!! note "Partager l'adresse"
    La page est servie par l'API, au même endroit que le tableau de bord. Pour la rendre
    visible hors du réseau privé, publie **seulement** ce chemin (par exemple
    Tailscale Funnel ou une route Caddy limitée à `/status`), jamais
    l'API entière.

## Thèmes

Le sélecteur **Thème**, en bas du menu, propose quatre thèmes :

- **Système** : suit le réglage clair ou sombre du navigateur ;
- **Clair** ;
- **Sombre** ;
- **Garnison** : héraldique, gueules et or, sur fond parchemin.

Le choix est gardé dans le navigateur et appliqué avant le premier affichage, donc sans flash.
Tous les écrans, graphiques et diffs compris, utilisent les mêmes jetons CSS. Le contraste
WCAG AA (4,5:1 pour le texte) est vérifié sur chaque thème par `core/tests/test_themes.py`.
