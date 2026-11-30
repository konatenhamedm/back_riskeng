# 03 — Plan d'implémentation par étapes

Calendrier cible : démarrage visites **15/01/2027** (lots 0–5 = MVP testable), solde livré ensuite.
Convention de chaque étape : *backend (domain → application → infrastructure → interfaces) + tests*, puis *front*, puis *recette*.

## Étape 0 — Initialisation (✅ faite par cette session)
- Backend Django/DRF Clean Architecture, PostgreSQL, JWT, `common`, `accounts` (User + login + me), squelette de tous les contextes.
- Front Vite + TanStack Router/Query + Tailwind 4 : login, shell protégé, garde de rôles, client API avec refresh.
- Docs 01/02/03.

## Étape 1 — Comptes, droits, audit (S1) ✅ faite
Invitations, réinitialisation de mot de passe (lien temporaire), verrouillage tentatives, révocation de session (`session_epoch`), 2FA TOTP admin, `AuditLog` + middleware/service, droit de signature. Écrans : utilisateurs, profil. **Tests** : permissions par rôle.

## Étape 2 — Annuaire & missions (S1–S2) ✅ faite
`Organization`, `Site`, `Contact`, `Mission`, `MissionOrganization`, `MissionSite`, `Visit`, `PriorityScale`. Affectation d'ingénieur, **permission par objet** (R02 : API + fichiers). Écrans : tableau des missions, fiche mission, fiche site, création d'un 6ᵉ site. **Recette R01 (partielle), R02**.

## Étape 3 — Catalogue & import du classeur (S2) ✅ faite (hors validation sur le vrai classeur)
`Theme`, `ActivityModule`, `QuestionnaireVersion`, `Question`, gel de version au dossier. **Import Excel** (prévisualisation, erreurs feuille/ligne/champ, idempotence `LegacyIdMap`). Livrer la correspondance onglet/champ/règle/test. **R08 (import)**.

## Étape 4 — Visite terrain (S3–S4) ✅ faite (R03 et R04 partiel ; action liée et alerte P1 complètes à l'étape 5)
`Control`, `Measurement`, `Zone`, domaine de complétude (Q1), preuves (`Evidence`, upload privé, scan, restriction, `client_uuid`), `ClientMutation`, concurrence optimiste (409). Front mobile-first : thèmes, questions en attente, indicateur Enregistré/En cours/À renvoyer, file de renvoi. **R03, R04 (partiel)**.

## Étape 5 — Actions (S4) ✅ faite (R04 complète)
`Action` + liaisons, barème, alerte P1, retards, reports, clôture vérifiée. **R04 complète**.

## ▶ Jalon MVP — Démo mono-site (avant 15/01/2027)

## Étape 6 — Capitaux, PE, scénarios (S5–S6) ✅ faite (R05, R06) — avec formules paramétrables (docs/05)
Moteur de formules **paramétrables depuis l'interface** (`apps/formulas`) + C1–C8 comme formules d'origine + tests **R05/R06**, inventaires, rapprochement, marge, scénarios (principal, alternatif, commun), autonomie en eau. Relevés de protection, sinistres et entretiens livrés ensuite (`/protection/checks|claims|interviews`, repris dans le rapport Word/PDF).

## Étape 7 — Workflow de validation & rapports (S6–S8) ✅ faite (R01, R07)
Machine d'états du dossier, limites acceptées, snapshot, modèles Word, génération DOCX + PDF, synthèse partielle/définitive, cachets, exclusion des preuves restreintes, versionnage, dépôt Word modifié. **R01 complète, R07**.

## Étape 8 — Tableaux de bord & qualité (S8) ✅ faite
Vues cabinet/mission/site, filtres, numérateurs/dénominateurs, graphiques, drill-down, contrôle qualité (anomalies).

## Étape 9 — Reprise/restitution & exploitation (S9) ✅ faite (voir docs/08)
Export de réversibilité, sauvegarde/restauration (script + test), environnements test/prod, CI/CD, mesure du temps de génération 5 sites, RPO/RTO. **R08 complète**.

## Étape 10 — Options
Hors-ligne complet chiffré (IndexedDB + sync), portail client externe chiffré.

## Étape 11 — Recette & mise en service
Démo mono-site, démo multi-sites, recette R01–R08 (écran + Word + PDF), formation, guide terrain, registre de tests, remise (code, schéma, procédures).

## Tableau de suivi
| Étape | Contenu | Recettes | Statut |
|---|---|---|---|
| 0 | Init back/front | — | ✅ |
| 1 | Comptes/audit | — | ✅ |
| 2 | Missions | R01p, R02 | ✅ |
| 3 | Catalogue/import | R08p | ✅ (import Excel à valider sur le vrai classeur) |
| 4 | Visite | R03, R04p | ✅ |
| 5 | Actions | R04 | ✅ |
| 6 | Calculs + relevés | R05, R06 | ✅ (protections, sinistres, entretiens ajoutés après coup) |
| 7 | Rapports | R01, R07 | ✅ (modèle Word/charte du cabinet à valider) |
| 8 | Dashboards | — | ✅ |
| 9 | Reprise/ops, PWA, charte, API | R08 | ✅ (hébergeur, RPO/RTO et rétention à valider) |
| 10 | Options (portail client, hors-ligne chiffré) | EF-4.6, EF-9.3 | ✅ livré (voir docs/13) — à éprouver sur appareils réels |
| 11 | Recette | R01–R08 | 🟡 registre, script et guide prêts ; recette écran/Word/PDF à jouer avec le cabinet |
