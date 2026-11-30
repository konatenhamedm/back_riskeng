from apps.questionnaires.infrastructure.models import Question


def applicable_questions(ms):
    """Questions d'un dossier : questions communes + modules d'activité retenus, dans la version figée."""
    if not ms.questionnaire_version_id:
        return Question.objects.none()
    module_ids = list(ms.activity_modules.values_list('pk', flat=True))
    from django.db.models import Q
    return (Question.objects.filter(version_id=ms.questionnaire_version_id)
            .filter(Q(module__isnull=True) | Q(module_id__in=module_ids)).select_related('theme', 'module'))
