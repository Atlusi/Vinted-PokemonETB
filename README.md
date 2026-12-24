# Vinted ETB Bot

Surveille Vinted pour des annonces de coffrets Pokémon (ETB) selon des mots-clés,
fourchettes de prix et filtres définis dans `config.json`, et envoie une alerte
Discord (webhook) pour chaque nouvelle annonce correspondante.

## Prérequis

- Python 3.11+
- Un webhook Discord par recherche que tu veux suivre

## Installation

```bash
git clone <url-du-repo> vinted-bot
cd vinted-bot
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Configuration

Copie le fichier d'exemple puis édite-le :

```bash
cp config.example.json config.json
```

Réglages généraux (tous facultatifs) :

| Champ            | Défaut | Description |
|------------------|--------|-------------|
| `scan_interval`  | `67`   | Secondes entre deux scans (minimum 30, avec ±15 s d'aléatoire) |
| `excluded_words` | liste dans `bot.py` (`DEFAULT_EXCLUDED_WORDS`) | Mots qui font rejeter une annonce (langue étrangère, mauvais produit). Si tu la mets, elle **remplace** la liste par défaut. |

`searches` : la liste des recherches (au moins une). Chaque recherche définit :

| Champ               | Obligatoire | Description |
|---------------------|-------------|-------------|
| `keyword`           | oui | Texte de recherche envoyé à Vinted. Doit être unique : il identifie la recherche dans `seen.db`. |
| `min_price` / `max_price` | oui | Fourchette de prix en euros (`min_price` ≤ `max_price`) |
| `webhook_url`       | oui | URL du webhook Discord qui recevra les alertes |
| `required_keywords` | non | Liste de mots-clés dont au moins un doit apparaître dans le titre (mot entier, sans tenir compte des majuscules ni des accents : `pokemon` trouve aussi « Pokémon ») |
| `good_price`        | non | Prix jusqu'auquel l'alerte est verte (bonne affaire), au lieu d'orange. Entre `min_price` et `max_price`. |

Au démarrage, le bot vérifie `config.json`. S'il y a un problème (champ manquant,
mauvais type, clé mal orthographiée…), il s'arrête et écrit la liste des
erreurs dans `bot_error.log`, sans jamais y recopier l'URL d'un webhook.

`config.json` est ignoré par git (`.gitignore`) car il contient des URLs de
webhook réelles — ne le commite jamais.

## Lancer le bot

### Manuellement

```bash
source venv/bin/activate
python3 bot.py
```

Arrêt : `Ctrl+C`.

### En arrière-plan (macOS, launchd)

1. Ouvre `com.vintedbot.app.plist` et remplace toutes les occurrences de
   `TON_NOM_UTILISATEUR` par ton nom d'utilisateur macOS (`whoami`).
2. Copie le fichier et active le service :

```bash
cp com.vintedbot.app.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.vintedbot.app.plist
```

Le bot redémarre automatiquement s'il plante et au reboot du Mac.

Pour l'arrêter :

```bash
launchctl unload ~/Library/LaunchAgents/com.vintedbot.app.plist
```

Après une modification de `config.json`, redémarre le service (unload puis load).

## Logs

```bash
tail -f bot.log        # activité normale (INFO et plus)
tail -f bot_error.log  # avertissements et erreurs seulement (WARNING et plus)
```

- Chaque fichier tourne à 5 Mo, et 3 anciens fichiers sont gardés (`bot.log.1` à `bot.log.3`).
- `launchd.log` ne reçoit que ce que Python ne peut pas loguer lui-même (un crash très précoce). Il reste normalement vide.
- Pour voir le détail de chaque annonce scannée et la raison de son rejet, lance le bot à la main avec `python3 bot.py --debug`.

## Personnaliser

| Ce que tu veux changer                  | Où                                      |
|-------------------------------------------|-------------------------------------------|
| Recherches, prix, mots-clés, webhooks     | `searches` dans `config.json`             |
| Mots exclus des titres (langue, produit)  | `excluded_words` dans `config.json`       |
| Intervalle entre deux scans               | `scan_interval` dans `config.json` (secondes) |

## Questions fréquentes

**Erreur `ModuleNotFoundError: No module named 'vinted_scraper'`**
Le venv n'est pas activé, ou les dépendances ne sont pas installées :
`source venv/bin/activate && pip install -r requirements.txt`.

**`config.json introuvable ! Crée-le d'abord.`**
Copie `config.example.json` vers `config.json` et remplis tes webhooks
(voir Configuration ci-dessus).

**Toutes les recherches renvoient une erreur HTTP 404**
Vinted a changé son API publique. Le bot passe par la librairie
`vinted_scraper`, qui suit ces changements. Les versions sont épinglées dans
`requirements.txt` : regarde si une nouvelle version de `vinted-scraper` existe
(et lis ses notes de version), change le numéro dans `requirements.txt`, puis
relance `pip install -r requirements.txt`.

**`Session Vinted refusée (... 403 ...)` dans `bot_error.log`**
La protection anti-bot de Vinted (Cloudflare) refuse la requête. Le bot ne
plante pas : il réessaie après 1, 2, 4… minutes (30 minutes au maximum).
Il ne cherche volontairement pas à contourner cette protection. Si le blocage
dure, regarde les issues de [vinted_scraper](https://github.com/Giglium/vinted_scraper/issues).

**Aucune alerte n'arrive sur Discord alors que le bot tourne**
Vérifie dans `config.json` que `webhook_url` est bien rempli (pas de `...`
dedans) et que l'URL est valide. Regarde `bot_error.log` pour un message
`Erreur webhook Discord`.

**Le bot tourne mais aucune annonce ne passe les filtres**
Arrête le service, puis lance `python3 bot.py --debug` dans un terminal :
chaque annonce scannée s'affiche avec la raison de son rejet (`ETB absent
du titre`, `prix hors fourchette`, `mot exclu`, `aucun mot-clé obligatoire
trouvé`). Ajuste `config.json` en conséquence.

**Le bot s'arrête quand je ferme le Terminal**
Utilise la version en arrière-plan (launchd), voir plus haut — sinon le
processus se termine avec la session du Terminal.
