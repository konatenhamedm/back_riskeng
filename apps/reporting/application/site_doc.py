"""Rapport de site : instantané + modèle ⟶ document structuré (CdC §5)."""
from apps.reporting.domain import fmt
from apps.reporting.domain.document import Bullets, Callout, Document, Heading, Image, KeyValues, PageBreak, Paragraph, Stamps, Table
from apps.reporting.infrastructure.charts import bar_chart

TODO = 'À compléter par l’ingénieur.'
PRIORITY_NAME = {'P1': 'P1 · rouge — jour même', 'P2': 'P2 · orange — correction prioritaire', 'P3': 'P3 · jaune — amélioration programmée', 'P4': 'P4 · bleu — optimisation et suivi'}


def _text(blocks, value, placeholder=TODO):
    v = (value or '').strip()
    blocks.append(Paragraph(v if v else placeholder, 'normal' if v else 'muted'))


def build_site_document(snap: dict, *, template: dict, options: dict, ctx: dict, photo_loader=None) -> Document:
    """ctx : version (int|None), status (DRAFT|PUBLISHED), validator, published_at, author, stamps [(label, bytes)], base_docx_path."""
    m, s, d, ed = snap['mission'], snap['site'], snap['dossier'], snap.get('editorial', {})
    sections = template.get('sections') or []
    on = lambda k: k in sections  # noqa: E731
    version = ctx.get('version')
    edition = f"Édition {version}" if version else 'Brouillon (non publié)'
    visits = ', '.join(fmt.date(x) for x in snap['visit']['dates']) or '—'
    cutoff = snap['meta']['cutoff_date']
    doc = Document(
        title=template.get('cover_title') or 'Rapport de visite de risques', subtitle=s['name'],
        cover=[('Mission', f"{m['reference']} — {m['object']}"), ('Mandant', m['mandant']), ('Assuré', m['insured']), ('Établissement', f"{s['name']} ({s['code']})"),
               ('Adresse', ', '.join(x for x in (s['address'], s['city']) if x) or '—'), ('Visite(s)', visits), ('Date d’arrêté', fmt.date(cutoff)), ('Édition', edition),
               ('Ingénieur', d['engineer'] or '—'), ('Relecteur / validateur', ctx.get('validator') or m['manager'])],
        footer=template.get('footer_text') or '', watermark='' if ctx.get('status') == 'PUBLISHED' else 'BROUILLON', stamps=ctx.get('stamps', []), base_docx_path=ctx.get('base_docx_path'))
    doc.footer_vars = {'reference': m['reference'], 'site': s['name'], 'version': str(version) if version else 'brouillon', 'date': fmt.date(cutoff)}
    b = doc.blocks
    summ = snap['summary']
    incomplete = snap['limits']['incomplete']
    n = 0

    def h1(title):
        nonlocal n
        n += 1
        b.append(Heading(1, f'{n}. {title}'))

    if on('summary'):
        h1('Synthèse pour l’assureur')
        _text(b, ed.get('summary'))
        cap, a_s = snap['capitals']['totals'], snap['actions_by_status']
        active = sum(a_s.get(k, 0) for k in ('OPEN', 'IN_PROGRESS', 'BLOCKED'))
        p1 = sum(1 for a in snap['actions'] if a['priority'] == 'P1' and a['status'] in ('OPEN', 'IN_PROGRESS', 'BLOCKED'))
        main = next((x for x in snap['scenarios'] if x['kind'] == 'MAIN'), None)
        b.append(Table(['Indicateur', 'Valeur'], [
            ['Contrôles documentés / applicables', f"{summ['documented']} / {summ['applicable']}" + (f" ({fmt.pct(summ['rate'])})" if summ['rate'] is not None else '')],
            ['Appréciations « Insuffisant » / « À améliorer »', f"{snap['ratings']['INSUFFICIENT']} / {snap['ratings']['TO_IMPROVE']}"],
            ['Actions actives (dont P1)', f'{active} ({p1})'],
            ['Capitaux évalués', fmt.fcfa(cap['evaluated']) if cap['evaluated'] is not None else f"Incomplet — sous-total disponible {fmt.fcfa(cap['subtotal_available'])}"],
            ['Capitaux déclarés', fmt.fcfa(cap['declared'])], ['Scénario principal — total économique', fmt.calc(main['total']) + ('' if not main or main['is_validated'] else ' (non validé)') if main else '—']],
            widths=[3, 2], right={1}))
        if incomplete:
            b.append(Callout('warn', f'{sum(1 for _ in incomplete)} point(s) incomplet(s) signalé(s)', 'Voir « Périmètre et limites de visite » : un poste incomplet reste signalé et ne constitue pas un capital validé.'))

    if on('scope'):
        h1('Périmètre et limites de visite')
        b.append(KeyValues([('Mission', f"{m['reference']} — {m['object']}"), ('Période', f"{fmt.date(m['start'])} au {fmt.date(m['end'])}"),
                            *[(o['role'], o['name']) for o in m['organizations']], ('Questionnaire', d['questionnaire'] or '—'), ('Statut du dossier', d['status_label'])]))
        if snap['visit']['participants']:
            b.append(Heading(2, 'Participants'))
            b.append(Table(['Nom', 'Fonction', 'Organisation'], [[p['name'], p['function'] or '—', p['organization'] or '—'] for p in snap['visit']['participants']], widths=[3, 2, 2]))
        b.append(Heading(2, 'Restrictions de visite'))
        b.append(Bullets([f"{fmt.date(r['date'])} — {r['text']}" for r in snap['visit']['restrictions']]) if snap['visit']['restrictions'] else Paragraph('Aucune restriction signalée.', 'muted'))
        ivs = snap.get('interviews') or []
        if ivs:
            b.append(Heading(2, 'Entretiens'))
            b.append(Table(['Interlocuteur', 'Date', 'Déclaration', 'Statut'], [[x['who'] + (f" ({x['function']})" if x['function'] else ''), fmt.date(x['date']), x['statement'], x['corroboration_label']] for x in ivs], widths=[2.4, 1.4, 4.4, 1.8]))
            if any(x['corroboration'] != 'CORROBORATED' for x in ivs):
                b.append(Paragraph('Une déclaration non corroborée ou contredite par la visite ne constitue pas un constat.', 'small'))
        b.append(Heading(2, 'Limites acceptées par le relecteur'))
        acc = snap['limits']['accepted']
        b.append(Table(['Portée', 'Description', 'Motif', 'Accepté par'], [[f"{a['scope']}{' · ' + a['reference'] if a['reference'] else ''}", a['description'], a['reason'], f"{a['by']} ({fmt.date(a['at'])})"] for a in acc],
                       widths=[1.4, 3, 3, 1.8]) if acc else Paragraph('Aucune limite consignée.', 'muted'))
        b.append(Heading(2, 'Points incomplets'))
        if incomplete:
            b.append(Callout('warn', 'Ces postes restent signalés', 'Ils ne peuvent pas être présentés comme des valeurs validées.'))
            b.append(Bullets([i['label'] for i in incomplete]))
        else:
            b.append(Paragraph('Aucun point incomplet.', 'muted'))
        if snap['limits']['restricted_excluded']:
            b.append(Paragraph(f"{snap['limits']['restricted_excluded']} pièce(s) à diffusion restreinte ne sont pas reproduites dans ce document.", 'small'))

    if on('activity'):
        h1('Activité et bâtiments')
        b.append(KeyValues([('Établissement', f"{s['name']} ({s['code']})"), ('Société exploitante', s['operating_company'] or '—'), ('Activité', s['activity'] or '—'),
                            ('Adresse', ', '.join(x for x in (s['address'], s['city'], s['country']) if x) or '—')]))
        _text(b, ed.get('activity'), 'Description de l’activité à compléter.')
        b.append(Heading(2, 'Bâtiments'))
        b.append(Table(['Bâtiment', 'Zone', 'Surface retenue (m²)', 'Base', 'Valeur'], [[x['name'] + (' (tiers)' if x['third_party'] else '') + ('' if x['included'] else ' — hors capital'), x['zone'] or '—', fmt.number(x['surface'], 2),
                       x['basis'] or '—', fmt.calc(x['calc'])] for x in snap['buildings']], widths=[3, 1.6, 1.6, 1.8, 2.2], right={2, 4}) if snap['buildings'] else Paragraph('Aucun bâtiment renseigné.', 'muted'))

    if on('exposures'):
        h1('Expositions')
        _text(b, ed.get('exposures'), 'Expositions (incendie, électricité, naturelles, environnement…) à compléter.')
        if snap['key_findings']:
            b.append(Heading(2, 'Constats principaux'))
            b.append(Table(['Code', 'Contrôle', 'Appréciation', 'Priorité', 'Constat'], [[f['code'], f['question'], f['rating_label'], f['priority'] or '—', f['finding'] or '—'] for f in snap['key_findings']], widths=[1.4, 3, 1.4, 1.1, 3.1]))

    if on('prevention'):
        h1('Moyens de prévention et de protection')
        r = snap['ratings']
        if options.get('charts', True):
            png = bar_chart([('Satisfaisant', r['SATISFACTORY'], 'ok'), ('À améliorer', r['TO_IMPROVE'], 'warn'), ('Insuffisant', r['INSUFFICIENT'], 'bad'), ('Non applicable', r['NOT_APPLICABLE'], 'info'), ('Non vérifié', r['NOT_VERIFIED'], 'neutral')],
                            'Appréciations des contrôles', formatter=lambda v: f'{v:.0f}')
            if png:
                b.append(Image(png, 'Répartition des appréciations', 14))
        b.append(Table(['Thème', 'Applic.', 'Docum.', 'Taux', 'Satisf.', 'À amél.', 'Insuff.', 'N/A', 'Non vér.'],
                       [[t['theme'], str(t['applicable']), str(t['documented']), fmt.pct(t['rate'], 1), str(t['ratings']['SATISFACTORY']), str(t['ratings']['TO_IMPROVE']), str(t['ratings']['INSUFFICIENT']),
                         str(t['ratings']['NOT_APPLICABLE']), str(t['ratings']['NOT_VERIFIED'])] for t in snap['themes']], widths=[2.8, 1.1, 1.1, 1.2, 1.1, 1.2, 1.1, 0.8, 1.2], right={1, 2, 3, 4, 5, 6, 7, 8}))
        pc = snap.get('protection_checks') or []
        if pc:
            b.append(Heading(2, 'Relevés de protection'))
            b.append(Table(['Moyen', 'Critère', 'Exigé', 'Mesuré', 'Résultat'], [[x['kind'], x['criterion'] + (f" — {x['instrument']}" if x['instrument'] else ''),
                           (fmt.number(x['required'], 2) + (f" {x['unit']}" if x['unit'] else '')) if x['required'] is not None else '—', (fmt.number(x['measured'], 2) + (f" {x['unit']}" if x['unit'] else '')) if x['measured'] is not None else 'À compléter',
                           x['result_label']] for x in pc], widths=[2, 4, 1.4, 1.5, 1.7], right={2, 3}))
        if snap['water']:
            b.append(Heading(2, 'Autonomie en eau d’extinction'))
            b.append(Table(['Point de mesure', 'Volume utile', 'Débit', 'Autonomie', 'Limites'], [[w['point'], f"{fmt.number(w['volume'], 1)} m³", f"{fmt.number(w['flow'], 1)} m³/h", fmt.calc(w['calc'], 'min', 1), w['limits'] or '—'] for w in snap['water']], widths=[2.6, 1.4, 1.4, 1.4, 3]))

    if on('claims'):
        h1('Sinistralité')
        cl = snap.get('claims') or []
        if cl:
            b.append(Table(['Date', 'Cause', 'Montant', 'Conséquences et suites', 'Statut'], [[fmt.date(x['date']), x['cause'], fmt.fcfa(x['amount']), ' — '.join(t for t in (x['consequences'], x['follow_up']) if t) or '—',
                           'À confirmer' if x['to_confirm'] else 'Confirmé'] for x in cl], widths=[1.5, 2.6, 1.8, 3.6, 1.6], right={2}))
            if any(x['to_confirm'] for x in cl):
                b.append(Paragraph('Les sinistres « à confirmer » proviennent d’une déclaration ou d’une reprise d’historique non encore vérifiée.', 'small'))
        _text(b, ed.get('claims'), 'Historique des sinistres (événements, causes, suites) à compléter.')

    if on('dependencies'):
        h1('Dépendances et solutions de repli')
        b.append(Table(['Site dépendant', 'Site fournisseur', 'Nature', 'Délai de remplacement', 'Capacité de repli'], [[x['from'], x['to'], x['kind'] or '—', f"{x['delay_days']} j" if x['delay_days'] is not None else '—', x['fallback'] or '—'] for x in snap['dependencies']],
                       widths=[2, 2, 1.8, 1.6, 2.4]) if snap['dependencies'] else Paragraph('Aucune dépendance inter-sites déclarée.', 'muted'))
        _text(b, ed.get('fallback_solutions'), 'Solutions de repli à compléter.')

    if on('capitals'):
        h1('Capitaux déclarés et estimés')
        cats = snap['capitals']['categories']
        if options.get('charts', True):
            png = bar_chart([x for c in cats if c['evaluation_status'] != 'EMPTY' for x in ((f"{c['label']} — déclaré", float(c['declared'] or 0), 'info'), (f"{c['label']} — évalué", float(c['evaluated'] or c['subtotal_available'] or 0), 'brand'))],
                            'Capitaux déclarés et évalués (FCFA)', formatter=lambda v: f'{v / 1_000_000:,.1f} M'.replace(',', ' '))
            if png:
                b.append(Image(png, 'Capitaux déclarés et évalués par catégorie', 14.5))
        rows = []
        for c in cats:
            st = {'COMPLETE': '', 'INCOMPLETE': ' — évaluation incomplète', 'EMPTY': ' — aucune ligne'}[c['evaluation_status']]
            ev = fmt.fcfa(c['evaluated']) if c['evaluated'] is not None and c['evaluation_status'] == 'COMPLETE' else (f"{fmt.fcfa(c['subtotal_available'])} (sous-total disponible)" if c['evaluation_status'] == 'INCOMPLETE' else '—')
            rows.append([c['label'] + st, fmt.fcfa(c['declared']), ev, fmt.calc(c['gap']) if c['gap'] else '—', fmt.calc(c['gap_pct'], '%') if c['gap_pct'] else '—',
                         fmt.fcfa(c['validated_value']) if c['validated_value'] is not None else 'Non validé'])
        b.append(Table(['Catégorie', 'Déclaré', 'Évalué', 'Écart (déclaré − évalué)', 'Écart relatif', 'Valeur validée'], rows, widths=[2.4, 1.8, 2.2, 1.9, 1.3, 1.8], right={1, 2, 3, 4, 5}))
        t = snap['capitals']['totals']
        if t['incomplete_categories']:
            b.append(Callout('warn', 'Évaluation incomplète', 'Le total évalué n’est pas présenté : au moins une catégorie contient des lignes à compléter. Le sous-total disponible est de ' + fmt.fcfa(t['subtotal_available']) + '.'))
        else:
            b.append(Paragraph(f"Total évalué : {fmt.fcfa(t['evaluated'])} · total déclaré : {fmt.fcfa(t['declared'])}" + (f" · écart global : {fmt.calc(t['gap'])} ({fmt.calc(t['gap_pct'], '%')})" if t['gap'] else ''), bold=True))
        used = sorted({f"{k} v{v}" for c in cats for k, v in (c['validated_formulas'] or {}).items()})
        if used:
            b.append(Paragraph('Formules utilisées pour les valeurs validées : ' + ', '.join(used) + '.', 'small'))

    if on('scenarios'):
        h1('Hypothèses de dommages et d’interruption')
        mg = snap['margin']
        if mg.get('margin'):
            b.append(Paragraph(f"Marge d’assurance : {fmt.calc(mg['margin'])} · taux de marge : {fmt.calc(mg['rate'], '%')}.", bold=True))
        if not snap['scenarios']:
            b.append(Paragraph('Aucun scénario établi.', 'muted'))
        for sc in snap['scenarios']:
            b.append(Heading(2, f"{sc['name']} ({ {'MAIN': 'principal', 'ALTERNATIVE': 'alternatif', 'COMMON': 'commun'}[sc['kind']] })"))
            if sc['event']:
                b.append(Paragraph('Événement : ' + sc['event']))
            if sc['hypotheses']:
                b.append(Paragraph('Hypothèses : ' + sc['hypotheses']))
            b.append(Table(['Période', 'Début', 'Fin', 'Taux de marge', 'PE de la période'], [[p['label'] + ('' if p['complete'] else ' (incomplète)'), fmt.date(p['start']), fmt.date(p['end']), fmt.pct(p['rate'], 1), fmt.calc(p['calc'])] for p in sc['periods']],
                           widths=[2.8, 1.4, 1.4, 1.4, 2.4], right={3, 4}) if sc['periods'] else Paragraph('Aucune période de perte d’exploitation.', 'muted'))
            b.append(Paragraph(f"Dommages matériels nets : {fmt.calc(sc['dm_nets'])} · PE des périodes complètes : {fmt.fcfa(sc['pe_total'])} · total économique : {fmt.calc(sc['total']) if sc['total'] else 'À compléter'}"
                               + ('' if sc['is_validated'] else ' — total partiel, non validé'), bold=True))
            if sc['blockers']:
                b.append(Callout('warn', 'Total non validable en l’état', ' ; '.join(sc['blockers'])))

    if on('recommendations'):
        h1('Recommandations par priorité')
        acts = snap['actions']
        if options.get('charts', True):
            names = {'OPEN': 'Ouverte', 'IN_PROGRESS': 'En cours', 'BLOCKED': 'Bloquée', 'CLOSED_VERIFIED': 'Clôturée'}
            png = bar_chart([(names[k], snap['actions_by_status'].get(k, 0), c) for k, c in (('OPEN', 'info'), ('IN_PROGRESS', 'brand'), ('BLOCKED', 'warn'), ('CLOSED_VERIFIED', 'ok'))], 'Actions par état à la date d’arrêté', formatter=lambda v: f'{v:.0f}')
            if png:
                b.append(Image(png, 'Actions par état', 12))
        if not acts:
            b.append(Paragraph('Aucune recommandation.', 'muted'))
        for p in ('P1', 'P2', 'P3', 'P4'):
            group = [a for a in acts if a['priority'] == p]
            if not group:
                continue
            b.append(Heading(2, PRIORITY_NAME[p]))
            b.append(Table(['Code', 'Résultat attendu', 'Responsable', 'Échéance', 'État', 'Budget'], [[a['code'], a['expected_result'], a['responsible'] or '—',
                           fmt.date(a['agreed_due'] or a['target_due']) + (' (convenue)' if a['due_basis'] == 'AGREED' else ' (cible)') + (f" — en retard de {a['days_late']} j" if a['overdue'] else ''),
                           a['status_label'] + (' — après la visite' if a['closed_after_visit'] else ''), fmt.fcfa(a['budget'])] for a in group], widths=[1.5, 3.0, 1.5, 2.2, 1.6, 1.6], right={5}))
        if acts:
            b.append(Paragraph(f"Budget indicatif total : {fmt.fcfa(snap['budget_total'])} (chaque intervention est comptée une seule fois, même si elle traite plusieurs constats).", 'small'))

    if on('opinions'):
        h1('Avis de l’ingénieur et du relecteur')
        b.append(Heading(2, 'Avis de l’ingénieur'))
        _text(b, ed.get('engineer_opinion'), 'Avis de l’ingénieur à compléter.')
        b.append(Heading(2, 'Avis du relecteur'))
        _text(b, ed.get('reviewer_opinion'), 'Avis du relecteur à compléter.')
        if ed.get('conclusion'):
            b.append(Heading(2, 'Conclusion'))
            b.append(Paragraph(ed['conclusion']))
        sig = [('Établi par', ctx.get('author') or d['engineer'] or '—'), ('Validé par', ctx.get('validator') or '—')]
        if ctx.get('published_at'):
            sig.append(('Publié le', fmt.date(ctx['published_at'])))
        b.append(KeyValues(sig))
        b.append(Stamps())

    if options.get('photos', True):
        b.append(PageBreak())
        b.append(Heading(1, 'Annexe A — Photographies'))
        photos = snap['photos']
        if not photos:
            b.append(Paragraph('Aucune photographie diffusable.', 'muted'))
        for i, p in enumerate(photos, 1):
            data = photo_loader(p) if photo_loader else None
            cap = f"Photo {i} — {p['caption']}" + (f" · {p['zone']}" if p['zone'] else '') + (f" · contrôle(s) {', '.join(p['controls'])}" if p['controls'] else '') + (f" · {p['author']}" if p['author'] else '')
            if data:
                b.append(Image(data, cap, 11.5))
            else:
                b.append(Paragraph(cap + ' (image indisponible)', 'muted'))
    if options.get('controls', True):
        b.append(PageBreak())
        b.append(Heading(1, 'Annexe B — Tableau des contrôles'))
        b.append(Table(['Code', 'Thème', 'Contrôle', 'Appréciation', 'Prio.', 'État'], [[c['code'], c['theme'], c['question'], c['rating_label'], c['priority'] or '—', c['status_label']] for c in snap['controls']], widths=[1.4, 1.6, 3.8, 1.5, 0.9, 1.6]))
    return doc
