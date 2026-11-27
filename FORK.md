# Fork Frulko d'icloudpd

Branche `frulko` = icloudpd officiel + nos ajouts. Image : `ghcr.io/frulko/icloudpd:latest`
(construite par `.github/workflows/fork-image.yml` à chaque push sur `frulko`).

## Ajouts

| Option | Branche | Rôle |
|---|---|---|
| `--deleted-directory X` | `deleted-directory` | Avec `--auto-delete`, déplace les fichiers des photos passées dans « Supprimés récemment » vers `X` (même arborescence, jamais d'écrasement) au lieu de les effacer. |
| `--metadata-db X` | `metadata-db` | Base SQLite `X` qui reflète iCloud : albums (dossiers compris), albums intelligents (Favoris, Vidéos, Live, Captures…), type, favori, état supprimé, reliée aux fichiers téléchargés. Mise à jour en fin de passage. |

## Suivre l'officiel

```sh
git fetch upstream
git switch frulko && git merge upstream/master   # puis tests : .venv/bin/pytest -n 8 tests
git push origin frulko                            # reconstruit l'image
```

Chaque idée = une branche partant de `upstream/master` (proposable en PR à l'officiel), fusionnée dans `frulko`.

La base `--metadata-db` prépare Immich : bibliothèque externe en lecture seule sur `Sync/iCloud`,
puis un script qui applique albums (par `albums.id`), favoris et suppressions via l'API Immich.

### Requêtes utiles (`sqlite3 icloud-metadata.sqlite`)

```sql
-- fichiers d'un album
SELECT f.path FROM albums al JOIN album_assets aa ON aa.album_id = al.id JOIN files f USING (asset_id)
WHERE al.name = 'Vacances';
-- albums d'un fichier
SELECT al.name FROM files f JOIN album_assets aa USING (asset_id) JOIN albums al ON al.id = aa.album_id
WHERE f.path = '2024/07/14/IMG_0001.HEIC';
-- photos plus dans iCloud mais encore sur le NAS
SELECT f.path, a.deleted_at FROM assets a JOIN files f ON f.asset_id = a.id WHERE a.in_icloud = 0;
```
