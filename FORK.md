# Fork Frulko d'icloudpd

Branche `frulko` = icloudpd officiel + nos ajouts. Image : `ghcr.io/frulko/icloudpd:latest`
(construite par `.github/workflows/fork-image.yml` à chaque push sur `frulko`).

## Ajouts

| Option | Branche | Rôle |
|---|---|---|
| `--deleted-directory X` | `deleted-directory` | Avec `--auto-delete`, déplace les fichiers des photos passées dans « Supprimés récemment » vers `X` (même arborescence, jamais d'écrasement) au lieu de les effacer. |

## Suivre l'officiel

```sh
git fetch upstream
git switch frulko && git merge upstream/master   # puis tests : .venv/bin/pytest -n 8 tests
git push origin frulko                            # reconstruit l'image
```

Chaque idée = une branche partant de `upstream/master` (proposable en PR à l'officiel), fusionnée dans `frulko`.
