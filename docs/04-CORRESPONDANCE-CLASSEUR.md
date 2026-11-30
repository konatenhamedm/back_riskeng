# 04 — Correspondance classeur Excel ↔ application

> **Statut : provisoire.** Le classeur `RISEING_GNA_Checklist_Terrain_5_Sites_2027(1).xlsx` n'a pas été fourni.
> Cette table est établie à partir de l'annexe du cahier des charges. Les en-têtes réels, listes et formules
> seront relevés au premier import et reportés dans la colonne « Statut ». Livrable attendu (CdC §6) :
> onglet / champ applicatif / règle / contrôle de recette.

## Modèle officiel à respecter
Un classeur modèle est téléchargeable dans l'application (**Catalogue › Modèle de classeur** ou **Import du classeur › Télécharger le modèle**), API : `GET /api/v1/imports/template/?kind=ALL|CATALOGUE|SITES`.
- Feuilles : `LISEZ-MOI` (règles), `Checklist`, `Sites`, `Listes` (thèmes/modules existants, modes admis). Les feuilles supplémentaires sont ignorées.
- En-têtes en 1re ligne ; colonnes obligatoires marquées d'un `*` ; aide en commentaire de cellule ; liste Oui/Non sur « Obligatoire ».
- Lignes d'exemple préfixées `#` : ignorées à l'import. Un test garantit qu'un modèle rempli s'importe sans erreur.
- Version du modèle : 1.0 (à incrémenter si les en-têtes changent).

## Importeur (étape 3)
- Entrée : `.xlsx`, `POST /api/v1/imports/jobs/` (aperçu, **aucune écriture métier**) puis `POST …/{id}/apply/`.
- Colonnes reconnues par **alias d'en-têtes** (insensibles à la casse et aux accents) — voir `apps/imports/domain/spec.py` ; la ligne d'en-têtes est cherchée dans les 15 premières lignes (titres tolérés).
- Erreurs localisées **feuille / ligne Excel / champ** ; doublons dans le fichier détectés ; avertissements non bloquants (ex. mode inconnu).
- **Relance sans doublon** : table `LegacyIdMap(feuille, clé) → objet`. Un fichier identique → 0 création ; une ligne modifiée → mise à jour.
- **Lignes vierges préallouées** (aucun contenu hors code/thème/module) : ignorées et comptées, jamais importées.
- Le catalogue importé arrive dans un **brouillon** ; s'il a été publié, un changement exige un nouveau brouillon (409).

## Table de correspondance

| Onglet | Champ classeur (alias reconnus) | Champ applicatif | Règle | Recette | Statut |
|---|---|---|---|---|---|
| Checklist | Code / Id / Réf / N° | `Question.code` | unique par version, obligatoire | R08 | ✅ importé |
| Checklist | Thème / Catégorie / Domaine | `Theme` (code = slug) | créé si absent, obligatoire | R08 | ✅ |
| Checklist | Activité / Module | `ActivityModule` | vide ou « commune » ⇒ question commune | R08 | ✅ |
| Checklist | Question / Libellé / Contrôle | `Question.label` | obligatoire | R08 | ✅ |
| Checklist | Consigne / Guide (onglet Guide) | `Question.guidance` | — | — | ✅ (Guide : à confirmer) |
| Checklist | Vérification attendue | `Question.expected_checks` | — | — | ✅ |
| Checklist | Mode de vérification | `Question.allowed_modes` | entretien/déclar.→déclaration d'entretien ; observ.→observation directe ; essai/test/mesure→essai documenté | R04 | ✅ |
| Checklist | Obligatoire | `Question.is_required` | oui par défaut | — | ✅ |
| Sites | Code / Id | `LegacyIdMap` (clé) | sinon clé = nom + ville | R08 | ✅ |
| Sites | Site / Nom / Établissement | `Site.name` | non unique (homonymes distincts) | R08 | ✅ |
| Sites | Adresse, Ville, Activité | `Site.address/city/activity` | — | R08 | ✅ |
| Sites | Société exploitante | `Organization` → `Site.operating_company` | créée si absente | R08 | ✅ |
| Parametres | contacts, dates, barèmes | `Contact`, `Mission`, `PriorityScale` | — | R01 | ⬜ à relever |
| Actions | recommandations, budgets | `Action` (étape 5) | — | R04 | ⬜ étape 5 |
| Documents • Photos • Entretiens | | `DocumentRequest`, `Evidence`, `Interview` (étape 4) | — | R03 | ⬜ étape 4 |
| Batiments • Equipements • Stocks | | `Building`, `Equipment`, `StockItem` (étape 6) | — | R05 | ⬜ étape 6 |
| Capitaux | | `CapitalReconciliation` | écart = déclaré − évalué | R05 | ⬜ étape 6 |
| Activite_PE • Dependances | | `InsuranceMargin`, `SiteDependency` | — | R06 | ⬜ étape 6 |
| Scenarios • PE_detail | | `Scenario*` | PE = (CA att − CA rés) × taux − éco + frais | R06 | ⬜ étape 6 |
| Protections • Sinistres | | `ProtectionCheck`, `ClaimHistory` | — | — | ⬜ étape 6 |
| Controle_qualite • Tableau_de_bord | | vues calculées | — | — | ⬜ étape 8 |

## À faire à réception du classeur
1. Lancer un aperçu sur chaque feuille importable ; ajouter les alias manquants dans `spec.py`.
2. Compléter les colonnes « Champ classeur » avec les en-têtes réels et relever les formules des onglets de calcul.
3. Rejouer R08 (réimport, effectifs, absence de doublons) sur le jeu pilote.
