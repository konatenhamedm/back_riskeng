# 10 — Guide d'utilisation de l'API

Base : `/api/v1/` — index navigable : `GET /api/v1/` — documentation interactive : `/api/docs/` (Swagger) et `/api/redoc/` (test/dev).

## Démarrage en 3 commandes
```sh
# 1. Se connecter
curl -s -X POST localhost:8000/api/v1/auth/login/ -H 'Content-Type: application/json' \
  -d '{"email":"relecteur@riseing.test","password":"Password_Demo_1"}'      # → {"access": "...", "refresh": "..."}
# 2. Appeler une ressource
curl -s localhost:8000/api/v1/missions/ -H "Authorization: Bearer $ACCESS"
# 3. Renouveler le jeton
curl -s -X POST localhost:8000/api/v1/auth/token/refresh/ -H 'Content-Type: application/json' -d '{"refresh":"..."}'
```

## Conventions (identiques partout)
| Sujet | Règle |
|---|---|
| Format | JSON ; dates ISO 8601 ; montants en **chaînes décimales** (`"1250000.00"`) ; identifiants UUID |
| Listes | `{count, next, previous, results}` · `?page=` · `?page_size=` (max 500) · `?search=` |
| Erreurs | `{"detail": "message lisible", "code": "code_stable"}` ; erreurs de champ : `{champ: ["message"]}` |
| Statuts | 200/201 OK · 400 saisie invalide · 401 non connecté · 403 interdit · 404 introuvable · **409 modification concurrente** · 422 règle métier |
| Rejeu sûr | en-tête `X-Client-Mutation: <uuid>` : renvoyer la même requête ne crée pas de doublon (réponse `X-Replayed: true`) |
| Concurrence | chaque objet porte `version` ; renvoyez-la à la modification, 409 si quelqu'un est passé avant |
| Valeurs manquantes | `null` = « À compléter » ; `0` est une vraie valeur |
| Fichiers | upload multipart ; téléchargement par URL authentifiée (jamais publique) |

## Ressources principales
`auth` · `directory` (organisations, sites, contacts) · `missions` (dossiers, affectations, visites) · `catalogue` · `inspection` (contrôles) · `evidence` (preuves) · `actions` · `valuation` (capitaux) · `pe` · `protection` · `formulas` · `reporting` (rapports Word/PDF) · `quality` (tableaux de bord) · `imports` (classeur Excel, `GET imports/template/`) · `ops` (export de réversibilité).
Les droits sont vérifiés **côté serveur** à chaque appel (rôle + périmètre de mission).
