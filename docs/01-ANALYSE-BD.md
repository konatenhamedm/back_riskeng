# 01 — Analyse de la base de données (RISE'ING — Logiciel de visite de risques)

> Source : *Cahier des charges RISE'ING Consulting* (28/11/2026). Cible : PostgreSQL 16, Django 6 / DRF, Clean Architecture.
> Limite : le classeur `RISEING_GNA_Checklist_Terrain_5_Sites_2027(1).xlsx` n'a pas été fourni ; les 20 onglets sont déduits de l'annexe du cahier des charges. Le dictionnaire onglet → champ → règle → contrôle de recette sera finalisé dès réception (cf. §9).

## 1. Décisions structurantes

| # | Décision | Justification (CdC) |
|---|---|---|
| D1 | **Mono-tenant** (un seul cabinet). Pas de `tenant_id`. Le cloisonnement se fait par **affectation** (mission / dossier de site), pas par entreprise. | §1 profils, R02 (refus hors affectation) |
| D2 | **UUID** comme clé primaire de toutes les entités métier (identifiant stable, génération côté client possible pour le hors-ligne). | §1 « identifiant stable », R03 sans doublon |
| D3 | **Montants en `Decimal`** (`NUMERIC(20,4)`), arrondi à l'affichage uniquement. Devise FCFA par défaut, `currency` + `fx_rate` portés par la ligne. Un **0 saisi ≠ NULL** (NULL = « À compléter »). | §4 |
| D4 | **Questionnaire versionné et figé** par dossier de site ; une modification du catalogue ne s'applique qu'aux nouveaux dossiers. | §2 |
| D5 | **Rapport publié = instantané immuable** (`snapshot` JSONB + fichiers DOCX/PDF) ; aucune FK « vivante » ne le modifie après coup. | §5, R07 |
| D6 | **Concurrence optimiste** : colonne `version` (int) sur les lignes saisies sur le terrain ; conflit → HTTP 409 + arbitrage. | §2 sauvegarde |
| D7 | **Idempotence** : `client_uuid` unique sur preuves/contrôles/actions saisis hors-ligne ; table `ClientMutation` pour les envois rejoués. | R03 |
| D8 | **Rôles d'organisation au niveau mission** (table de liaison), jamais sur l'organisation. | §1 |
| D9 | **Calculs dans la couche `domain`** (fonctions pures testées), la base ne stocke que les entrées + résultats « figés » à la validation. | §4, R05/R06 |
| D10 | **Journal d'audit** append-only. | §6 |

## 2. Contextes métier (apps Django) et propriété des tables

| App | Contexte | Tables principales |
|---|---|---|
| `common` | Noyau transverse | (aucune table métier) rôles, permissions, erreurs, pagination, `ClientMutation` |
| `accounts` | Comptes & accès | `User`, `Invitation`, `AuditLog`* |
| `directory` | Annuaire | `Organization`, `Site`, `Contact` |
| `missions` | Mission & dossiers | `Mission`, `MissionOrganization`, `MissionSite` (dossier de site), `Visit`, `VisitParticipant`, `SiteDependency`, `PriorityScale` |
| `questionnaires` | Catalogue de contrôles | `Theme`, `ActivityModule`, `QuestionnaireVersion`, `Question` |
| `inspections` | Saisie terrain | `Zone`, `Control` (contrôle renseigné), `Measurement`, `Interview`, `AcceptedLimit` |
| `evidence` | Preuves & pièces | `Evidence`, `EvidenceControl`, `DocumentRequest` |
| `actions` | Recommandations | `Action`, `ActionControl`, `ActionPostponement`, `ActionPriorityDecision` |
| `valuation` | Capitaux | `Building`, `Equipment`, `StockItem`, `CapitalReconciliation` |
| `business_interruption` | PE & scénarios | `InsuranceMargin`, `Scenario`, `ScenarioDamage`, `ScenarioPeriod`, `ScenarioSite` |
| `protection` | Protections & sinistres | `ProtectionCheck`, `ClaimHistory`, `WaterAutonomyCheck` |
| `reporting` | Rapports | `ReportTemplate`, `Report`, `ReportSite`, `ReportFile`, `ReportEditorial`, `Stamp` |
| `quality` | Contrôle qualité / dashboards | (vues calculées ; pas de table, sauf `AcceptedLimit` dans `inspections`) |
| `imports` | Reprise Excel | `ImportJob`, `ImportRowError`, `LegacyIdMap` |

\* `AuditLog` est dans `accounts` pour l'instant ; extractible en app `audit` si le volume l'impose.

## 3. Modèle conceptuel (ERD)

```mermaid
erDiagram
    USER ||--o{ MISSION : "responsable"
    USER ||--o{ MISSION_SITE : "ingénieur affecté"
    ORGANIZATION ||--o{ SITE : "société exploitante"
    ORGANIZATION ||--o{ MISSION_ORGANIZATION : "rôle par mission"
    MISSION ||--o{ MISSION_ORGANIZATION : ""
    MISSION ||--o{ MISSION_SITE : "sélection de sites"
    SITE ||--o{ MISSION_SITE : "revient dans missions"
    MISSION ||--|| PRIORITY_SCALE : "barème"
    MISSION_SITE ||--o{ VISIT : ""
    VISIT ||--o{ VISIT_PARTICIPANT : ""
    MISSION ||--o{ SITE_DEPENDENCY : "dépendance explicite"
    QUESTIONNAIRE_VERSION ||--o{ QUESTION : ""
    THEME ||--o{ QUESTION : ""
    ACTIVITY_MODULE ||--o{ QUESTION : ""
    MISSION_SITE }o--|| QUESTIONNAIRE_VERSION : "figée"
    MISSION_SITE ||--o{ ZONE : ""
    MISSION_SITE ||--o{ CONTROL : ""
    QUESTION ||--o{ CONTROL : ""
    CONTROL ||--o{ MEASUREMENT : ""
    CONTROL }o--o{ EVIDENCE : "EvidenceControl"
    CONTROL }o--o{ ACTION : "ActionControl"
    MISSION_SITE ||--o{ EVIDENCE : ""
    MISSION_SITE ||--o{ DOCUMENT_REQUEST : ""
    MISSION_SITE ||--o{ ACTION : ""
    ACTION ||--o{ ACTION_POSTPONEMENT : ""
    ACTION ||--o{ ACTION_PRIORITY_DECISION : ""
    MISSION_SITE ||--o{ BUILDING : ""
    MISSION_SITE ||--o{ EQUIPMENT : ""
    MISSION_SITE ||--o{ STOCK_ITEM : ""
    MISSION_SITE ||--o{ CAPITAL_RECONCILIATION : "par catégorie"
    MISSION_SITE ||--o| INSURANCE_MARGIN : ""
    MISSION_SITE ||--o{ SCENARIO : ""
    SCENARIO ||--o{ SCENARIO_DAMAGE : ""
    SCENARIO ||--o{ SCENARIO_PERIOD : "PE par période"
    SCENARIO ||--o{ SCENARIO_SITE : "scénario commun"
    MISSION_SITE ||--o{ PROTECTION_CHECK : ""
    SITE ||--o{ CLAIM_HISTORY : ""
    MISSION_SITE ||--o{ INTERVIEW : ""
    REPORT_TEMPLATE ||--o{ REPORT : ""
    REPORT ||--o{ REPORT_SITE : "sites inclus / en attente"
    REPORT ||--o{ REPORT_FILE : "DOCX / PDF"
    REPORT ||--o{ REPORT_EDITORIAL : "avis ingénieur / relecteur"
```

## 4. Dictionnaire des tables

Colonnes communes à toutes les tables : `id UUID PK`, `created_at`, `updated_at`, `created_by FK User NULL`. Lignes de terrain : `+ version INT`, `+ client_uuid UUID UNIQUE NULL`.

### 4.1 Comptes (`accounts`)
**User** — `email UNIQUE`, `first_name`, `last_name`, `phone`, `role` ∈ {`ADMIN`, `REVIEWER` (responsable/relecteur), `ENGINEER`}, `is_active`, `can_sign_technical_opinion BOOL` (le rôle admin seul ne signe pas — §1), `signature_name`, `mfa_enabled`, `mfa_secret` (chiffré), `failed_login_count`, `locked_until`, `session_epoch INT` (incrémenté à la désactivation → révocation des sessions).
**Invitation** — `email`, `role`, `token_hash`, `expires_at`, `accepted_at`, `invited_by`.
**AuditLog** — `occurred_at`, `actor FK User NULL`, `action` (LOGIN, ROLE_CHANGE, VALIDATE, VALUE_EDIT, PUBLISH, DOWNLOAD_SENSITIVE…), `object_type`, `object_id`, `before JSONB`, `after JSONB`, `ip`, `user_agent`. *Aucun UPDATE/DELETE applicatif.*

### 4.2 Annuaire (`directory`)
**Organization** — `name`, `legal_form`, `registration_no`, `address`, `country`, `notes`. Pas de rôle ici (D8).
**Site** — `permanent_code UNIQUE` (ex. `SITE-000123`), `name` (**non unique** : deux établissements homonymes restent distincts), `address`, `city`, `country`, `gps`, `activity` (texte + FK `ActivityModule` NULL), `operating_company FK Organization`. Une société → N sites.
**Contact** — `organization FK NULL`, `site FK NULL`, `name`, `function`, `email`, `phone` (CHECK au moins l'un des deux FK).

### 4.3 Missions (`missions`)
**Mission** — `reference UNIQUE`, `object`, `mandant FK Organization`, `insured FK Organization`, `start_date`, `end_date` (CHECK ≥), `manager FK User` (responsable), `status` ∈ {`DRAFT`,`ACTIVE`,`CLOSED`}, `priority_scale FK`, `parent_mission FK NULL` (duplication de structure pour nouvelle campagne), `is_multi_site BOOL`, `cutoff_date`.
**MissionOrganization** — `mission`, `organization`, `role` ∈ {`MANDANT`,`INSURER`,`BROKER`,`INSURED_GROUP`,`OPERATING_COMPANY`}. UNIQUE(mission, organization, role).
**PriorityScale** (barème configurable, §3) — `name`, + lignes `PriorityScaleLevel(priority P1..P4, label, color, target_days, requires_same_day_alert)`. Valeurs initiales : P1=0 j, P2=30, P3=90, P4=180.
**MissionSite** (= *dossier de site*) — `mission`, `site`, UNIQUE(mission, site), `engineer FK User NULL`, `status` ∈ {`PREPARATION`,`IN_PROGRESS`,`SUBMITTED`,`TO_COMPLETE`,`VALIDATED`,`PUBLISHED`}, `questionnaire_version FK` (figée à la création), `selected_in_scope BOOL`, `submitted_at`, `validated_at`, `validated_by`, `retained_report_version`, `carried_over_from FK MissionSite NULL` (nouvelle visite : historique conservé).
**Visit** — `mission_site`, `visited_on DATE`, `restrictions TEXT`, `status`, `is_reprise BOOL`. **VisitParticipant** — `visit`, `name`, `function`, `organization`, `user FK NULL`.
**SiteDependency** — `mission`, `from_site`, `to_site` (CHECK ≠), `kind`, `description`, `assumptions TEXT`, `delay_days`, `fallback_capacity` (onglet *Dependances*).

### 4.4 Questionnaire (`questionnaires`)
**Theme** (`code`, `label`, `order`). **ActivityModule** (`code`, `label`). **QuestionnaireVersion** (`name`, `version_no`, `status` DRAFT/PUBLISHED/ARCHIVED, `published_at`) — immuable après publication. **Question** — `version FK`, `code` (UNIQUE par version), `theme`, `module FK NULL` (NULL = question commune), `label`, `guidance` (consigne), `expected_checks` (vérifications attendues), `allowed_modes`, `order`, `is_required`, `applies_to_activity` .

### 4.5 Saisie terrain (`inspections`)
**Zone** — `mission_site`, `name`, `kind` (zone / actif), `building FK NULL`.
**Control** (*contrôle renseigné*) — `mission_site`, `visit FK NULL`, `question FK`, `zone FK NULL`, `asset_ref`, `verification_mode` ∈ {`MAINTENANCE_DECLARATION`,`DIRECT_OBSERVATION`,`DOCUMENTED_TEST`}, `rating` ∈ {`NOT_VERIFIED` (défaut), `SATISFACTORY`, `TO_IMPROVE`, `INSUFFICIENT`, `NOT_APPLICABLE`}, `na_reason`, `finding`, `priority` P1–P4 NULL, `assessed_on`, `engineer FK`. UNIQUE(mission_site, question, zone).
Règle de complétude (calculée, `domain/`) : voir §6-Q1.
**Measurement** — `control`, `label`, `required_value`, `measured_value`, `unit`, `instrument_ref`.
**Interview** — `mission_site`, `interviewee`, `function`, `date`, `statement`, `corroboration` ∈ {`CORROBORATED`,`UNCORROBORATED`,`CONTRADICTED`}, `evidence FK NULL`.
**AcceptedLimit** — `mission_site`, `scope` (check code / poste), `reason`, `accepted_by FK User`, `accepted_at` (limites acceptées par le relecteur, §5).

### 4.6 Preuves & pièces (`evidence`)
**Evidence** — `mission_site`, `file` (stockage privé), `sha256`, `mime`, `size`, `kind` ∈ {`MAINTENANCE_DECLARATION`,`DIRECT_OBSERVATION`,`DOCUMENTED_TEST`}, `caption`, `zone FK NULL`, `author FK User`, `taken_at`, `is_restricted BOOL` (exclue des exports externes), `scan_status` ∈ {`PENDING`,`CLEAN`,`INFECTED`}, `client_uuid UNIQUE`. Pour `DOCUMENTED_TEST` : valeurs requises/mesurées via `Measurement` (lié au contrôle) + `instrument_ref`.
**EvidenceControl** — M2M (une pièce → plusieurs contrôles du **même** dossier ; contrainte applicative + trigger/validation de cohérence).
**DocumentRequest** — `mission_site`, `label`, `contact FK`, `due_date`, `received_at`, `doc_version`, `reservations TEXT`, `evidence FK NULL`.

### 4.7 Actions (`actions`)
**Action** — `mission_site`, `code`, `expected_result`, `responsible` (texte/Contact), `priority`, `issued_on`, `target_due` (calculée via barème de la mission), `agreed_due NULL`, `budget_fcfa NUMERIC`, `obstacle`, `status` ∈ {`OPEN`,`IN_PROGRESS`,`BLOCKED`,`CLOSED_VERIFIED`,`CANCELLED`}, `p1_conservatory_measure`, `p1_notified_to`, `p1_notified_at`, `closure_evidence FK`, `closed_on`, `verified_by FK`, `cancel_reason`, `reviewed_on`. **CHECK** : `CLOSED_VERIFIED` ⇒ preuve+date+vérificateur ; `CANCELLED` ⇒ motif ; `P1` ⇒ mesure+destinataire+heure.
**ActionControl** — M2M action ↔ contrôles (budget compté **une seule fois**, porté par l'action).
**ActionPostponement** — `action`, `old_due`, `new_due`, `reason`, `author`, `at`.
**ActionPriorityDecision** — `action`, `proposed_priority` (la plus urgente), `retained_priority`, `decided_by`, `reason`, `at`.
*Retard* : calcul `status actif ∧ (agreed_due ?? target_due) < date_de_suivi` ; base signalée (`due_basis` ∈ {AGREED, TARGET}).

### 4.8 Capitaux (`valuation`)
**Building** — `mission_site`, `zone`, `name`, `retained_surface_m2`, `unit_rebuild_cost`, `ancillary_costs`, `basis` (reconstruction à neuf, etc.), `vat_included BOOL`, `exclusions`, `included_in_capital BOOL`, `source`, `price_date`, `declared_value NULL`.
**Equipment** — `quantity`, `unit_price_fx`, `currency`, `fx_rate_to_fcfa`, `fx_source`, `fx_date`, `ancillary_fcfa`, `ownership` (propre / tiers), `included_in_capital`.
**StockItem** — `quantity`, `unit_cost_visit_day`, `unit_cost_peak`, `retained_basis` ∈ {`VISIT_DAY`,`PEAK`}, `ownership` ∈ {`OWN`,`THIRD_PARTY`}, `included_in_capital`.
**CapitalReconciliation** — `mission_site`, `category` ∈ {`BUILDING`,`EQUIPMENT`,`STOCK_OWN`,`STOCK_THIRD`,`OTHER`}, `declared`, `evaluated` (calculé), `gap`, `gap_pct`, `is_complete BOOL`, `is_reviewed BOOL`, `validated_value NULL`, `validated_by`, `validated_at`. `validated_value` n'est autorisé que si inventaire complet + chiffré + revu.

### 4.9 Interruption d'exploitation (`business_interruption`)
**InsuranceMargin** — `mission_site`, `reference_revenue`, `deductible_charges`, `adjustments (JSON documenté)`, `margin`, `margin_rate`, `base_validated BOOL`, `indemnity_period_months`, `seasonality JSONB`.
**Scenario** — `mission_site NULL`, `name`, `event`, `kind` ∈ {`MAIN`,`ALTERNATIVE`,`COMMON`}, `recovery_horizon_months`, `salvage`, `extra_costs`, `hypotheses`, `is_validated`. Un scénario `COMMON` exige `event`, `perimeter` (via **ScenarioSite**) et `dependency_assumptions`.
**ScenarioDamage** — `scenario`, `category` (bâtiment/matériel/stocks propres/biens de tiers), `amount`.
**ScenarioPeriod** — `scenario`, `start`, `end`, `expected_revenue`, `residual_revenue`, `margin_rate`, `fixed_charge_savings`, `extra_costs`, `source`, `is_complete` (PE = (CA att − CA rés) × taux − économies + frais).
**ScenarioSite** — `scenario`, `site`.

### 4.10 Protections & sinistres (`protection`)
**ProtectionCheck** — `mission_site`, `kind` (extincteurs, sprinklers, détection, eau…), `criterion`, `required_value`, `measured_value`, `unit`, `instrument_ref`, `result`, `evidence`.
**WaterAutonomyCheck** — `usable_volume_m3`, `flow_m3h`, `measure_point`, `limits`, `autonomy_min` (=60×V/Q ; **bloqué si Q ≤ 0 ou NULL**).
**ClaimHistory** — `site`, `occurred_on`, `cause`, `amount_fcfa`, `consequences`, `follow_up`.

### 4.11 Rapports (`reporting`)
**ReportTemplate** — `kind` ∈ {`SITE`,`GROUP`}, `name`, `docx_file`, `footer_text`, `is_active`.
**Report** — `kind`, `mission`, `template`, `cutoff_date`, `language` (`fr`), `annexes JSONB`, `status` ∈ {`DRAFT`,`PUBLISHED`,`SUPERSEDED`}, `version_no` (UNIQUE par (mission, scope, kind)), `is_partial BOOL`, `snapshot JSONB` (données figées), `author`, `validator`, `published_at`.
**ReportSite** — `report`, `mission_site`, `state` ∈ {`INCLUDED`,`PENDING`}, `retained_report_version`.
**ReportFile** — `report`, `format` ∈ {`DOCX`,`PDF`,`DOCX_RETURNED`}, `file`, `sha256`, `generated_at`. (`DOCX_RETURNED` = dépôt du Word modifié manuellement.)
**ReportEditorial** — `report`, `section`, `engineer_opinion`, `reviewer_opinion`.
**Stamp** — `kind` ∈ {`FIRM`,`PERSONAL`}, `user FK NULL`, `image`, `is_active`. Insertion conditionnée à `can_sign_technical_opinion` + droits de publication.

### 4.12 Reprise (`imports`)
**ImportJob** — `source_file`, `sha256`, `status` (PREVIEW/APPLIED/FAILED), `stats JSONB`. **ImportRowError** — `job`, `sheet`, `row`, `field`, `message`. **LegacyIdMap** — `sheet`, `legacy_key` UNIQUE(sheet, legacy_key) → `object_type/object_id` (relance idempotente, R08). Les lignes vierges préallouées sont ignorées (emplacements vides).

### 4.13 Technique transverse
**ClientMutation** — `client_uuid UNIQUE`, `endpoint`, `response_status`, `response_body`, `created_at` (rejeu sans doublon).

## 5. Correspondance onglets Excel → tables

| Onglet(s) | Table(s) |
|---|---|
| Sites, Parametres | `Site`, `Organization`, `Contact`, `Mission`, `PriorityScale` |
| Checklist, Guide | `Theme`, `ActivityModule`, `QuestionnaireVersion`, `Question`, `Control` |
| Actions | `Action`, `ActionControl`, `ActionPostponement` |
| Documents, Photos, Entretiens | `DocumentRequest`, `Evidence`, `Interview` |
| Batiments, Equipements, Stocks | `Building`, `Equipment`, `StockItem` |
| Capitaux | `CapitalReconciliation` |
| Activite_PE, Dependances | `InsuranceMargin`, `SiteDependency` |
| Scenarios, PE_detail | `Scenario`, `ScenarioDamage`, `ScenarioPeriod` |
| Protections, Sinistres | `ProtectionCheck`, `WaterAutonomyCheck`, `ClaimHistory` |
| Controle_qualite, Tableau_de_bord | **vues calculées** (`quality`), `AcceptedLimit` |

## 6. Règles d'intégrité et calculs (domain/)

- **Q1 Complétude d'un contrôle** : `SATISFACTORY|TO_IMPROVE|INSUFFICIENT` ⇒ mode + constat + ≥1 preuve + date + ingénieur ; `TO_IMPROVE|INSUFFICIENT` ⇒ + priorité + action liée. `NOT_APPLICABLE` ⇒ `na_reason`. Retourne la **liste des éléments manquants**.
- **Q2 Transitions de dossier** : `PREPARATION → IN_PROGRESS → SUBMITTED → (TO_COMPLETE ↔ SUBMITTED) → VALIDATED → PUBLISHED`. Soumission : contrôles incomplets listés avec liens.
- **C1 Bâtiment** `= surface × coût_unitaire + annexes`. **C2 Équipement** `= qté × prix_dev × change + frais`. **C3 Stocks** deux bases calculées, une retenue. **C4 Capitaux** : somme des lignes `included`; écart `= déclaré − évalué`; écart % `= écart/évalué` si évalué > 0. **C5 Marge** `= CA_ref − charges + ajustements`; taux si CA>0, 0≤marge≤CA. **C6 PE période** `= (CA_att − CA_res) × taux − économies + frais`, 0 ≤ économies ≤ perte de marge. **C7 Scénario** `DM nets = bât+mat+stocks propres+tiers+frais−sauvetage`, `total = DM nets + Σ PE périodes complètes`. **C8 Eau** `60×V/Q`.
- Jeux de test de recette : **R05** (205 M ; −25 M ; −12,20 %), **R06** (PE 19 M ; total 69 M).
- **Index** : `(mission_site, rating)`, `(mission_site, status)`, `Action(status, agreed_due)`, `Evidence(client_uuid)`, GIN sur `snapshot`.
- **Suppressions** : `PROTECT` sur Site/Organization/Question ; soft-delete (`is_active`) pour User/Site.

## 7. Sécurité des données (BD)
- Fichiers hors base (stockage privé), servis uniquement par une vue authentifiée qui re-vérifie l'affectation (R02, pièces jointes comprises).
- `Evidence.is_restricted` filtré **en base** dans toutes les requêtes d'export.
- Chiffrement : disque/volume + TLS ; `mfa_secret` chiffré applicativement.

## 8. Volumétrie à confirmer
5 sites × 800 contrôles = ~4 000 `Control` / campagne ; photos : à préciser (cabinet) ; rapports 5 sites : temps de génération à mesurer (§6 CdC).

## 9. Points ouverts
1. Classeur Excel : récupérer en-têtes/listes/formules → dictionnaire détaillé.
2. Nombre d'utilisateurs, volume de photos, validateurs (« Décisions au démarrage »).
3. Durée de conservation/purge, hébergeur et pays de stockage.
4. Portail client externe (option) : modèle `ExternalRecipient` à ajouter si retenu.
5. Mode hors connexion complet (option) : stratégie de sync (IndexedDB + file de mutations) — la BD est déjà prête (D2, D6, D7).
