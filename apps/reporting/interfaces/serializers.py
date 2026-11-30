import re
from datetime import date

from rest_framework import serializers

from apps.reporting.application import use_cases as uc
from apps.reporting.infrastructure.models import ALL_SECTIONS, Report, ReportFile, ReportSite, ReportTemplate, Stamp


class TemplateSerializer(serializers.ModelSerializer):
    has_base_docx = serializers.SerializerMethodField()

    class Meta:
        model = ReportTemplate
        fields = ['id', 'kind', 'name', 'cover_title', 'footer_text', 'sections', 'is_active', 'is_default', 'has_base_docx']
        read_only_fields = ['id']

    def get_has_base_docx(self, o) -> bool:
        return bool(o.base_docx and o.base_docx.name)

    def validate_sections(self, v):
        bad = [s for s in v if s not in ALL_SECTIONS]
        if bad:
            raise serializers.ValidationError(f"Section(s) inconnue(s) : {', '.join(bad)}. Disponibles : {', '.join(ALL_SECTIONS)}.")
        if not v:
            raise serializers.ValidationError('Au moins une section.')
        return v

    def validate_footer_text(self, v):
        try:
            v.format_map({'reference': 'R', 'site': 'S', 'version': '1', 'date': '01/01/2027', 'page': 1, 'pages': 1})
        except (KeyError, ValueError, IndexError):
            raise serializers.ValidationError('Variables autorisées : {reference} {site} {version} {date} {page} {pages}.')
        return v


class BaseDocxSerializer(serializers.Serializer):
    file = serializers.FileField()

    def validate_file(self, f):
        import io
        import zipfile
        try:
            ok = 'word/document.xml' in zipfile.ZipFile(io.BytesIO(f.read())).namelist()
        except zipfile.BadZipFile:
            ok = False
        f.seek(0)
        if not ok or not f.name.lower().endswith(('.docx', '.dotx')):
            raise serializers.ValidationError('Un document Word (.docx) valide est attendu.')
        return f


class StampSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source='user.full_name', read_only=True, default=None)

    class Meta:
        model = Stamp
        fields = ['id', 'kind', 'user', 'user_name', 'label', 'image', 'is_active']
        read_only_fields = ['id']
        extra_kwargs = {'image': {'write_only': True}}

    def validate(self, a):
        if a.get('kind') == Stamp.Kind.PERSONAL and not a.get('user'):
            raise serializers.ValidationError({'user': 'Un cachet nominatif a un titulaire.'})
        return a

    def validate_image(self, f):
        from apps.evidence.domain import filetypes
        if filetypes.sniff(f.read(32)) not in ('image/png', 'image/jpeg'):
            raise serializers.ValidationError('Image PNG ou JPEG attendue.')
        f.seek(0)
        return f


class FileSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source='author.full_name', read_only=True, default=None)

    class Meta:
        model = ReportFile
        fields = ['id', 'format', 'size', 'sha256', 'note', 'author_name', 'created_at']


class ReportSiteSerializer(serializers.ModelSerializer):
    site_name = serializers.CharField(source='mission_site.site.name', read_only=True)

    class Meta:
        model = ReportSite
        fields = ['mission_site', 'site_name', 'state', 'retained_version']


class ReportSerializer(serializers.ModelSerializer):
    mission_reference = serializers.CharField(source='mission.reference', read_only=True)
    site_name = serializers.CharField(source='mission_site.site.name', read_only=True, default=None)
    author_name = serializers.CharField(source='author.full_name', read_only=True, default=None)
    validator_name = serializers.CharField(source='validator.full_name', read_only=True, default=None)
    template_name = serializers.CharField(source='template.name', read_only=True, default=None)
    files = FileSerializer(many=True, read_only=True)
    report_sites = ReportSiteSerializer(many=True, read_only=True)
    summary = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()
    can_publish = serializers.SerializerMethodField()
    is_manager = serializers.SerializerMethodField()

    class Meta:
        model = Report
        fields = ['id', 'kind', 'mission', 'mission_reference', 'mission_site', 'site_name', 'template', 'template_name', 'title', 'cutoff_date', 'language', 'options', 'status',
                  'version_no', 'is_partial', 'editorial', 'author_name', 'validator_name', 'published_at', 'created_at', 'files', 'report_sites', 'summary', 'can_edit', 'can_publish', 'is_manager']

    def get_summary(self, o) -> dict:
        s = o.snapshot or {}
        if o.kind == 'GROUP':
            p = s.get('perimeter', {})
            return {'included': p.get('included', []), 'pending': p.get('pending', []), 'note': p.get('note', ''), 'incomplete': [f"{x['site']} — {x['category']} ({x['reason']})" for x in s.get('incomplete_perimeters', [])]}
        return {'incomplete': [i['label'] for i in s.get('limits', {}).get('incomplete', [])], 'photos': len(s.get('photos', [])), 'restricted_excluded': s.get('limits', {}).get('restricted_excluded', 0),
                'summary': s.get('summary'), 'built_at': s.get('meta', {}).get('built_at')}

    def _user(self):
        return self.context['request'].user

    def get_can_edit(self, o) -> bool:
        from apps.reporting.infrastructure.models import ReportStatus
        if o.status != ReportStatus.DRAFT:
            return False
        return uc.can_draft(self._user(), o.mission, 'GROUP') if o.kind == 'GROUP' else uc.can_draft(self._user(), o.mission_site)

    def get_is_manager(self, o) -> bool:
        from apps.missions.application import access
        u = self._user()
        return (u.role == 'REVIEWER' and o.mission.manager_id == u.id) if o.kind == 'GROUP' else access.is_site_manager(u, o.mission_site)

    def get_can_publish(self, o) -> bool:
        from apps.reporting.infrastructure.models import ReportStatus
        return o.status == ReportStatus.DRAFT and self.get_is_manager(o) and self._user().can_sign_technical_opinion


class OptionsSerializer(serializers.Serializer):
    photos = serializers.BooleanField(required=False)
    controls = serializers.BooleanField(required=False)
    charts = serializers.BooleanField(required=False)


class CreateReportSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['SITE', 'GROUP'])
    mission_site = serializers.UUIDField(required=False, allow_null=True)
    mission = serializers.UUIDField(required=False, allow_null=True)
    template = serializers.PrimaryKeyRelatedField(queryset=ReportTemplate.objects.filter(is_active=True), required=False, allow_null=True)
    cutoff_date = serializers.DateField(required=False)
    language = serializers.ChoiceField(choices=['fr'], required=False, default='fr')
    options = OptionsSerializer(required=False)
    title = serializers.CharField(required=False, allow_blank=True, max_length=250)

    def validate_cutoff_date(self, v: date):
        return v


class UpdateReportSerializer(serializers.Serializer):
    title = serializers.CharField(required=False, allow_blank=True, max_length=250)
    cutoff_date = serializers.DateField(required=False)
    template = serializers.PrimaryKeyRelatedField(queryset=ReportTemplate.objects.filter(is_active=True), required=False)
    options = OptionsSerializer(required=False)
    editorial = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)


class DepositSerializer(serializers.Serializer):
    file = serializers.FileField()
    note = serializers.CharField(required=False, allow_blank=True, max_length=300)
