# 12 — Guide terrain, formation et remise

## Guide terrain (ingénieur) — 1 page
1. **Installer l'app** : ouvrir l'adresse dans Safari/Chrome → « Installer » (ou Partager → Sur l'écran d'accueil).
2. **Mes dossiers** → ouvrir le site affecté → **Saisie**.
3. Naviguer par **thème** ; filtre « À traiter » pour les contrôles en attente.
4. Pour chaque contrôle : appréciation (défaut « Non vérifié »), mode, constat, mesures, **photo** (légende, zone). Les manques s'affichent en liste.
5. « Insuffisant » / « À améliorer » → priorité + action. **P1 = alerte immédiate** : prévenir le contact et noter la mesure conservatoire.
6. Indicateur **Enregistré / En cours / À renvoyer** : en cas de coupure, la saisie est conservée et renvoyée seule ; ne pas ressaisir.
7. **Soumettre** quand la liste des manquants est vide.

## Plan de formation (½ journée par profil)
| Profil | Contenu | Durée |
|---|---|---|
| Ingénieur | Guide terrain, saisie mobile, photos, actions, resoumission | 1 h 30 |
| Relecteur | Affectation, relecture, demandes de compléments, validation, publication, synthèses | 2 h |
| Admin | Comptes, 2FA, catalogue/import, formules, modèles, sauvegarde/restauration | 1 h 30 |

## Dossier de remise (checklist)
- [ ] Code source back + front (dépôt) et `docs/01`–`12`
- [ ] Schéma de base (`docs/01`, migrations) et OpenAPI (`/api/schema/`)
- [ ] Procédure de déploiement (`docker-compose.yml`, `deploy/`) et de restauration (`docs/08`, `deploy/restore-drill.sh`)
- [ ] Modèles Word et charte (à remplacer par ceux du cabinet)
- [ ] Classeur modèle téléchargeable (`GET /imports/template/`) + correspondance (`docs/04`)
- [ ] Registre de tests (`docs/11`) + dernier journal `docs/recette-*.log`
- [ ] Clés/secrets remis par canal sécurisé (jamais dans le dépôt)
