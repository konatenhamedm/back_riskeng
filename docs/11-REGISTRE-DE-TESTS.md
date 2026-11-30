# 11 — Registre de tests de recette R01–R08

Rejouer : `./scripts_recette.sh` (journal horodaté dans `docs/`). Suite complète : `python manage.py test apps` (265+ tests).
Colonnes **Écran / Word / PDF** : vérification manuelle en démo (cocher, dater, initialer) ; la colonne **Auto** est prouvée par les tests.

| Réf. | Scénario (cahier des charges) | Tests automatisés | Écran | Word | PDF | Statut |
|---|---|---|---|---|---|---|
| **R01** | Client à site unique : création sans groupe, saisie, validation, rapport limité au site | `reporting.R01SingleSiteTests` (flux complet, fichiers figés + empreintes, règles de publication, immuabilité) | ☐ | ☐ | ☐ | Auto ✅ |
| **R02** | Campagne de 5 sites, 2 ingénieurs : chacun ne voit que ses sites, y compris par URL directe et pièces jointes | `missions.CampaignScopeTests`, `evidence.R02AttachmentAccessTests` | ☐ | n/a | n/a | Auto ✅ |
| **R03** | Photo depuis tablette, coupure réseau, relance : une seule preuve sur le bon contrôle | `evidence.R03FieldWorkTests` (renvoi sans doublon, multi-contrôles, uuid non réutilisable) | ☐ | ☐ | ☐ | Auto ✅ |
| **R04** | « Insuffisant »/P1 : action obligatoire, alerte immédiate + mesure conservatoire, retards, clôture vérifiée | `inspections.test_domain`, `actions.*` (création/alerte, intervention partagée, retards, suivi, droits) | ☐ | ☐ | ☐ | Auto ✅ |
| **R05** | Valeur d'un bâtiment, écart, poste incomplet = « À compléter », 0 ≠ vide | `valuation.R05Tests`, `formulas` (cas d'essai) | ☐ | ☐ | ☐ | Auto ✅ |
| **R06** | PE par périodes, trou/chevauchement signalés, total non validable si période manquante, scénario | `business_interruption.R06Tests` | ☐ | ☐ | ☐ | Auto ✅ |
| **R07** | 3 sites sur 5 publiés : synthèse partielle nommant les 2 en attente ; photo restreinte absente ; clôture ultérieure sans effet sur le publié ; nouvelle édition | `reporting.R07Tests` | ☐ | ☐ | ☐ | Auto ✅ |
| **R08** | Réimport du jeu pilote sans doublon ; sauvegarde restaurée en environnement isolé, rapport et preuves ouvrables | `ops.R08ImportTests`, `ops.R08BackupRestoreTests` | ☐ | ☐ | ☐ | Auto ✅ |

## Démonstrations à dérouler (données `seed_demo`)
**Mono-site (P-A)** : `ingenieur1` crée client + établissement + mission → saisie mobile avec photo → soumission → `relecteur` valide → publie → télécharge Word + PDF (aperçu visuel d'abord).
**Multi-sites (P-B)** : campagne `MIS-2027-001` (5 sites, 2 ingénieurs) → publier 3/5 → synthèse partielle (les 2 sites en attente sont nommés) → publier le reste → synthèse définitive. Montrer ensuite le tableau de bord et un drill-down.

## Non couvert / à valider avec le cabinet
- Validation de l'import sur le **vrai classeur Excel** (le jeu pilote est synthétique).
- Modèle Word et charte réels du cabinet (rapports actuellement avec la charte « Horizon » proposée).
- Antivirus ClamAV ; hors-ligne complet et portail client (options, étape 10).
