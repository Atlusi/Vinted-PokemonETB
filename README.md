# Vinted ETB Bot

**English summary.** A personal Python bot that watches Vinted for Pokémon Elite
Trainer Box listings and posts a Discord alert for each new match. It filters
titles by whole words (case- and accent-insensitive), keeps per-search state in
SQLite with a versioned schema migration, retries Discord rate limits, backs off
exponentially when Vinted refuses a session, and runs as a macOS launchd service
with rotating logs. As of December 2026, Vinted serves a Cloudflare challenge
to non-browser clients. The bot deliberately does not try to bypass it, so it no
longer receives results (see [Limites connues](#limites-connues)). The rest of
this document is in French.

## État du projet

En décembre 2026, Vinted répond `403` (challenge Cloudflare) à toute requête
qui ne vient pas d'un vrai navigateur, et le bot ne reçoit plus d'annonces.
Le bot ne contourne pas cette protection : il le signale dans ses logs et
réessaie de plus en plus rarement. Le projet n'est plus développé activement.

Projet personnel et éducatif. Interroger Vinted de façon automatisée peut être
contraire à ses conditions d'utilisation.

## Fonctionnement

```
Vinted : recherche par mot-clé et fourchette de prix (librairie vinted_scraper)
   │
   ▼
Filtres : "ETB" dans le titre, prix, mots-clés obligatoires, mots exclus
   │
   ▼
SQLite (seen.db) : annonces déjà vues, dernier prix, alerte envoyée ou non
   │
   ▼
Discord : une alerte (webhook) par nouvelle annonce qui passe les filtres
```

- Chaque recherche de `config.json` est scannée environ une fois par minute,
  les unes après les autres, avec quelques secondes d'aléatoire entre deux
  requêtes.
- Une annonce n'est marquée comme alertée qu'une fois que Discord a accepté le
  message. Si l'envoi échoue, elle est renvoyée au scan suivant.
- Une annonce rejetée est réévaluée si son prix change. Une baisse de prix dans
  la fourchette déclenche donc une alerte.

## Prérequis

- macOS (pour le service launchd ; le bot lui-même tourne partout)
- Python 3.11 ou plus récent (`python3 --version`)
- Un webhook Discord par recherche

## Installation

```bash
git clone https://github.com/Atlusi/Vinted-PokemonETB.git vinted-bot
cd vinted-bot
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Toutes les dépendances sont épinglées à une version exacte dans
`requirements.txt`.

## Configuration

```bash
cp config.example.json config.json
```

Réglages généraux (facultatifs) :

| Champ            | Défaut | Description |
|------------------|--------|-------------|
| `scan_interval`  | `67`   | Secondes entre deux scans (minimum 30, ±15 s d'aléatoire) |
| `excluded_words` | `DEFAULT_EXCLUDED_WORDS` dans `bot.py` | Mots qui font rejeter une annonce (langue étrangère, autre produit). Remplace la liste par défaut. |

`searches` : liste des recherches (au moins une).

| Champ               | Obligatoire | Description |
|---------------------|-------------|-------------|
| `keyword`           | oui | Texte de recherche envoyé à Vinted. Unique : il identifie la recherche dans `seen.db`. |
| `min_price`, `max_price` | oui | Fourchette de prix en euros |
| `webhook_url`       | oui | URL du webhook Discord |
| `required_keywords` | non | Au moins un de ces mots doit apparaître dans le titre |
| `good_price`        | non | Prix jusqu'auquel l'alerte est verte plutôt qu'orange |

Les mots sont comparés en mots entiers, sans tenir compte des majuscules ni
des accents : `pokemon` reconnaît « Pokémon », et `eng` ne rejette pas
« rangement ». Un « s » final est accepté (`figurine` reconnaît « figurines »).

Le bot valide `config.json` au démarrage. En cas d'erreur (champ manquant,
mauvais type, clé inconnue), il s'arrête et liste toutes les erreurs dans
`bot_error.log`, sans jamais y écrire d'URL de webhook.

`config.json` contient des URLs de webhook : il est ignoré par Git et ne doit
pas être commité.

## Lancer le bot

Dans un terminal :

```bash
source venv/bin/activate
python3 bot.py           # Ctrl+C pour arrêter
python3 bot.py --debug   # affiche chaque annonce et la raison d'un rejet
```

En arrière-plan avec launchd :

1. Dans `com.vintedbot.app.plist`, remplacer `TON_NOM_UTILISATEUR` par le nom
   d'utilisateur macOS (`whoami`).
2. Installer et démarrer le service :

```bash
cp com.vintedbot.app.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.vintedbot.app.plist
```

launchd démarre le bot à l'ouverture de session et le relance s'il s'arrête.
Pour l'arrêter : `launchctl unload ~/Library/LaunchAgents/com.vintedbot.app.plist`.
Le bot reçoit alors `SIGTERM` et s'arrête proprement. Après une modification
de `config.json`, il faut redémarrer le service (`unload` puis `load`).

## Logs

| Fichier         | Contenu |
|-----------------|---------|
| `bot.log`       | Activité normale (niveau INFO et plus) |
| `bot_error.log` | Avertissements et erreurs seulement (WARNING et plus) |
| `launchd.log`   | Ce que Python ne peut pas loguer lui-même (crash au démarrage). Normalement vide. |

`bot.log` et `bot_error.log` tournent à 5 Mo, et les 3 derniers fichiers sont
conservés.

## Données

`seen.db` (SQLite, ignoré par Git) contient une ligne par couple
(recherche, annonce) : dernier prix vu, alerte envoyée ou non. Le schéma est
versionné avec `PRAGMA user_version`. Au démarrage, une ancienne base est
migrée automatiquement, dans une seule transaction, après une copie de
sauvegarde dans `seen.db.bak`.

## Limites connues

- **Blocage Cloudflare.** En décembre 2026, la page d'accueil de Vinted renvoie
  `403` avec `cf-mitigated: challenge` aux clients HTTP qui ne sont pas des
  navigateurs, même depuis une connexion résidentielle. `vinted_scraper` ne
  peut plus ouvrir de session, et le bot ne reçoit plus d'annonces. Les
  contournements possibles (imitation de navigateur, navigateur automatisé,
  proxies) ont été écartés volontairement. L'état du problème se suit dans les
  issues de [vinted_scraper](https://github.com/Giglium/vinted_scraper/issues).
- **Pas de filtre par pays.** Le modèle de données de `vinted_scraper`
  n'expose pas de pays. La réponse brute de Vinted n'a pas pu être inspectée
  avant le blocage, donc ce filtre n'a pas été implémenté.
- **Pas de ville dans l'alerte.** Le modèle de `vinted_scraper` n'a pas de
  champ ville, et l'ancienne version de l'alerte affichait toujours
  « Localisation inconnue ». Le champ a été retiré.
- **Baisses de prix.** Vinted filtre déjà par prix côté serveur et trie par
  date. Une annonce dont le prix baisse n'est réévaluée que si elle réapparaît
  dans les résultats.
- **« ETB » doit être un mot séparé.** « ETB151 » n'est pas reconnu, ni
  « Elite Trainer Box » ou « Coffret Dresseur d'Élite » écrits en entier.

## Questions fréquentes

**`ModuleNotFoundError: No module named 'vinted_scraper'`**
Le venv n'est pas activé ou les dépendances ne sont pas installées :
`source venv/bin/activate && pip install -r requirements.txt`.

**`config.json introuvable`**
Copier `config.example.json` vers `config.json` et le remplir.

**`Session Vinted refusée (... 403 ...)` dans `bot_error.log`**
Voir [Limites connues](#limites-connues). Le bot réessaie après 1, 2, 4…
minutes, jusqu'à 30 minutes entre deux essais.

**Toutes les recherches renvoient une erreur 404**
Vinted a changé son API. Vérifier si une nouvelle version de `vinted-scraper`
existe, lire ses notes de version, mettre à jour le numéro dans
`requirements.txt`, puis relancer `pip install -r requirements.txt`.

**Aucune alerte n'arrive sur Discord**
Vérifier `bot_error.log` : un message `Erreur webhook Discord : HTTP 404`
indique un webhook supprimé ou une URL incorrecte.

## Licence

GPL-3.0, voir [LICENSE](LICENSE).
