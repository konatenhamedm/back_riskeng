# 06 — Rapports : fonctionnement et choix techniques

## Parcours
1. **Brouillon** — l'ingénieur (ou le relecteur) clique « Générer le rapport » : périmètre, modèle, date d'arrêté, langue (français), annexes. Les données sont reprises **du dossier** et figées dans un instantané.
   Il rédige ses textes (synthèse, activité, expositions, sinistralité, solutions de repli, avis). Filigrane « BROUILLON », aucun cachet.
2. **Validation** — le dossier est soumis ; avant soumission, les contrôles incomplets sont listés avec lien vers les fiches. Le relecteur **consigne les limites acceptées** (motif obligatoire), puis valide.
3. **Publication** — réservée au relecteur responsable **habilité à signer** : l'instantané est relu, une **édition numérotée** est créée, Word + PDF sont générés et conservés (SHA-256), les photos retenues sont copiées dans le stockage du rapport, le dossier passe à « Publié ».
   L'édition précédente devient « Remplacée » mais reste téléchargeable. **La publication d'un dossier ne se fait que par son rapport.**
4. **Après publication** — la mise à jour d'une action, d'un prix ou d'un scénario **ne modifie pas** le rapport publié. Pour la refléter : nouvelle édition. Un Word retouché à la main n'est tracé que s'il est **déposé** (`DOCX_RETURNED`, empreinte conservée ; l'original n'est jamais remplacé).

## Rapport de site (sections, activables par modèle)
Couverture · Sommaire · 1 Synthèse pour l'assureur · 2 Périmètre et limites de visite · 3 Activité et bâtiments · 4 Expositions · 5 Moyens de prévention et de protection ·
6 Sinistralité · 7 Dépendances et solutions de repli · 8 Capitaux déclarés et estimés · 9 Hypothèses de dommages et d'interruption · 10 Recommandations par priorité ·
11 Avis de l'ingénieur et du relecteur (+ signature, cachets) · Annexe A photographies légendées · Annexe B tableau des contrôles.

## Synthèse multi-sites
Construite à partir des **rapports de site publiés (édition retenue)**. Sites **inclus** = publiés ; **en attente** = les autres du périmètre approuvé.
- **Partielle** (≥ 1 site en attente) : nomme les inclus, les en attente et le **périmètre des totaux** ; publiable, marquée « SYNTHÈSE PARTIELLE ».
- **Définitive** : tout le périmètre approuvé est publié.
- Contenu : liste des sites (état, version retenue), comparaison des expositions, **taux groupe sur effectifs cumulés** (jamais une moyenne de taux), concentrations de valeurs, écarts par catégorie
  (cumul recalculé avec les formules en vigueur ; périmètres incomplets signalés et exclus), mesures prioritaires P1/P2, scénarios (alternatifs individualisés ; communs validés).

## Règles de sécurité et de confidentialité
- Une pièce **à diffusion restreinte** n'apparaît dans **aucun** export (image ni légende) ; seul son nombre est signalé. Elle reste consultable en interne par l'équipe du dossier.
- **Cachets** : cabinet à chaque publication ; **nominatif** seulement si son titulaire publie **et** a le droit de signer. Jamais sur un brouillon.
- Un poste incomplet **reste signalé** dans le rapport et ne devient jamais un capital validé.
- Téléchargements de rapports **journalisés** ; permissions vérifiées côté serveur (un ingénieur hors affectation reçoit 403, y compris sur les fichiers).
- Les rôles : l'administrateur lit mais ne publie pas ; l'ingénieur produit le brouillon ; le relecteur responsable valide et publie.

## Modèles et charte
- *Modèles de rapport* (menu Catalogue) : sections retenues, titre de couverture, **pied de page paramétrable** (`{reference} {site} {version} {date} {page} {pages}`), modèle par défaut.
- **Modèle Word du cabinet** : un `.docx` téléversé sert de base au Word généré (styles, en-tête, pied de page, logo conservés). Le PDF suit la charte RISE'ING standard (navy `#0F2A35`, teal `#1D6079`, ambre `#E0A526`) ; il ne peut pas réutiliser le Word du cabinet.
- *Sommaire Word* : champ Word actualisé à l'ouverture (Word propose la mise à jour). Le sommaire PDF est paginé automatiquement.

## Choix techniques
- **python-docx** (Word) et **reportlab** (PDF) à partir d'un **même modèle de document structuré** (`apps/reporting/domain/document.py`) : même contenu dans les deux formats, aucune dépendance à Word ni à LibreOffice sur le serveur.
- Génération mesurée : ~1 s pour un rapport de site (Word + PDF) en environnement de développement ; le temps d'un rapport à cinq sites sera chiffré à l'étape 9 dans les conditions de mesure du devis.
- Graphiques dessinés avec Pillow (police Vera), avec libellés **et** valeurs.

## Limites connues
- Rendu Word : le sommaire et la pagination « x/y » sont des champs calculés par Word à l'ouverture ; hors Word (aperçu, certains lecteurs) ils s'affichent en texte de remplacement.
- Polices PDF standard (Latin-1) : quelques signes mathématiques sont remplacés (« ≥ » → « >= »).
- Le modèle de rapport Word et la charte graphique **officiels du cabinet** n'ont pas été fournis : modèle provisoire à valider (CdC, « Décisions à fixer au démarrage »).
- Relevés de protection, historique des sinistres et entretiens ne sont pas encore des données structurées : la sinistralité est un texte éditorial.
