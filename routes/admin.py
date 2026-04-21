import os
import io
import re
import jwt
import datetime as dt
from datetime import datetime
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from flask import Blueprint, request, jsonify, render_template, send_file
from functools import wraps
from routes.auth import token_required, generate_token
from models.user import User
from models.report import Report
from models.degree import Degree
from models.major import Major, ReportPolicy, ReportSection
from models.university import University
from models.college import College
from models.industry import Industry
from models.payment import Payment
from models.service import Service
from models.internship_type import InternshipType
from models.project_title import ProjectTitle

admin_bp = Blueprint('admin', __name__)


def admin_required(f):
    @wraps(f)
    @token_required
    def decorated(current_user, *args, **kwargs):
        if current_user.role != 'admin':
            return jsonify({'message': 'Admin privilege required'}), 403
        return f(current_user, *args, **kwargs)
    return decorated


def _obj_id(doc):
    if not doc:
        return None
    # Custom ORM documents may expose ID via `id` or raw `_data['id']`
    direct_id = getattr(doc, 'id', None)
    if direct_id is not None:
        return str(direct_id)
    raw_data = getattr(doc, '_data', None) or {}
    raw_id = raw_data.get('id')
    return str(raw_id) if raw_id is not None else None


def _norm_id(value):
    return str(value) if value is not None else None


def _safe_ref(doc):
    if not doc:
        return None
    try:
        return {'_id': _obj_id(doc), 'name': getattr(doc, 'name', None)}
    except Exception:
        return None


def _serialize_degree(doc):
    return {
        '_id': _obj_id(doc),
        'name': doc.name,
        'isActive': doc.isActive,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
    }


def _serialize_major(doc):
    return {
        '_id': _obj_id(doc),
        'name': doc.name,
        'degree': {
            '_id': _obj_id(doc.degree),
            'name': doc.degree.name,
        } if doc.degree else None,
        'reportLanguage': doc.reportLanguage,
        'reportContentType': doc.reportContentType,
        'aiPromptContext': doc.aiPromptContext,
        'reportPolicy': doc.reportPolicy.to_mongo().to_dict() if doc.reportPolicy else {},
        'reportSections': [
            {
                'key': s.key,
                'title': s.title,
                'description': s.description,
            } for s in (doc.reportSections or [])
        ],
        'isActive': doc.isActive,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
    }


def _serialize_project_title(doc):
    return {
        '_id': _obj_id(doc),
        'title': doc.title,
        'major': {
            '_id': _obj_id(doc.major),
            'name': getattr(doc.major, 'name', None),
        } if doc.major else None,
        'degree': {
            '_id': _obj_id(doc.degree),
            'name': getattr(doc.degree, 'name', None),
        } if getattr(doc, 'degree', None) else None,
        'isActive': doc.isActive,
        'createdBy': {
            '_id': _obj_id(doc.createdBy),
            'name': getattr(doc.createdBy, 'name', None),
        } if getattr(doc, 'createdBy', None) else None,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
        'updatedAt': doc.updatedAt.isoformat() if getattr(doc, 'updatedAt', None) else None,
    }


def _normalize_text(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip().casefold()


def _find_existing_by_name(model_cls, name, extra_match=None):
    target_name = _normalize_text(name)
    if not target_name:
        return None

    for doc in model_cls.objects():
        if _normalize_text(getattr(doc, 'name', '')) != target_name:
            continue
        if extra_match and not extra_match(doc):
            continue
        return doc
    return None


def _resolve_reference_doc(model_cls, value):
    raw_value = value
    if isinstance(value, dict):
        raw_value = value.get('_id') or value.get('id') or value.get('name')

    raw_value = str(raw_value or '').strip()
    if not raw_value:
        return None

    doc = model_cls.objects(id=raw_value).first()
    if doc:
        return doc

    return _find_existing_by_name(model_cls, raw_value)


def _normalize_major_payload(data):
    normalized = {}

    if 'name' in data:
        normalized['name'] = str(data.get('name') or '').strip()

    if 'degree' in data:
        raw_degree = data.get('degree')
        degree_id = None
        if isinstance(raw_degree, dict):
            degree_id = raw_degree.get('_id') or raw_degree.get('id')
        else:
            degree_id = raw_degree

        degree_id = str(degree_id or '').strip()
        if not degree_id:
            raise ValueError('Degree is required')

        degree_doc = Degree.objects(id=degree_id).first()
        if not degree_doc:
            raise ValueError('Invalid degree')
        normalized['degree'] = degree_doc

    if 'reportLanguage' in data:
        normalized['reportLanguage'] = str(data.get('reportLanguage') or 'English').strip() or 'English'

    if 'reportContentType' in data:
        normalized['reportContentType'] = str(data.get('reportContentType') or 'Text').strip() or 'Text'

    if 'aiPromptContext' in data:
        normalized['aiPromptContext'] = str(data.get('aiPromptContext') or '')

    if 'isActive' in data:
        normalized['isActive'] = bool(data.get('isActive'))

    if 'reportPolicy' in data:
        raw_policy = data.get('reportPolicy')
        if raw_policy is None:
            normalized['reportPolicy'] = ReportPolicy()
        elif isinstance(raw_policy, dict):
            # Remove fields that are no longer needed
            filtered_policy = {k: v for k, v in raw_policy.items() if k not in ['allowedScriptsRegex', 'fallbackMessage']}
            normalized['reportPolicy'] = ReportPolicy(**filtered_policy)
        else:
            raise ValueError('reportPolicy must be an object')

    if 'reportSections' in data:
        raw_sections = data.get('reportSections')
        if raw_sections is None:
            normalized['reportSections'] = []
        elif not isinstance(raw_sections, list):
            raise ValueError('reportSections must be an array')
        else:
            sections = []
            for idx, raw in enumerate(raw_sections):
                if not isinstance(raw, dict):
                    raise ValueError(f'reportSections[{idx}] must be an object')

                key = str(raw.get('key') or '').strip()
                title = str(raw.get('title') or '').strip()
                description = str(raw.get('description') or '')

                if not key or not title:
                    raise ValueError(f'reportSections[{idx}] requires key and title')

                sections.append(ReportSection(key=key, title=title, description=description))
            normalized['reportSections'] = sections

    return normalized


def _serialize_university(doc):
    return {
        '_id': _obj_id(doc),
        'name': doc.name,
        'villageCityName': doc.villageCityName,
        'tehsil': doc.tehsil,
        'district': doc.district,
        'state': doc.state,
        'website': doc.website,
        'logo': getattr(doc, 'logo', ''),
        'approvalStatus': getattr(doc, 'approvalStatus', 'approved'),
        'rejectionReason': getattr(doc, 'rejectionReason', ''),
        'createdBy': {
            '_id': _obj_id(doc.createdBy),
            'name': doc.createdBy.name,
        } if getattr(doc, 'createdBy', None) else None,
        'isActive': doc.isActive,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
    }


def _serialize_college(doc):
    return {
        '_id': _obj_id(doc),
        'name': doc.name,
        'university': {
            '_id': _obj_id(doc.university),
            'name': doc.university.name,
        } if doc.university else None,
        'villageCityName': doc.villageCityName,
        'tehsil': doc.tehsil,
        'district': doc.district,
        'state': doc.state,
        'logo': doc.logo,
        'website': doc.website,
        'approvalStatus': getattr(doc, 'approvalStatus', 'approved'),
        'rejectionReason': getattr(doc, 'rejectionReason', ''),
        'createdBy': {
            '_id': _obj_id(doc.createdBy),
            'name': doc.createdBy.name,
        } if getattr(doc, 'createdBy', None) else None,
        'isActive': doc.isActive,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
    }


def _serialize_industry(doc):
    return {
        '_id': _obj_id(doc),
        'name': doc.name,
        'villageCityName': doc.villageCityName,
        'tehsil': doc.tehsil,
        'district': doc.district,
        'state': doc.state,
        'logo': doc.logo,
        'website': doc.website,
        'gstNumber': getattr(doc, 'gstNumber', ''),
        'industryDetails': getattr(doc, 'industryDetails', ''),
        'industryType': getattr(doc, 'industryType', ''),
        'industrySubType': getattr(doc, 'industrySubType', ''),
        'keyActivities': getattr(doc, 'keyActivities', []) or [],
        'approvalStatus': getattr(doc, 'approvalStatus', 'approved'),
        'rejectionReason': getattr(doc, 'rejectionReason', ''),
        'createdBy': {
            '_id': _obj_id(doc.createdBy),
            'name': doc.createdBy.name,
        } if getattr(doc, 'createdBy', None) else None,
        'isVerified': doc.isVerified,
        'isActive': doc.isActive,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
    }


def _serialize_user(doc, last_report=None):
    """Serialize a User document. Optionally include last report status."""
    return {
        '_id': _obj_id(doc),
        'name': doc.name,
        'email': doc.email,
        'role': doc.role,
        'isActive': doc.isActive,
        'villageCityName': doc.villageCityName,
        'state': doc.state,
        'phone': doc.phone,
        'whatsapp': getattr(doc, 'whatsapp', ''),
        'tehsil': doc.tehsil,
        'district': doc.district,
        'gender': getattr(doc, 'gender', ''),
        'semester': getattr(doc, 'semester', ''),
        'department': getattr(doc, 'department', ''),
        'rollNumber': getattr(doc, 'rollNumber', ''),
        'enrollmentNumber': getattr(doc, 'enrollmentNumber', ''),
        'supervisorName': doc.supervisorName,
        'supervisorContact': doc.supervisorContact,
        'profileCompleted': doc.profileCompleted,
        'college': _safe_ref(doc.college),
        'university': _safe_ref(doc.university),
        'industry': _safe_ref(doc.industry),
        'degree': _safe_ref(doc.degree),
        'major': _safe_ref(doc.major),
        'lastReportStatus': last_report.status if last_report else 'none',
        'lastReportId': _obj_id(last_report) if last_report else None,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
    }


def _serialize_service(doc):
    return {
        '_id': _obj_id(doc),
        'name': doc.name,
        'type': doc.type,
        'price': doc.price,
        'gstIncluded': doc.gstIncluded,
        'gstPercent': doc.gstPercent,
        'freeLimit': doc.freeLimit,
        'degreePricing': [
            {
                'degree': {
                    '_id': _obj_id(item.degree),
                    'name': item.degree.name,
                } if item.degree else None,
                'price': item.price,
            } for item in (doc.degreePricing or [])
        ],
        'description': doc.description,
        'isActive': doc.isActive,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
    }


def _serialize_payment(doc):
    service_val = doc.service
    if hasattr(service_val, 'id'):
        service_data = {
            '_id': str(service_val.id),
            'name': getattr(service_val, 'name', ''),
            'type': getattr(service_val, 'type', ''),
        }
    else:
        service_data = service_val

    return {
        '_id': _obj_id(doc),
        'user': {
            '_id': _obj_id(doc.user),
            'name': getattr(doc.user, 'name', None),
            'email': getattr(doc.user, 'email', None),
            'villageCityName': getattr(doc.user, 'villageCityName', None),
            'state': getattr(doc.user, 'state', None),
            'college': _safe_ref(getattr(doc.user, 'college', None)),
        } if doc.user else None,
        'service': service_data,
        'amount': doc.amount,
        'gstAmount': doc.gstAmount,
        'totalAmount': doc.totalAmount,
        'status': doc.status,
        'paymentMethod': doc.paymentMethod,
        'transactionId': doc.transactionId,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
    }


def _serialize_report(doc):
    university_ref = _safe_ref(doc.university)
    if not university_ref and getattr(doc, 'user', None):
        # Backward compatibility: some old reports may not store university on report.
        university_ref = _safe_ref(getattr(doc.user, 'university', None))

    return {
        '_id': _obj_id(doc),
        'projectTitle': doc.projectTitle,
        'status': doc.status,
        'createdAt': doc.createdAt.isoformat() if doc.createdAt else None,
        'user': {
            '_id': _obj_id(doc.user),
            'name': getattr(doc.user, 'name', None),
            'email': getattr(doc.user, 'email', None),
        } if doc.user else None,
        'degree': _safe_ref(doc.degree),
        'major': _safe_ref(doc.major),
        'college': _safe_ref(doc.college),
        'university': university_ref,
        'industry': _safe_ref(doc.industry),
    }


@admin_bp.route('/stats', methods=['GET'])
@admin_required
def get_stats(current_user):
    total_users = User.objects(role='student').count()
    total_reports = Report.objects.count()
    total_degrees = Degree.objects.count()
    total_majors = Major.objects.count()
    total_universities = University.objects.count()
    total_colleges = College.objects.count()
    total_industries = Industry.objects.count()
    generated = Report.objects(status__in=['generated', 'edited', 'final']).count()
    pending = Report.objects(status__in=['pending', 'generating']).count()
    total_payments = Payment.objects(status='completed').count()
    total_types = InternshipType.objects(isActive=True).count()
    total_revenue = sum([(p.totalAmount or 0) for p in Payment.objects(status='completed')])

    return jsonify({
        'totalUsers': total_users,
        'totalReports': total_reports,
        'totalDegrees': total_degrees,
        'totalMajors': total_majors,
        'totalUniversities': total_universities,
        'totalColleges': total_colleges,
        'totalIndustries': total_industries,
        'generated': generated,
        'pending': pending,
        'totalPayments': total_payments,
        'totalTypes': total_types,
        'totalRevenue': total_revenue,
    })


@admin_bp.route('/degrees', methods=['GET'])
@admin_required
def get_degrees(current_user):
    q = str(request.args.get('q', '')).strip()
    filters = {'name__icontains': q} if q else {}
    docs = Degree.objects(**filters).order_by('name')
    return jsonify([_serialize_degree(d) for d in docs])


@admin_bp.route('/degrees', methods=['POST'])
@admin_required
def create_degree(current_user):
    data = request.get_json() or {}
    name = str(data.get('name', '')).strip()
    if not name:
        return jsonify({'message': 'Name is required'}), 400

    doc = Degree(name=name, isActive=data.get('isActive', True))
    doc.save()
    return jsonify(_serialize_degree(doc)), 201


@admin_bp.route('/degrees/<degree_id>', methods=['PUT'])
@admin_required
def update_degree(current_user, degree_id):
    doc = Degree.objects(id=degree_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404

    data = request.get_json() or {}
    for field in ['name', 'isActive']:
        if field in data:
            setattr(doc, field, data[field])
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_degree(doc))


@admin_bp.route('/degrees/<degree_id>', methods=['DELETE'])
@admin_required
def delete_degree(current_user, degree_id):
    Major.objects(degree=degree_id).delete()
    Degree.objects(id=degree_id).delete()
    return jsonify({'message': 'Deleted with all majors'})


@admin_bp.route('/majors', methods=['GET'])
@admin_required
def get_majors(current_user):
    q = str(request.args.get('q', '')).strip()
    degree = str(request.args.get('degree', '')).strip()

    filters = {}
    if q:
        filters['name__icontains'] = q
    if degree:
        filters['degree'] = degree

    docs = Major.objects(**filters).order_by('name')
    return jsonify([_serialize_major(m) for m in docs])


@admin_bp.route('/majors/<major_id>', methods=['GET'])
@admin_required
def get_major(current_user, major_id):
    doc = Major.objects(id=major_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404
    return jsonify(_serialize_major(doc))


@admin_bp.route('/majors', methods=['POST'])
@admin_required
def create_major(current_user):
    data = request.get_json() or {}
    if not data.get('name') or not data.get('degree'):
        return jsonify({'message': 'Missing required fields'}), 400

    try:
        payload = _normalize_major_payload(data)
    except ValueError as exc:
        return jsonify({'message': str(exc)}), 400

    doc = Major(
        name=payload.get('name', str(data.get('name') or '').strip()),
        degree=payload.get('degree'),
        reportLanguage=payload.get('reportLanguage', 'English'),
        reportContentType=payload.get('reportContentType', 'Text'),
        aiPromptContext=payload.get('aiPromptContext', ''),
        isActive=payload.get('isActive', True),
    )
    if 'reportPolicy' in payload:
        doc.reportPolicy = payload['reportPolicy']
    if 'reportSections' in payload:
        doc.reportSections = payload['reportSections']

    doc.save()
    return jsonify(_serialize_major(doc)), 201


@admin_bp.route('/majors/<major_id>', methods=['PUT'])
@admin_required
def update_major(current_user, major_id):
    doc = Major.objects(id=major_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404

    data = request.get_json() or {}
    try:
        payload = _normalize_major_payload(data)
    except ValueError as exc:
        return jsonify({'message': str(exc)}), 400

    for field in [
        'name',
        'degree',
        'reportLanguage',
        'reportContentType',
        'aiPromptContext',
        'reportPolicy',
        'reportSections',
        'isActive',
    ]:
        if field in payload:
            setattr(doc, field, payload[field])
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_major(doc))


@admin_bp.route('/majors/<major_id>', methods=['DELETE'])
@admin_required
def delete_major(current_user, major_id):
    Major.objects(id=major_id).delete()
    return jsonify({'message': 'Deleted'})


@admin_bp.route('/project-titles', methods=['GET'])
@admin_required
def get_project_titles(current_user):
    major_id = str(request.args.get('major', '')).strip()
    q = str(request.args.get('q', '')).strip()

    docs = list(ProjectTitle.objects().order_by('title'))
    if major_id:
        docs = [doc for doc in docs if str(_obj_id(doc.major)) == major_id]
    if q:
        q_lower = q.lower()
        docs = [doc for doc in docs if q_lower in str(doc.title or '').lower()]

    return jsonify([_serialize_project_title(doc) for doc in docs])


@admin_bp.route('/project-titles', methods=['POST'])
@admin_required
def create_project_title(current_user):
    data = request.get_json() or {}
    title = str(data.get('title', '')).strip()
    major = _resolve_reference_doc(Major, data.get('major'))
    if not title or not major:
        return jsonify({'message': 'title and major are required'}), 400

    degree = _resolve_reference_doc(Degree, data.get('degree')) or getattr(major, 'degree', None)

    existing = next(
        (
            doc for doc in ProjectTitle.objects()
            if _normalize_text(doc.title) == _normalize_text(title)
            and str(_obj_id(doc.major)) == str(_obj_id(major))
        ),
        None,
    )
    if existing:
        return jsonify(_serialize_project_title(existing)), 200

    doc = ProjectTitle(
        title=title,
        major=major,
        degree=degree,
        createdBy=current_user.id,
        isActive=bool(data.get('isActive', True)),
    )
    doc.save()
    return jsonify(_serialize_project_title(doc)), 201


@admin_bp.route('/project-titles/<project_title_id>', methods=['PUT'])
@admin_required
def update_project_title(current_user, project_title_id):
    doc = ProjectTitle.objects(id=project_title_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404

    data = request.get_json() or {}
    if 'title' in data:
        title = str(data.get('title', '')).strip()
        if not title:
            return jsonify({'message': 'title cannot be empty'}), 400
        doc.title = title

    if 'major' in data:
        major = _resolve_reference_doc(Major, data.get('major'))
        if not major:
            return jsonify({'message': 'Invalid major'}), 400
        doc.major = major
        if 'degree' not in data:
            doc.degree = getattr(major, 'degree', None)

    if 'degree' in data:
        degree = _resolve_reference_doc(Degree, data.get('degree'))
        if data.get('degree') and not degree:
            return jsonify({'message': 'Invalid degree'}), 400
        doc.degree = degree

    if 'isActive' in data:
        doc.isActive = bool(data.get('isActive'))

    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_project_title(doc))


@admin_bp.route('/project-titles/<project_title_id>', methods=['DELETE'])
@admin_required
def delete_project_title(current_user, project_title_id):
    ProjectTitle.objects(id=project_title_id).delete()
    return jsonify({'message': 'Deleted'})


@admin_bp.route('/universities', methods=['GET'])
@admin_required
def get_universities(current_user):
    q = str(request.args.get('q', '')).strip()
    status_filter = str(request.args.get('status', '')).strip().lower()
    pending_only = str(request.args.get('pending', '')).strip().lower() in ('1', 'true', 'yes', 'on')

    docs = list(University.objects().order_by('name'))
    if q:
        q_lower = q.lower()
        docs = [doc for doc in docs if q_lower in str(doc.name or '').lower()]
    if pending_only:
        status_filter = 'pending'
    if status_filter in ('approved', 'pending', 'rejected'):
        docs = [doc for doc in docs if getattr(doc, 'approvalStatus', 'approved') == status_filter]
    return jsonify([_serialize_university(d) for d in docs])


@admin_bp.route('/universities', methods=['POST'])
@admin_required
def create_university(current_user):
    data = request.get_json() or {}
    name = str(data.get('name', '')).strip()
    if not name:
        return jsonify({'message': 'Name is required'}), 400

    existing = _find_existing_by_name(University, name)
    if existing:
        return jsonify(_serialize_university(existing)), 200

    doc = University(
        name=name,
        villageCityName=str(data.get('villageCityName', '')).strip(),
        tehsil=str(data.get('tehsil', '')).strip(),
        district=str(data.get('district', '')).strip(),
        state=str(data.get('state', '')).strip(),
        website=str(data.get('website', '')).strip(),
        logo=str(data.get('logo', '')).strip(),
        createdBy=current_user.id,
        isVerified=bool(data.get('isVerified', True)),
        isActive=bool(data.get('isActive', True)),
        approvalStatus=str(data.get('approvalStatus', 'approved') or 'approved').strip().lower() or 'approved',
        rejectionReason=str(data.get('rejectionReason', '')).strip(),
    )
    doc.save()
    return jsonify(_serialize_university(doc)), 201


@admin_bp.route('/universities/merge', methods=['POST'])
@admin_required
def merge_universities(current_user):
    data = request.get_json() or {}
    source_id = data.get('sourceId')
    target_id = data.get('targetId')
    if not source_id or not target_id:
        return jsonify({'message': 'sourceId and targetId are required'}), 400

    College.objects(university=source_id).update(set__university=target_id)
    User.objects(university=source_id).update(set__university=target_id)
    Report.objects(university=source_id).update(set__university=target_id)
    University.objects(id=source_id).delete()
    return jsonify({'message': 'Merged successfully'})


@admin_bp.route('/universities/<university_id>', methods=['PUT'])
@admin_required
def update_university(current_user, university_id):
    doc = University.objects(id=university_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404

    data = request.get_json() or {}
    for field in [
        'name', 'villageCityName', 'tehsil', 'district', 'state',
        'website', 'logo', 'isVerified', 'isActive', 'approvalStatus', 'rejectionReason'
    ]:
        if field in data:
            setattr(doc, field, data[field])
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_university(doc))


@admin_bp.route('/universities/<university_id>', methods=['DELETE'])
@admin_required
def delete_university(current_user, university_id):
    University.objects(id=university_id).delete()
    return jsonify({'message': 'Deleted'})


@admin_bp.route('/universities/<university_id>/approve', methods=['PUT'])
@admin_required
def approve_university(current_user, university_id):
    doc = University.objects(id=university_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404
    doc.approvalStatus = 'approved'
    doc.isVerified = True
    doc.rejectionReason = ''
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_university(doc))


@admin_bp.route('/universities/<university_id>/reject', methods=['PUT'])
@admin_required
def reject_university(current_user, university_id):
    doc = University.objects(id=university_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404
    data = request.get_json() or {}
    doc.approvalStatus = 'rejected'
    doc.isVerified = False
    doc.rejectionReason = str(data.get('reason', '')).strip()
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_university(doc))


@admin_bp.route('/colleges', methods=['GET'])
@admin_required
def get_colleges(current_user):
    q = str(request.args.get('q', '')).strip()
    university_id = str(request.args.get('university', '')).strip()
    status_filter = str(request.args.get('status', '')).strip().lower()
    pending_only = str(request.args.get('pending', '')).strip().lower() in ('1', 'true', 'yes', 'on')

    docs = list(College.objects().order_by('name'))
    if q:
        q_lower = q.lower()
        docs = [doc for doc in docs if q_lower in str(doc.name or '').lower()]
    if university_id:
        docs = [doc for doc in docs if str(_obj_id(doc.university)) == university_id]
    if pending_only:
        status_filter = 'pending'
    if status_filter in ('approved', 'pending', 'rejected'):
        docs = [doc for doc in docs if getattr(doc, 'approvalStatus', 'approved') == status_filter]
    return jsonify([_serialize_college(d) for d in docs])


@admin_bp.route('/colleges', methods=['POST'])
@admin_required
def create_college(current_user):
    data = request.get_json() or {}
    name = str(data.get('name', '')).strip()
    university = _resolve_reference_doc(University, data.get('university'))
    if not name or not university:
        return jsonify({'message': 'name and university are required'}), 400

    existing = _find_existing_by_name(
        College,
        name,
        extra_match=lambda doc: str(_obj_id(doc.university)) == str(_obj_id(university)),
    )
    if existing:
        return jsonify(_serialize_college(existing)), 200

    doc = College(
        name=name,
        university=university,
        villageCityName=str(data.get('villageCityName', '')).strip(),
        tehsil=str(data.get('tehsil', '')).strip(),
        district=str(data.get('district', '')).strip(),
        state=str(data.get('state', '')).strip(),
        website=str(data.get('website', '')).strip(),
        logo=str(data.get('logo', '')).strip(),
        createdBy=current_user.id,
        isVerified=bool(data.get('isVerified', True)),
        isActive=bool(data.get('isActive', True)),
        approvalStatus=str(data.get('approvalStatus', 'approved') or 'approved').strip().lower() or 'approved',
        rejectionReason=str(data.get('rejectionReason', '')).strip(),
    )
    doc.save()
    return jsonify(_serialize_college(doc)), 201


@admin_bp.route('/colleges/merge', methods=['POST'])
@admin_required
def merge_colleges(current_user):
    data = request.get_json() or {}
    source_id = data.get('sourceId')
    target_id = data.get('targetId')
    if not source_id or not target_id:
        return jsonify({'message': 'sourceId and targetId are required'}), 400

    User.objects(college=source_id).update(set__college=target_id)
    Report.objects(college=source_id).update(set__college=target_id)
    College.objects(id=source_id).delete()
    return jsonify({'message': 'Merged successfully'})


@admin_bp.route('/colleges/<college_id>', methods=['PUT'])
@admin_required
def update_college(current_user, college_id):
    doc = College.objects(id=college_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404

    data = request.get_json() or {}
    for field in [
        'name', 'university', 'villageCityName', 'tehsil', 'district',
        'state', 'website', 'logo', 'isVerified', 'isActive', 'approvalStatus', 'rejectionReason'
    ]:
        if field in data:
            if field == 'university':
                resolved = _resolve_reference_doc(University, data[field])
                if not resolved:
                    return jsonify({'message': 'Invalid university'}), 400
                doc.university = resolved
            else:
                setattr(doc, field, data[field])
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_college(doc))


@admin_bp.route('/colleges/<college_id>', methods=['DELETE'])
@admin_required
def delete_college(current_user, college_id):
    College.objects(id=college_id).delete()
    return jsonify({'message': 'Deleted'})


@admin_bp.route('/colleges/<college_id>/approve', methods=['PUT'])
@admin_required
def approve_college(current_user, college_id):
    doc = College.objects(id=college_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404
    doc.approvalStatus = 'approved'
    doc.isVerified = True
    doc.rejectionReason = ''
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_college(doc))


@admin_bp.route('/colleges/<college_id>/reject', methods=['PUT'])
@admin_required
def reject_college(current_user, college_id):
    doc = College.objects(id=college_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404
    data = request.get_json() or {}
    doc.approvalStatus = 'rejected'
    doc.isVerified = False
    doc.rejectionReason = str(data.get('reason', '')).strip()
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_college(doc))


@admin_bp.route('/industries', methods=['GET'])
@admin_required
def get_industries(current_user):
    q = str(request.args.get('q', '')).strip()
    status_filter = str(request.args.get('status', '')).strip()  # 'pending', 'approved', 'rejected'
    filters = {}
    if q:
        filters['name__icontains'] = q
    if status_filter in ('pending', 'approved', 'rejected'):
        filters['approvalStatus'] = status_filter
    docs = Industry.objects(**filters).order_by('name')
    return jsonify([_serialize_industry(d) for d in docs])


@admin_bp.route('/industries', methods=['POST'])
@admin_required
def create_industry(current_user):
    data = request.get_json() or {}
    name = str(data.get('name', '')).strip()
    if not name:
        return jsonify({'message': 'Name is required'}), 400

    existing = _find_existing_by_name(Industry, name)
    if existing:
        return jsonify(_serialize_industry(existing)), 200

    doc = Industry(
        name=name,
        villageCityName=str(data.get('villageCityName', '')).strip(),
        tehsil=str(data.get('tehsil', '')).strip(),
        district=str(data.get('district', '')).strip(),
        state=str(data.get('state', '')).strip(),
        website=str(data.get('website', '')).strip(),
        logo=str(data.get('logo', '')).strip(),
        gstNumber=str(data.get('gstNumber', '')).strip(),
        industryDetails=str(data.get('industryDetails', '')).strip(),
        industryType=str(data.get('industryType', '')).strip(),
        industrySubType=str(data.get('industrySubType', '')).strip(),
        keyActivities=data.get('keyActivities', []) if isinstance(data.get('keyActivities', []), list) else [],
        createdBy=current_user.id,
        approvalStatus=str(data.get('approvalStatus', 'approved') or 'approved').strip().lower() or 'approved',
        isVerified=bool(data.get('isVerified', True)),
        isActive=bool(data.get('isActive', True)),
    )
    doc.save()
    return jsonify(_serialize_industry(doc)), 201


@admin_bp.route('/industries/merge', methods=['POST'])
@admin_required
def merge_industries(current_user):
    data = request.get_json() or {}
    source_id = data.get('sourceId')
    target_id = data.get('targetId')
    if not source_id or not target_id:
        return jsonify({'message': 'sourceId and targetId are required'}), 400

    User.objects(industry=source_id).update(set__industry=target_id)
    Report.objects(industry=source_id).update(set__industry=target_id)
    Industry.objects(id=source_id).delete()
    return jsonify({'message': 'Merged successfully'})


@admin_bp.route('/industries/<industry_id>', methods=['PUT'])
@admin_required
def update_industry(current_user, industry_id):
    doc = Industry.objects(id=industry_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404

    data = request.get_json() or {}
    for field in [
        'name', 'villageCityName', 'tehsil', 'district', 'state',
        'website', 'logo', 'isVerified', 'isActive',
        'gstNumber', 'industryDetails', 'industryType', 'industrySubType', 'keyActivities', 'approvalStatus', 'rejectionReason'
    ]:
        if field in data:
            setattr(doc, field, data[field])
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_industry(doc))


@admin_bp.route('/industries/<industry_id>', methods=['DELETE'])
@admin_required
def delete_industry(current_user, industry_id):
    Industry.objects(id=industry_id).delete()
    return jsonify({'message': 'Deleted'})


@admin_bp.route('/industries/<industry_id>/approve', methods=['PUT'])
@admin_required
def approve_industry(current_user, industry_id):
    """Approve a student-submitted industry."""
    doc = Industry.objects(id=industry_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404
    doc.approvalStatus = 'approved'
    doc.isVerified = True
    doc.rejectionReason = ''
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_industry(doc))


@admin_bp.route('/industries/<industry_id>/reject', methods=['PUT'])
@admin_required
def reject_industry(current_user, industry_id):
    """Reject a student-submitted industry with optional reason."""
    doc = Industry.objects(id=industry_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404
    data = request.get_json() or {}
    doc.approvalStatus = 'rejected'
    doc.rejectionReason = str(data.get('reason', '')).strip()
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_industry(doc))


@admin_bp.route('/users', methods=['GET'])
@admin_required
def get_users(current_user):
    q = str(request.args.get('q', '')).strip()
    university_id = str(request.args.get('university', '')).strip()
    degree_id = str(request.args.get('degree', '')).strip()
    report_status_filter = str(request.args.get('report_status', '')).strip()

    users_qs = User.objects(role='student')

    if q:
        users_qs = users_qs.filter(__raw__={
            '$or': [
                {'name': {'$regex': q, '$options': 'i'}},
                {'email': {'$regex': q, '$options': 'i'}},
            ]
        })

    docs = list(users_qs.order_by('-createdAt'))

    # Apply university and degree filters in Python (custom ORM limitation)
    if university_id:
        docs = [u for u in docs if u._data.get('university') == university_id]
    if degree_id:
        docs = [u for u in docs if u._data.get('degree') == degree_id]

    # Fetch last report for each user efficiently
    all_reports = list(Report.objects().order_by('-createdAt'))

    # Build a map: normalized user_id -> most recent Report object
    last_report_map = {}
    for r in all_reports:
        uid = _norm_id(r._data.get('user'))
        if uid and uid not in last_report_map:
            last_report_map[uid] = r

    # Apply report status filter
    if report_status_filter:
        valid_statuses = {
            'generated': ['generated', 'edited', 'final'],
            'pending': ['pending', 'generating'],
            'error': ['error'],
            'none': [],
        }
        if report_status_filter == 'none':
            docs = [
                u for u in docs
                if _norm_id(u._data.get('id', getattr(u, 'id', None))) not in last_report_map
            ]
        elif report_status_filter in valid_statuses:
            target_statuses = valid_statuses[report_status_filter]
            docs = [
                u for u in docs
                if (
                    last_report_map.get(_norm_id(u._data.get('id', getattr(u, 'id', None)))) and
                    last_report_map[_norm_id(u._data.get('id', getattr(u, 'id', None)))].status in target_statuses
                )
            ]

    result = []
    for u in docs:
        uid = _norm_id(u._data.get('id', getattr(u, 'id', None)))
        lr = last_report_map.get(uid)
        result.append(_serialize_user(u, last_report=lr))

    return jsonify(result)


@admin_bp.route('/users/<user_id>/toggle', methods=['PUT'])
@admin_required
def toggle_user(current_user, user_id):
    doc = User.objects(id=user_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404
    doc.isActive = not bool(doc.isActive)
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_user(doc))


@admin_bp.route('/users/<user_id>', methods=['DELETE'])
@admin_required
def delete_user(current_user, user_id):
    User.objects(id=user_id).delete()
    Report.objects(user=user_id).delete()
    Payment.objects(user=user_id).delete()
    return jsonify({'message': 'Deleted'})


@admin_bp.route('/users/<user_id>', methods=['GET'])
@admin_required
def get_user(current_user, user_id):
    doc = User.objects(id=user_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404
    return jsonify(_serialize_user(doc))


@admin_bp.route('/users/<user_id>/impersonate', methods=['POST'])
@admin_required
def impersonate_user(current_user, user_id):
    """Generate a short-lived 15-min JWT for admin to log in as a student."""
    target = User.objects(id=user_id).first()
    if not target or target.role != 'student':
        return jsonify({'message': 'Not found or not a student'}), 404

    if not target.isActive:
        return jsonify({'message': 'Cannot impersonate a disabled account'}), 403

    secret = os.getenv('JWT_SECRET')
    if not secret:
        return jsonify({'message': 'JWT_SECRET not configured'}), 500

    payload = {
        'userId': str(target.id),
        'role': target.role,
        'impersonatedBy': str(current_user.id),
        'exp': dt.datetime.utcnow() + dt.timedelta(minutes=15),
        'iat': dt.datetime.utcnow(),
    }
    token = jwt.encode(payload, secret, algorithm='HS256')

    print(f"[IMPERSONATE] Admin '{current_user.email}' impersonating student '{target.email}'")

    return jsonify({
        'token': token,
        'studentName': target.name,
        'studentEmail': target.email,
        'expiresInMinutes': 15,
    }), 200


@admin_bp.route('/users/<user_id>/generate-report', methods=['POST'])
@admin_required
def admin_generate_report(current_user, user_id):
    """Admin triggers report generation on behalf of a student.
    Accepts same payload as POST /api/reports/ but uses target_user's profile data.
    Required fields in body: major, projectTitle, briefDescription
    """
    from routes.reports import _resolve_public_base_url

    target_user = User.objects(id=user_id).first()
    if not target_user:
        return jsonify({'message': 'User not found'}), 404

    data = request.get_json() or {}
    major_id = str(data.get('major', '') or '').strip()
    project_title = str(data.get('projectTitle', '') or '').strip()
    brief_description = str(data.get('briefDescription', '') or '').strip()

    if not major_id or not project_title or not brief_description:
        return jsonify({'message': 'major, projectTitle, and briefDescription are required'}), 400

    major_doc = Major.objects(id=major_id).first()
    if not major_doc:
        return jsonify({'message': 'Major not found'}), 404

    industry_id = str(data.get('industry', '') or '').strip()
    if not industry_id and target_user.industry:
        industry_id = str(target_user.industry.id)

    report = Report(
        user=target_user.id,
        degree=major_doc.degree.id if major_doc.degree else None,
        major=major_doc.id,
        college=target_user.college.id if target_user.college else None,
        university=target_user.university.id if target_user.university else None,
        industry=industry_id or None,
        rollNumber=data.get('rollNumber', getattr(target_user, 'rollNumber', '')),
        studentEmail=target_user.email,
        reportLanguage=major_doc.reportLanguage,
        projectTitle=project_title,
        internshipTitle=str(data.get('internshipTitle', '') or ''),
        academicYear=str(data.get('academicYear', '') or ''),
        duration=str(data.get('duration', '') or ''),
        startDate=str(data.get('startDate', '') or ''),
        endDate=str(data.get('endDate', '') or ''),
        positionTitle=str(data.get('positionTitle', '') or ''),
        supervisorName=str(data.get('supervisorName', '') or getattr(target_user, 'supervisorName', '')),
        supervisorContact=str(data.get('supervisorContact', '') or getattr(target_user, 'supervisorContact', '')),
        briefDescription=brief_description,
        keySkills=str(data.get('keySkills', '') or ''),
        status='generating',
    )
    report.save()

    import requests as req_lib

    base_backend_url = _resolve_public_base_url(request)
    col_name = target_user.college.name if target_user.college else ''
    uni_name = target_user.university.name if target_user.university else ''
    ind_doc = Industry.objects(id=industry_id).first() if industry_id else None
    ind_name = ind_doc.name if ind_doc else ''

    payload = {
        'reportId': str(report.id),
        'callbackUrl': f"{base_backend_url}/api/reports/{report.id}/generated",
        'student': {
            'name': target_user.name,
            'email': target_user.email,
            'rollNumber': report.rollNumber,
            'enrollmentNumber': getattr(target_user, 'enrollmentNumber', ''),
            'villageCityName': getattr(target_user, 'villageCityName', ''),
            'district': getattr(target_user, 'district', ''),
            'state': getattr(target_user, 'state', ''),
        },
        'college': {
            'name': col_name,
            'villageCityName': target_user.college.villageCityName if target_user.college else '',
            'district': target_user.college.district if target_user.college else '',
            'state': target_user.college.state if target_user.college else '',
            'website': target_user.college.website if target_user.college else '',
        },
        'university': {
            'name': uni_name,
            'villageCityName': target_user.university.villageCityName if target_user.university else '',
            'district': target_user.university.district if target_user.university else '',
            'state': target_user.university.state if target_user.university else '',
        },
        'industry': {
            'name': ind_name,
            'villageCityName': ind_doc.villageCityName if ind_doc else '',
            'district': ind_doc.district if ind_doc else '',
            'state': ind_doc.state if ind_doc else '',
            'website': ind_doc.website if ind_doc else '',
            'supervisorName': report.supervisorName,
        },
        'academic': {
            'degree': major_doc.degree.name if major_doc.degree else '',
            'major': major_doc.name,
            'university': uni_name,
            'college': col_name,
        },
        'internship': {
            'industryName': ind_name,
            'supervisorName': report.supervisorName,
            'supervisorContact': report.supervisorContact,
            'projectTitle': report.projectTitle,
            'internshipTitle': report.internshipTitle,
            'academicYear': report.academicYear,
            'duration': report.duration,
            'startDate': report.startDate,
            'endDate': report.endDate,
            'positionTitle': report.positionTitle,
            'briefDescription': report.briefDescription,
            'keySkills': report.keySkills,
        },
        'reportConfig': {
            'language': major_doc.reportLanguage,
            'contentType': major_doc.reportContentType,
            'policy': major_doc.reportPolicy.to_mongo().to_dict() if major_doc.reportPolicy else {},
            'aiContext': major_doc.aiPromptContext,
            'sections': [
                {'key': s.key, 'title': s.title, 'description': s.description}
                for s in (major_doc.reportSections or [])
            ],
        },
    }

    n8n_url = os.getenv('N8N_WEBHOOK_URL')
    callback_secret = os.getenv('N8N_CALLBACK_SECRET', '')
    if n8n_url:
        try:
            headers = {'Content-Type': 'application/json'}
            if callback_secret:
                headers['X-Callback-Secret'] = callback_secret
            n8n_response = req_lib.post(n8n_url, json=payload, headers=headers, timeout=120)
            if not n8n_response.ok:
                report.status = 'error'
                report.errorMessage = f'Generation service returned error: {n8n_response.status_code}'
                report.save()
        except req_lib.exceptions.Timeout:
            pass
        except Exception as e:
            report.status = 'error'
            report.errorMessage = f'Generation service error: {str(e)}'
            report.save()

    return jsonify({'message': 'Generating...', 'reportId': str(report.id)}), 201


def _send_email_with_attachment(recipient_email, recipient_name, subject, body_text, attachment_bytes, attachment_filename):
    """Send an email with a PDF attachment. Uses the same SMTP config as auth.py."""
    smtp_host = os.getenv('SMTP_HOST', '').strip()
    smtp_port = int(str(os.getenv('SMTP_PORT', '587')).strip() or '587')
    smtp_user = os.getenv('SMTP_USER', '').strip()
    smtp_pass = os.getenv('SMTP_PASS', '').strip()
    sender_email = os.getenv('SMTP_FROM_EMAIL', smtp_user).strip()
    sender_name = os.getenv('SMTP_FROM_NAME', 'ReportGen').strip() or 'ReportGen'
    use_ssl_env = str(os.getenv('SMTP_USE_SSL', 'false')).strip().lower()
    use_ssl = use_ssl_env in ('1', 'true', 'yes', 'on')

    if not smtp_host or not sender_email:
        raise RuntimeError('SMTP is not configured. Set SMTP_HOST and SMTP_FROM_EMAIL in .env')

    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = f'{sender_name} <{sender_email}>'
    msg['To'] = recipient_email
    msg.set_content(body_text)
    msg.add_attachment(attachment_bytes, maintype='application', subtype='pdf',
                       filename=attachment_filename)

    if use_ssl:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, context=ssl.create_default_context(), timeout=30) as server:
            if smtp_user and smtp_pass:
                server.login(smtp_user, smtp_pass)
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
            server.ehlo()
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
            if smtp_user and smtp_pass:
                server.login(smtp_user, smtp_pass)
            server.send_message(msg)


@admin_bp.route('/reports/<report_id>/email', methods=['POST'])
@admin_required
def email_report(current_user, report_id):
    """Generate the PDF for a report and email it to the student."""
    from routes.reports import (
        _build_pdf_sections, _resolve_cover_logos, _resolve_layout_settings,
        _resolve_public_base_url, _sanitize_content_map,
    )
    from utils.pdf import generate_pdf_from_html

    r = Report.objects(id=report_id).first()
    if not r:
        return jsonify({'message': 'Report not found'}), 404

    student = r.user
    if not student:
        return jsonify({'message': 'Report has no associated student'}), 400

    recipient_email = str(student.email or '').strip()
    if not recipient_email:
        return jsonify({'message': 'Student has no email address'}), 400

    content = r.editedContent or r.generatedContent or {}
    if not content:
        return jsonify({'message': 'Report has no generated content yet'}), 400

    try:
        sections = _build_pdf_sections(r, content, request)
        cover_logos = _resolve_cover_logos(content, r, request)
        layout_settings = _resolve_layout_settings(content, r)

        college = College.objects(id=r.college.id).first() if r.college else None
        university = University.objects(id=r.university.id).first() if r.university else None
        industry = Industry.objects(id=r.industry.id).first() if r.industry else None

        html_string = render_template(
            'pdf_template.html',
            report=r,
            college=college,
            university=university,
            industry=industry,
            cover_logos=cover_logos,
            layout_settings=layout_settings,
            sections=sections,
        )
        base_url = _resolve_public_base_url(request)
        html_string = html_string.replace('<head>', f'<head><base href="{base_url}/">', 1)
        pdf_bytes = generate_pdf_from_html(
            html_string, base_url=base_url,
            student_name=student.name if student else 'Student',
        )
    except Exception as e:
        return jsonify({'message': f'PDF generation failed: {str(e)}'}), 500

    file_name = f"{(r.projectTitle or 'Internship_Report').strip()}.pdf"
    subject = f"Your Internship Report — {r.projectTitle or 'Report'}"
    body = (
        f"Dear {student.name or 'Student'},\n\n"
        f"Your internship report '{r.projectTitle}' is attached.\n\n"
        f"Regards,\nReportGen Team"
    )

    try:
        _send_email_with_attachment(
            recipient_email=recipient_email,
            recipient_name=student.name or 'Student',
            subject=subject,
            body_text=body,
            attachment_bytes=pdf_bytes,
            attachment_filename=file_name,
        )
    except RuntimeError as e:
        return jsonify({'message': str(e), 'smtpConfigured': False}), 503
    except Exception as e:
        return jsonify({'message': f'Failed to send email: {str(e)}'}), 500

    return jsonify({'message': f'Report sent successfully to {recipient_email}'}), 200


@admin_bp.route('/users/<user_id>/reset-password', methods=['POST'])
@admin_required
def admin_reset_password(current_user, user_id):
    """Generate a secure random password, set it, and email it to the student."""
    target = User.objects(id=user_id).first()
    if not target:
        return jsonify({'message': 'Not found'}), 404

    # Generate a password that meets validation rules: 8+ chars, 1 uppercase, 1 digit
    raw = secrets.token_urlsafe(10)
    # Ensure it has at least one uppercase letter and one digit (token_urlsafe is alphanumeric + symbols)
    new_password = 'R' + raw[:4] + '7' + raw[4:]

    target.set_password(new_password)
    target.updatedAt = datetime.utcnow()
    target.save()

    # Try to email the new password
    smtp_configured = bool(os.getenv('SMTP_HOST', '').strip() and os.getenv('SMTP_FROM_EMAIL', '').strip())
    email_sent = False
    if smtp_configured and target.email:
        try:
            smtp_host = os.getenv('SMTP_HOST', '').strip()
            smtp_port = int(str(os.getenv('SMTP_PORT', '587')).strip() or '587')
            smtp_user = os.getenv('SMTP_USER', '').strip()
            smtp_pass = os.getenv('SMTP_PASS', '').strip()
            sender_email = os.getenv('SMTP_FROM_EMAIL', smtp_user).strip()
            sender_name = os.getenv('SMTP_FROM_NAME', 'ReportGen Support').strip() or 'ReportGen Support'
            use_ssl = str(os.getenv('SMTP_USE_SSL', 'false')).strip().lower() in ('1', 'true', 'yes', 'on')

            msg = EmailMessage()
            msg['Subject'] = 'Your ReportGen Password Has Been Reset'
            msg['From'] = f'{sender_name} <{sender_email}>'
            msg['To'] = target.email
            msg.set_content(
                f"Hi {target.name or 'Student'},\n\n"
                f"Your password has been reset by an administrator.\n\n"
                f"New Password: {new_password}\n\n"
                f"Please login and change your password immediately.\n\n"
                f"Regards,\nReportGen Team"
            )

            if use_ssl:
                with smtplib.SMTP_SSL(smtp_host, smtp_port, context=ssl.create_default_context(), timeout=20) as server:
                    if smtp_user and smtp_pass:
                        server.login(smtp_user, smtp_pass)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
                    server.ehlo()
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
                    if smtp_user and smtp_pass:
                        server.login(smtp_user, smtp_pass)
                    server.send_message(msg)
            email_sent = True
        except Exception as e:
            print(f"[RESET_PASSWORD] Email failed: {e}")

    return jsonify({
        'message': 'Password reset successfully',
        'newPassword': new_password,
        'emailSent': email_sent,
        'studentEmail': target.email,
    }), 200


@admin_bp.route('/users/<user_id>/email', methods=['PUT'])
@admin_required
def update_user_email(current_user, user_id):
    """Update a student's email address with uniqueness validation."""
    import re

    target = User.objects(id=user_id).first()
    if not target:
        return jsonify({'message': 'Not found'}), 404

    data = request.get_json() or {}
    new_email = str(data.get('email', '') or '').strip().lower()

    if not new_email:
        return jsonify({'message': 'Email is required'}), 400

    email_pattern = r'^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$'
    if not re.match(email_pattern, new_email):
        return jsonify({'message': 'Invalid email format'}), 400

    existing = User.objects(email=new_email).first()
    if existing and str(existing.id) != str(target.id):
        return jsonify({'message': 'Email is already registered to another account'}), 409

    old_email = target.email
    target.email = new_email
    target.updatedAt = datetime.utcnow()
    target.save()

    print(f"[UPDATE_EMAIL] Admin '{current_user.email}' changed student email: '{old_email}' → '{new_email}'")

    return jsonify({
        'message': 'Email updated successfully',
        'oldEmail': old_email,
        'newEmail': new_email,
    }), 200


@admin_bp.route('/services', methods=['GET'])
@admin_required
def get_services(current_user):
    docs = Service.objects().order_by('name')
    return jsonify([_serialize_service(s) for s in docs])


@admin_bp.route('/services', methods=['POST'])
@admin_required
def create_service(current_user):
    data = request.get_json() or {}
    if not data.get('name') or not data.get('type'):
        return jsonify({'message': 'name and type are required'}), 400

    doc = Service(
        name=data['name'],
        type=data['type'],
        price=float(data.get('price', data.get('basePrice', 0)) or 0),
        gstIncluded=bool(data.get('gstIncluded', False)),
        gstPercent=int(data.get('gstPercent', 18) or 18),
        freeLimit=int(data.get('freeLimit', 0) or 0),
        description=data.get('description', ''),
        isActive=bool(data.get('isActive', True)),
    )
    if 'degreePricing' in data and isinstance(data['degreePricing'], list):
        doc.degreePricing = data['degreePricing']

    doc.save()
    return jsonify(_serialize_service(doc)), 201


@admin_bp.route('/services/<service_id>', methods=['PUT'])
@admin_required
def update_service(current_user, service_id):
    doc = Service.objects(id=service_id).first()
    if not doc:
        return jsonify({'message': 'Not found'}), 404

    data = request.get_json() or {}
    field_map = {
        'name': 'name',
        'type': 'type',
        'price': 'price',
        'basePrice': 'price',
        'gstIncluded': 'gstIncluded',
        'gstPercent': 'gstPercent',
        'freeLimit': 'freeLimit',
        'description': 'description',
        'degreePricing': 'degreePricing',
        'isActive': 'isActive',
    }
    for in_field, model_field in field_map.items():
        if in_field in data:
            setattr(doc, model_field, data[in_field])
    doc.updatedAt = datetime.utcnow()
    doc.save()
    return jsonify(_serialize_service(doc))


@admin_bp.route('/services/<service_id>', methods=['DELETE'])
@admin_required
def delete_service(current_user, service_id):
    Service.objects(id=service_id).delete()
    return jsonify({'message': 'Deleted'})


@admin_bp.route('/payments', methods=['GET'])
@admin_required
def get_payments(current_user):
    from_date = str(request.args.get('from', '')).strip()
    to_date = str(request.args.get('to', '')).strip()

    filters = {}
    created_filter = {}
    if from_date:
        try:
            created_filter['$gte'] = datetime.fromisoformat(from_date)
        except ValueError:
            pass
    if to_date:
        try:
            created_filter['$lte'] = datetime.fromisoformat(to_date)
        except ValueError:
            pass

    if created_filter:
        filters['createdAt'] = created_filter

    docs = Payment.objects(__raw__=filters).order_by('-createdAt')
    return jsonify([_serialize_payment(p) for p in docs])


@admin_bp.route('/reports', methods=['GET'])
@admin_required
def get_reports(current_user):
    docs = Report.objects().order_by('-createdAt')
    return jsonify([_serialize_report(r) for r in docs])


@admin_bp.route('/reports/<report_id>', methods=['DELETE'])
@admin_required
def delete_report(current_user, report_id):
    Report.objects(id=report_id).delete()
    return jsonify({'message': 'Deleted'})
