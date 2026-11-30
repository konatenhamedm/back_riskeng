# 02 — PRD : Logiciel de visite de risques RISE'ING

Version 0.1 — 29/11/2026 — Source : cahier des charges du 28/11/2026.

## 1. Contexte et objectif
RISE'ING Consulting réalise des visites de risques pour des assureurs/courtiers. Aujourd'hui : classeur Excel (20 onglets, 800 lignes de contrôle pour 5 sites) + rapport Word. Objectif : **application web en français** (responsive Safari/Chrome, Mac/tablette/smartphone) couvrant préparation, visite, valorisation des capitaux, actions, validation et production de rapports (Word + PDF), sans ouvrir Excel.

**Dates clés** : démarrage des visites **15/01/2027** → un MVP testable doit exister avant (cf. plan §03).

## 2. Utilisateurs
| Persona | Profil | Besoins clés |
|---|---|---|
| **Admin cabinet** | `ADMIN` | Comptes, rôles, modèles, barèmes, paramètres. Ne signe pas d'avis technique sans habilitation. |
| **Responsable / relecteur** | `REVIEWER` | Ouvrir mission, affecter, demander compléments, valider, publier, consolider. |
| **Ingénieur terrain** | `ENGINEER` | Voir ses affectations, saisir (mobile), photos, actions, soumettre. |
| *(option)* Destinataire externe | — | Reçoit les rapports autorisés (portail chiffré, option). |

## 3. Parcours à démontrer
- **P-A Client indépendant (R01)** : créer client+établissement+mission sans groupe → affecter → saisir → valider → rapport de site.
- **P-B Multi-sites GNA/YESHI (R02,R07)** : sélectionner 5 sites, répartir entre 2 ingénieurs, suivre indépendamment, publier 3/5, synthèse partielle nommant les 2 en attente.

## 4. Exigences fonctionnelles (priorité MoSCoW : M=Must avant 15/01, S=Should, C=Could/option)

### EF-1 Comptes et droits
| ID | Exigence | P | Recette |
|---|---|---|---|
| EF-1.1 | Comptes individuels sur invitation ; création/désactivation/réinitialisation par l'admin | M | |
| EF-1.2 | Login e-mail+mdp (hachage Argon2/PBKDF2), JWT, refresh avec rotation, limitation des tentatives, révocation à la désactivation | M | |
| EF-1.3 | 2FA (TOTP) obligatoire pour les admins | S | |
| EF-1.4 | Permissions serveur sur chaque lecture/écriture/téléchargement (écrans, exports, fichiers, URL directes) | M | R02 |
| EF-1.5 | Droit de signature distinct du rôle admin | M | |
| EF-1.6 | Journal d'audit (connexions, droits, validations, édition de valeurs, publications, téléchargements sensibles) | M | |

### EF-2 Annuaire et missions
| EF-2.1 | CRUD organisations, sites (identifiant permanent, homonymes distincts), contacts, société exploitante | M | R01 |
| EF-2.2 | Mission : référence, objet, mandant, assuré, période, responsable, sélection de sites ; rôles d'organisation **par mission** | M | R01/R02 |
| EF-2.3 | Dossier de site = site × mission ; affectation d'un ingénieur ; plusieurs visites datées ; participants, restrictions | M | |
| EF-2.4 | Duplication d'une structure de mission pour une nouvelle campagne ; reprise de l'historique avec « à confirmer » | S | |
| EF-2.5 | Dépendances inter-sites déclarées explicitement | S | |
| EF-2.6 | Création d'un 6ᵉ site et d'une autre mission depuis l'UI | M | |
| EF-2.7 | Liste de pièces demandées (interlocuteur, échéance, réception, version, réserves) | S | |

### EF-3 Questionnaires
| EF-3.1 | Catalogue de questions communes + modules par activité (code, thème, libellé, vérifications) | M | |
| EF-3.2 | Version de questionnaire **figée** par dossier ; modification du catalogue → nouveaux dossiers seulement | M | |
| EF-3.3 | Amorçage depuis le classeur (import) | M | R08 |

### EF-4 Visite (terrain)
| EF-4.1 | Navigation par thème, questions en attente, contrôle suivant ; mobile/tablette/PC | M | |
| EF-4.2 | Saisie : consignes, zone/actif, mode, appréciation (5 valeurs, « Non vérifié » par défaut), constat, mesures+unités, preuves, priorité, date, auteur | M | |
| EF-4.3 | Règles de complétude (NA ⇒ motif ; documenté ⇒ mode+constat+preuve+date+ingénieur ; À améliorer/Insuffisant ⇒ +priorité+action) avec **liste des manquants** | M | R04 |
| EF-4.4 | Photo/fichier : légende, zone, auteur, restriction de diffusion, contrôles associés ; types déclaration/observation/essai ; essai = valeurs requises/mesurées/unités/instrument | M | R03 |
| EF-4.5 | Sauvegarde au fil de l'eau, états « Enregistré / En cours / À renvoyer », reprise sans doublon, détection de modifications concurrentes (409 + arbitrage) | M | R03 |
| EF-4.6 | Hors connexion complet chiffré + sync | C (option) | |

### EF-5 Actions
| EF-5.1 | Création depuis un constat ; champs (résultat attendu, site, responsable, priorité, émission, échéance cible/convenue, budget FCFA, obstacle) | M | |
| EF-5.2 | Une action ↔ N constats ; budget compté une fois ; priorités divergentes → la plus urgente + décision tracée | M | |
| EF-5.3 | Barème P1 0 j / P2 30 / P3 90 / P4 180 configurable par mission ; **P1 : alerte immédiate + mesure conservatoire, destinataire, heure** | M | R04 |
| EF-5.4 | Retard = échéance convenue dépassée (sinon cible, base signalée) ; reports tracés ; clôture vérifiée = preuve+date+vérificateur ; annulation motivée | M | |

### EF-6 Capitaux et PE (calculs)
| EF-6.1 | Bâtiments, équipements (devise+change), stocks (2 bases, propres/tiers) | M | R05 |
| EF-6.2 | Agrégation lignes incluses ; sous-total disponible vs valeur validée ; écart et écart % ; **« À compléter »** si entrée manquante ; 0 ≠ vide | M | R05 |
| EF-6.3 | Marge d'assurance, PE par période, scénario (DM nets, total économique), concordance périodes/horizon | M | R06 |
| EF-6.4 | Autonomie eau (blocage si débit nul/absent) | S | |
| EF-6.6 | **Formules paramétrables** : expression, conditions bloquantes, paramètres nommés, formules libres, barèmes de priorité modifiables depuis l'interface ; versions immuables, cas d'essai (R05/R06), traçabilité des versions utilisées | M | R05, R06 |
| EF-6.5 | Scénario commun multi-sites : événement+périmètre+hypothèses obligatoires ; alternatifs individualisés | S | |

### EF-7 Tableaux de bord
| EF-7.1 | Vues cabinet / mission / site ; filtres ingénieur, thème, priorité, statut, date | M | |
| EF-7.2 | Documentés / applicables (numérateur+dénominateur), non vérifiés, NA justifiés ; taux groupe par effectifs cumulés | M | |
| EF-7.3 | Graphiques colorés + libellés + valeurs : appréciations, actions par état, capitaux/catégorie, DM & PE/scénario ; clic → lignes sources ; distinguer constats à la visite vs clôtures postérieures | S | |

### EF-8 Rapports
| EF-8.1 | « Générer le rapport » : périmètre, modèle, date d'arrêté, langue FR, annexes | M | |
| EF-8.2 | Rapport de site (couverture → annexes photo) ; synthèse multi-sites (liste, état, version retenue, comparaisons) | M | R01/R07 |
| EF-8.3 | Synthèse **partielle** nommant inclus/en attente et périmètre des totaux ; définitive = tout le périmètre approuvé | M | R07 |
| EF-8.4 | Sortie **DOCX modifiable + PDF** : sommaire, pagination, charte RISE'ING, pied de page paramétrable, cachets selon droits | M | |
| EF-8.5 | Exclusion des preuves restreintes des exports externes | M | R07 |
| EF-8.6 | Publication : auteur, validateur, date, données+fichiers conservés ; versionnage ; **snapshot immuable** ; dépôt du Word modifié | M | R07 |
| EF-8.7 | Circuit : préparation → visite en cours → soumis → à compléter → validé → publié ; limites acceptées par le relecteur ; poste incomplet ne devient pas capital validé | M | |

### EF-9 Reprise et réversibilité
| EF-9.1 | Import Excel : prévisualisation, erreurs feuille/ligne/champ, doublons, relance idempotente, lignes vierges ignorées | M | R08 |
| EF-9.2 | Export de réversibilité (données+relations+identifiants+pièces+rapports) | S | R08 |
| EF-9.3 | Portail client externe chiffré | C (option) | |

## 5. Exigences non fonctionnelles
- **Sécurité** : TLS, hachage mdp, 2FA admin, rate-limit, permissions serveur systématiques, analyse des fichiers déposés (type/taille/antivirus), URLs de fichiers non devinables + contrôle d'accès.
- **Disponibilité/reprise** : environnements test/prod séparés ; sauvegarde BD+pièces ; **RPO/RTO chiffrés** (proposition : RPO ≤ 24 h → ≤ 1 h option, RTO ≤ 4 h) ; restauration testée (R08).
- **Performance** : génération d'un rapport 5 sites mesurée (cible ≤ 60 s) ; saisie fluide mobile.
- **Compatibilité** : Safari/Chrome ; Mac, tablette, smartphone ; PWA installable.
- **Qualité** : calculs en `Decimal`, tests unitaires sur chaque formule ; **registre de tests R01–R08**.
- **Langue** : français uniquement ; FCFA ; fuseau Africa/Abidjan.
- **Maintenabilité** : Clean Architecture, OpenAPI (drf-spectacular), migrations versionnées, CI.

## 6. Stack
Backend : Django 6 + DRF + SimpleJWT + PostgreSQL 16 + drf-spectacular ; fichiers : stockage privé (FS/S3 compatible) ; rapports : `python-docx`/`docxtpl` + conversion PDF (LibreOffice headless) ; tâches async : Celery/RQ (génération, scan antivirus) — à trancher à l'étape 7.
Frontend : React 19 + Vite + TanStack Router/Query + Tailwind 4 + Recharts ; PWA ; (hors-ligne : IndexedDB + file de mutations, option).

## 7. Hors périmètre initial
Portail externe, hors-ligne complet (options chiffrées séparément) ; historiques Excel autres que le classeur de référence (volume à confirmer).

## 8. Critères d'acceptation globaux
R01–R08 du cahier des charges passent à l'écran, dans le Word et dans le PDF ; démonstration mono-site, multi-sites, puis recette cabinet.

## 9. Risques
| Risque | Impact | Mitigation |
|---|---|---|
| Classeur Excel non fourni / formules implicites | Règles erronées | Atelier de cadrage, tests de non-régression sur valeurs Excel |
| Délai 15/01/2027 (≈ 6 semaines) | Périmètre | Livraison par lots (§03), hors-ligne/portail en options |
| Génération Word/PDF fidèle à la charte | Rejet du livrable | Modèles Word fournis tôt, exemple validé avant exports définitifs |
| Connexion terrain instable | Perte de saisie | Idempotence + file locale dès le MVP |
