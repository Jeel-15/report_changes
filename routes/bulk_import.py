import csv
import io
import re

from flask import Blueprint, jsonify, request, send_file
from openpyxl import Workbook, load_workbook

from routes.admin import admin_required
from models.university import University
from models.college import College
from models.industry import Industry
from models.project_title import ProjectTitle
from models.major import Major
from models.degree import Degree

bulk_import_bp = Blueprint('bulk_import', __name__)

ENTITY_CONFIG = {
    'universities': {
        'filename': 'universities_template.xlsx',
        'sheet': 'Universities',
        'headers': ['University Name', 'City', 'District', 'State', 'Website', 'Logo Path'],
        'sample': ['Example University', 'Surat', 'Surat', 'Gujarat', 'https://example.edu', ''],
    },
    'colleges': {
        'filename': 'colleges_template.xlsx',
        'sheet': 'Colleges',
        'headers': ['College Name', 'University Name', 'City', 'District', 'State', 'Website', 'Logo Path'],
        'sample': ['Example College', 'Example University', 'Surat', 'Surat', 'Gujarat', 'https://example.edu', ''],
    },
    'industries': {
        'filename': 'industries_template.xlsx',
        'sheet': 'Industries',
        'headers': ['Industry Name', 'City', 'District', 'State', 'GST Number', 'Website', 'Type', 'Sub-Type', 'Details'],
        'sample': ['Example Industry', 'Surat', 'Surat', 'Gujarat', '24AAAAA0000A1Z5', 'https://example.com', 'Services', 'Software Development', ''],
    },
    'project-titles': {
        'filename': 'project_titles_template.xlsx',
        'sheet': 'Project Titles',
        'headers': ['Title', 'Major Name', 'Degree Name'],
        'sample': ['Sample Project Title', 'Computer Science', 'BCA'],
    },
}

HEADER_ALIASES = {
    'universities': {
        'university name': 'name',
        'name': 'name',
        'city': 'villageCityName',
        'village city name': 'villageCityName',
        'district': 'district',
        'state': 'state',
        'website': 'website',
        'logo path': 'logo',
        'logo': 'logo',
    },
    'colleges': {
        'college name': 'name',
        'name': 'name',
        'university name': 'university',
        'university': 'university',
        'city': 'villageCityName',
        'village city name': 'villageCityName',
        'district': 'district',
        'state': 'state',
        'website': 'website',
        'logo path': 'logo',
        'logo': 'logo',
    },
    'industries': {
        'industry name': 'name',
        'name': 'name',
        'city': 'villageCityName',
        'village city name': 'villageCityName',
        'district': 'district',
        'state': 'state',
        'gst number': 'gstNumber',
        'website': 'website',
        'type': 'industryType',
        'sub type': 'industrySubType',
        'sub-type': 'industrySubType',
        'details': 'industryDetails',
    },
    'project-titles': {
        'title': 'title',
        'major name': 'major',
        'major': 'major',
        'degree name': 'degree',
        'degree': 'degree',
    },
}


def _normalize_entity_key(entity):
    key = str(entity or '').strip().lower().replace('_', '-')
    if key == 'project-titles' or key == 'project-title':
        return 'project-titles'
    return key


def _normalize_header(value):
    return re.sub(r'[^a-z0-9]+', ' ', str(value or '').strip().lower()).strip()


def _normalize_text(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip().casefold()


def _obj_id(doc):
    if not doc:
        return None
    direct_id = getattr(doc, 'id', None)
    if direct_id is not None:
        return str(direct_id)
    raw_data = getattr(doc, '_data', None) or {}
    raw_id = raw_data.get('id')
    return str(raw_id) if raw_id is not None else None


def _find_by_normalized_name(model_cls, name):
    target = _normalize_text(name)
    if not target:
        return None
    for doc in model_cls.objects():
        if _normalize_text(getattr(doc, 'name', '')) == target:
            return doc
    return None


def _build_row_maps(rows, entity_key):
    aliases = HEADER_ALIASES[entity_key]
    mapped_rows = []
    for row in rows:
        mapped = {}
        for key, value in row.items():
            normalized = aliases.get(_normalize_header(key))
            if normalized:
                mapped[normalized] = value
        mapped_rows.append(mapped)
    return mapped_rows


def _load_rows_from_upload(file_storage):
    filename = (file_storage.filename or '').lower()
    payload = file_storage.read()
    if filename.endswith('.csv'):
        text = payload.decode('utf-8-sig')
        reader = csv.DictReader(io.StringIO(text))
        headers = reader.fieldnames or []
        rows = list(reader)
        return headers, rows

    workbook = load_workbook(io.BytesIO(payload), data_only=True)
    worksheet = workbook.active
    rows = list(worksheet.iter_rows(values_only=True))
    if not rows:
        return [], []
    headers = [str(value or '').strip() for value in rows[0]]
    data_rows = []
    for values in rows[1:]:
        data_rows.append({headers[index]: values[index] if index < len(values) else None for index in range(len(headers))})
    return headers, data_rows


def _resolve_required_text(row, key):
    return str(row.get(key, '') or '').strip()


def _import_universities(rows):
    imported = 0
    skipped = 0
    errors = []
    for index, row in enumerate(rows, start=2):
        name = _resolve_required_text(row, 'name')
        if not name:
            errors.append({'row': index, 'reason': 'University Name is required'})
            continue

        existing = _find_by_normalized_name(University, name)
        if existing:
            skipped += 1
            continue

        University(
            name=name,
            villageCityName=_resolve_required_text(row, 'villageCityName'),
            district=_resolve_required_text(row, 'district'),
            state=_resolve_required_text(row, 'state'),
            website=_resolve_required_text(row, 'website'),
            logo=_resolve_required_text(row, 'logo'),
            isVerified=True,
            isActive=True,
            approvalStatus='approved',
        ).save()
        imported += 1
    return imported, skipped, errors


def _import_colleges(rows):
    imported = 0
    skipped = 0
    errors = []
    for index, row in enumerate(rows, start=2):
        name = _resolve_required_text(row, 'name')
        university_name = _resolve_required_text(row, 'university')
        if not name or not university_name:
            errors.append({'row': index, 'reason': 'College Name and University Name are required'})
            continue

        university = _find_by_normalized_name(University, university_name)
        if not university:
            errors.append({'row': index, 'reason': f'Unknown university: {university_name}'})
            continue

        existing = next(
            (
                doc for doc in College.objects()
                if _normalize_text(getattr(doc, 'name', '')) == _normalize_text(name)
                and str(_obj_id(getattr(doc, 'university', None))) == _obj_id(university)
            ),
            None,
        )
        if existing:
            skipped += 1
            continue

        College(
            name=name,
            university=university,
            villageCityName=_resolve_required_text(row, 'villageCityName'),
            district=_resolve_required_text(row, 'district'),
            state=_resolve_required_text(row, 'state'),
            website=_resolve_required_text(row, 'website'),
            logo=_resolve_required_text(row, 'logo'),
            isVerified=True,
            isActive=True,
            approvalStatus='approved',
        ).save()
        imported += 1
    return imported, skipped, errors


def _import_industries(rows):
    imported = 0
    skipped = 0
    errors = []
    for index, row in enumerate(rows, start=2):
        name = _resolve_required_text(row, 'name')
        if not name:
            errors.append({'row': index, 'reason': 'Industry Name is required'})
            continue

        existing = _find_by_normalized_name(Industry, name)
        if existing:
            skipped += 1
            continue

        Industry(
            name=name,
            villageCityName=_resolve_required_text(row, 'villageCityName'),
            district=_resolve_required_text(row, 'district'),
            state=_resolve_required_text(row, 'state'),
            gstNumber=_resolve_required_text(row, 'gstNumber'),
            website=_resolve_required_text(row, 'website'),
            industryType=_resolve_required_text(row, 'industryType'),
            industrySubType=_resolve_required_text(row, 'industrySubType'),
            industryDetails=_resolve_required_text(row, 'industryDetails'),
            isVerified=True,
            isActive=True,
            approvalStatus='approved',
        ).save()
        imported += 1
    return imported, skipped, errors


def _find_major(name, degree_name=''):
    target_name = _normalize_text(name)
    target_degree = _normalize_text(degree_name)
    for major in Major.objects():
        if _normalize_text(getattr(major, 'name', '')) != target_name:
            continue
        if target_degree:
            degree = getattr(major, 'degree', None)
            degree_name_value = getattr(degree, 'name', '') if degree else ''
            if _normalize_text(degree_name_value) != target_degree:
                continue
        return major
    return None


def _import_project_titles(rows):
    imported = 0
    skipped = 0
    errors = []
    for index, row in enumerate(rows, start=2):
        title = _resolve_required_text(row, 'title')
        major_name = _resolve_required_text(row, 'major')
        degree_name = _resolve_required_text(row, 'degree')
        if not title or not major_name:
            errors.append({'row': index, 'reason': 'Title and Major Name are required'})
            continue

        major = _find_major(major_name, degree_name)
        if not major:
            errors.append({'row': index, 'reason': f'Unknown major: {major_name}'})
            continue

        degree = getattr(major, 'degree', None)
        if degree_name:
            resolved_degree = _find_by_normalized_name(Degree, degree_name)
            if resolved_degree:
                degree = resolved_degree

        existing = next(
            (
                doc for doc in ProjectTitle.objects()
                if _normalize_text(getattr(doc, 'title', '')) == _normalize_text(title)
                and str(_obj_id(getattr(doc, 'major', None))) == _obj_id(major)
            ),
            None,
        )
        if existing:
            skipped += 1
            continue

        ProjectTitle(
            title=title,
            major=major,
            degree=degree,
            isActive=True,
        ).save()
        imported += 1
    return imported, skipped, errors


IMPORT_HANDLERS = {
    'universities': _import_universities,
    'colleges': _import_colleges,
    'industries': _import_industries,
    'project-titles': _import_project_titles,
}


@bulk_import_bp.route('/<entity>', methods=['POST'])
@admin_required
def import_entity(current_user, entity):
    entity_key = _normalize_entity_key(entity)
    if entity_key not in IMPORT_HANDLERS:
        return jsonify({'message': 'Unsupported entity'}), 400

    file_storage = request.files.get('file')
    if not file_storage:
        return jsonify({'message': 'file is required'}), 400

    filename = (file_storage.filename or '').lower()
    if not filename.endswith(('.csv', '.xlsx')):
        return jsonify({'message': 'Only CSV and XLSX files are supported'}), 400

    try:
        headers, raw_rows = _load_rows_from_upload(file_storage)
        if not headers or not raw_rows:
            return jsonify({'message': 'Uploaded file is empty'}), 400

        mapped_rows = _build_row_maps(raw_rows, entity_key)
        imported, skipped, errors = IMPORT_HANDLERS[entity_key](mapped_rows)
        return jsonify({
            'entity': entity_key,
            'imported': imported,
            'skipped': skipped,
            'errors': errors,
        })
    except Exception as exc:
        return jsonify({'message': f'Import failed: {str(exc)}'}), 500


@bulk_import_bp.route('/template/<entity>', methods=['GET'])
@admin_required
def download_template(current_user, entity):
    entity_key = _normalize_entity_key(entity)
    config = ENTITY_CONFIG.get(entity_key)
    if not config:
        return jsonify({'message': 'Unsupported entity'}), 400

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = config['sheet']
    worksheet.append(config['headers'])
    worksheet.append(config['sample'])

    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=config['filename'],
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
