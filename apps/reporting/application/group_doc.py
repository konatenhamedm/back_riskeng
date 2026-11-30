"""Synthèse multi-sites : instantané + modèle ⟶ document structuré (partielle ou définitive)."""
from apps.reporting.domain import fmt
from apps.reporting.domain.document import Callout, Document, Heading, Image, KeyValues, Paragraph, Stamps, Table
from apps.reporting.infrastructure.charts import bar_chart

TODO = 'À compléter par le relecteur.'


def build_group_document(snap: dict, *, template: dict, options: dict, ctx: dict) -> Document:
    m, per, ed = snap['mission'], snap['perimeter'], snap.get('editorial', {})
    partial = per['is_partial']
    version = ctx.get('version')
    edition = (f"Édition {version}" if version else 'Brouillon (non publié)') + (' — SYNTHÈSE PARTIELLE' if partial else ' — synthèse définitive')
    doc = Document(
        title=template.get('cover_title') or ('Synthèse de groupe (partielle)' if partial else 'Synthèse de groupe'), subtitle=f"{m['insured']} — {m['reference']}",
        cover=[('Mission', f"{m['reference']} — {m['object']}"), ('Mandant', m['mandant']), ('Assuré', m['insured']), ('Établissements', f"{len(per['included'])} inclus sur {per['total']}"),
               ('Date d’arrêté', fmt.date(snap['meta']['cutoff_date'])), ('Édition', edition), ('Responsable de mission', ctx.get('validator') or m['manager'])],
        footer=template.get('footer_text') or '', watermark='' if ctx.get('status') == 'PUBLISHED' else 'BROUILLON', stamps=ctx.get('stamps', []), base_docx_path=ctx.get('base_docx_path'))
    doc.footer_vars = {'reference': m['reference'], 'site': 'Synthèse de groupe' + (' (partielle)' if partial else ''), 'version': str(version) if version else 'brouillon', 'date': fmt.date(snap['meta']['cutoff_date'])}
    b = doc.blocks
    n = 0

    def h1(t):
        nonlocal n
        n += 1
        b.append(Heading(1, f'{n}. {t}'))

    h1('Périmètre du rapport')
    if partial:
        b.append(Callout('warn', 'Synthèse partielle', f"Sites inclus ({len(per['included'])}) : {', '.join(per['included']) or '—'}. Sites en attente ({len(per['pending'])}) : {', '.join(per['pending'])}. "
                         'Les totaux ci-après ne couvrent que les sites inclus.'))
    else:
        b.append(Callout('ok', 'Synthèse définitive', per['note']))
    b.append(Table(['Établissement', 'Code', 'État', 'Rapport retenu', 'Publié le'], [[x['name'] + (' — EN ATTENTE' if x['state'] == 'PENDING' else ''), x['code'], x['status_label'],
                   f"Édition {x['retained_version']}" if x['retained_version'] else 'Aucun', fmt.date(x['published_at'])] for x in per['sites']], widths=[3.2, 1.4, 1.6, 1.6, 1.4]))
    b.append(Paragraph('Périmètre des totaux : ' + per['note'], 'small'))

    h1('Synthèse')
    _t = (ed.get('summary') or '').strip()
    b.append(Paragraph(_t if _t else TODO, 'normal' if _t else 'muted'))
    g = snap['group_rate']
    p1 = sum(e['p1_open'] for e in snap['exposures'])
    b.append(Table(['Indicateur', 'Valeur'], [['Taux de contrôles documentés du groupe (effectifs cumulés)', f"{g['documented']} / {g['applicable']}" + (f" ({fmt.pct(g['rate'])})" if g['rate'] is not None else '')],
                                              ['Capitaux évalués (sites inclus)', fmt.fcfa(snap['total_evaluated'])], ['Actions P1 actives', str(p1)], ['Établissements inclus', f"{len(per['included'])} / {per['total']}"]], widths=[4, 2], right={1}))

    h1('Comparaison des expositions')
    rows = [[e['site'], f"{e['documented']} / {e['applicable']}", fmt.pct(e['rate'], 1), str(e['insufficient']), str(e['to_improve']), str(e['p1_open'])] for e in snap['exposures']]
    if rows:
        rows.append(['Groupe (cumul)', f"{g['documented']} / {g['applicable']}", fmt.pct(g['rate'], 1), str(sum(e['insufficient'] for e in snap['exposures'])), str(sum(e['to_improve'] for e in snap['exposures'])), str(p1)])
    b.append(Table(['Établissement', 'Documentés', 'Taux', 'Insuffisants', 'À améliorer', 'P1 actives'], rows, widths=[3.4, 1.6, 1.2, 1.4, 1.4, 1.3], right={1, 2, 3, 4, 5}) if rows else Paragraph('Aucun site inclus.', 'muted'))

    h1('Concentrations de valeurs')
    if options.get('charts', True):
        png = bar_chart([(c['site'], float(c['value'] or 0), 'brand' if c['complete'] else 'warn') for c in snap['concentrations']], 'Capitaux évalués par établissement (FCFA)', formatter=lambda v: f'{v / 1_000_000:,.1f} M'.replace(',', ' '))
        if png:
            b.append(Image(png, 'Concentration des valeurs', 14.5))
    b.append(Table(['Établissement', 'Valeur évaluée', 'Part du groupe', 'Observation'], [[c['site'], fmt.fcfa(c['value']), fmt.pct(c['share'], 1), 'Sous-total (évaluation incomplète)' if not c['complete'] else ''] for c in snap['concentrations']],
                   widths=[3.2, 2.2, 1.4, 2.6], right={1, 2}) if snap['concentrations'] else Paragraph('Aucun site inclus.', 'muted'))

    h1('Écarts de capitaux par catégorie')
    b.append(Table(['Catégorie', 'Déclaré (cumul)', 'Évalué (cumul)', 'Écart', 'Écart relatif', 'Périmètre'], [[c['label'], fmt.fcfa(c['declared']), fmt.fcfa(c['evaluated']), fmt.calc(c['gap']), fmt.calc(c['gap_pct'], '%'),
                   'Complet' if c['complete'] else 'Incomplet'] for c in snap['categories']], widths=[2.2, 2, 2, 1.8, 1.3, 1.4], right={1, 2, 3, 4}))
    if snap['incomplete_perimeters']:
        b.append(Callout('warn', 'Périmètres incomplets', '; '.join(f"{x['site']} — {x['category']} ({x['reason']})" for x in snap['incomplete_perimeters']) + '. Ces postes sont exclus des cumuls d’écart.'))
    for c in snap['categories']:
        if c['sites']:
            b.append(Heading(2, c['label']))
            b.append(Table(['Établissement', 'Déclaré', 'Évalué', 'Écart', 'Écart relatif'], [[x['site'], fmt.fcfa(x['declared']), fmt.fcfa(x['evaluated']) if x['evaluated'] is not None else 'À compléter', f"{fmt.number(x['gap'])} FCFA" if x['gap'] else '—',
                           fmt.pct(x['gap_pct']) if x['gap_pct'] else '—'] for x in c['sites']], widths=[3.4, 2, 2, 1.8, 1.4], right={1, 2, 3, 4}))

    h1('Mesures prioritaires')
    pa = snap['priority_actions']
    b.append(Table(['Établissement', 'Code', 'Priorité', 'Résultat attendu', 'Échéance', 'État'], [[a['site'], a['code'], a['priority'], a['expected_result'], fmt.date(a['agreed_due'] or a['target_due']) + (f" (+{a['days_late']} j)" if a['overdue'] else ''), a['status_label']] for a in pa],
                   widths=[2, 1.4, 1.1, 3.2, 1.6, 1.3]) if pa else Paragraph('Aucune action P1 ou P2 active.', 'muted'))

    h1('Scénarios')
    b.append(Paragraph('Les scénarios alternatifs restent individualisés par site. Un scénario commun exige un événement, un périmètre et des hypothèses de dépendance documentés.', 'small'))
    if snap['scenarios']:
        b.append(Table(['Établissement', 'Scénario', 'Total économique', 'Validation'], [[x['site'], x['name'] + (' (alternatif)' if x['kind'] == 'ALTERNATIVE' else ''), fmt.calc(x['total']) if x['total'] else 'À compléter',
                       'Validé' if x['validated'] else 'Non validé'] for x in snap['scenarios']], widths=[3, 3, 2.4, 1.6], right={2}))
    if snap['common_scenarios']:
        b.append(Heading(2, 'Scénarios communs'))
        b.append(Table(['Scénario', 'Périmètre', 'Total', 'État'], [[c['name'], ', '.join(c['sites']) or '—', fmt.fcfa(c['total']) if c['total'] else 'À compléter',
                       ('Validé' if c['validated'] else 'Non validé') + ('' if c['perimeter_complete'] else ' — périmètre non entièrement publié')] for c in snap['common_scenarios']], widths=[2.8, 3, 1.8, 2.2], right={2}))

    h1('Avis et validation')
    for key, title in (('reviewer_opinion', 'Avis du responsable de mission'), ('conclusion', 'Conclusion')):
        b.append(Heading(2, title))
        v = (ed.get(key) or '').strip()
        b.append(Paragraph(v if v else TODO, 'normal' if v else 'muted'))
    sig = [('Responsable de mission', ctx.get('validator') or m['manager'])]
    if ctx.get('published_at'):
        sig.append(('Publié le', fmt.date(ctx['published_at'])))
    b.append(KeyValues(sig))
    b.append(Stamps())
    return doc
