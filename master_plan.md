# MASTER DEVELOPMENT PLAN — ReportGen New Requirements
# Phase-wise, Step-by-Step Implementation Guide

> Last updated: April 2026
> Based on: Current codebase (Flask + custom SQLite ORM) + Client requirement document
> Rule: Each phase is independently deployable. Complete and test one phase before starting the next.

---

## OVERVIEW — All 6 Phases at a Glance

| Phase | Name | Features | Effort |
|-------|------|----------|--------|
| 1 | Foundation Upgrades | Profile fields, Industry approval, Project title bank | 1–2 weeks |
| 2 | Admin Operations Dashboard | Student grid, impersonation, bulk actions | 1–2 weeks |
| 3 | Bulk Import + Master Data | CSV/Excel import, University/College/Industry master UI | 1 week |
| 4 | Payments + Exports + Audit | Export reports, payment data, audit trail, video upload | 1 week |
| 5 | Resume Builder | Full separate resume module with PDF | 2–3 weeks |
| 6 | SEO Pages + Pricing Panel | CMS pages, super admin pricing UI | 1 week |

---

---

# PHASE 1 — Foundation Upgrades
## "Fix the base before building floors"
**Estimated time: 1–2 weeks**

These are changes to existing models/routes. Must be done first because Phase 2+ depends on them.

---

### STEP 1.1 — Expand User Model

**File to change:** `models/user.py`

Add these new fields to the `User` class:

```python
# New fields to ADD inside User(Document):

gender = StringField(choices=('male', 'female', 'transgender', 'other'), default='')
semester = StringField(default='')          # "1" through "12"
department = StringField(default='')        # e.g. "Department of Chemistry"

# Already exists but confirm these are present:
# enrollmentNumber, rollNumber, whatsapp, phone
```

**Why:** Client wants gender, semester, and department in student profile.
**Risk:** Zero. Adding fields to the SQLite JSON blob is safe — old records just won't have them.

---

### STEP 1.2 — Expand Industry Model (Approval Flow + Classification)

**File to change:** `models/industry.py`

```python
# New fields to ADD inside Industry(Document):

gstNumber = StringField(default='')
industryDetails = StringField(default='')       # Brief profile/description
industryType = StringField(default='')          # Manufacturing / Services / Automobile / etc.
industrySubType = StringField(default='')       # e.g. "Development of Software"
keyActivities = ListField(StringField(), default=list)  # bullet list of activities

approvalStatus = StringField(
    choices=('approved', 'pending', 'rejected'),
    default='approved'                          # existing data stays approved
)
rejectionReason = StringField(default='')

# Already exists: createdBy, isVerified, isActive
```

**Why:** Client wants industry type/subtype, GST, pending review workflow for student-added industries.
**Important note:** Default `approvalStatus='approved'` so ALL existing data keeps working.

---

### STEP 1.3 — Add Project Title Bank Model

**New file to create:** `models/project_title.py`

```python
from mongoengine import Document, StringField, BooleanField, DateTimeField, ReferenceField
import datetime

class ProjectTitle(Document):
    meta = {'collection': 'project_titles', 'strict': False}

    title = StringField(required=True)
    major = ReferenceField('Major', required=True)
    degree = ReferenceField('Degree')           # denormalized for easy filtering
    isActive = BooleanField(default=True)
    createdBy = ReferenceField('User')
    createdAt = DateTimeField(default=datetime.datetime.utcnow)
    updatedAt = DateTimeField(default=datetime.datetime.utcnow)
```

**Why:** Client wants admin to pre-load project titles per major. Student picks from dropdown or adds new one.
**Register in:** `models/__init__.py`

---

### STEP 1.4 — Update Student Profile Routes

**File to change:** `routes/student.py`

**Change 1 — `update_personal_profile`:**
Add new allowed fields: `gender`, `semester`, `department`

```python
# Change this list:
allowed_fields = ['name', 'villageCityName', 'tehsil', 'district', 'state',
                  'phone', 'whatsapp', 'gender', 'semester', 'department']
```

**Change 2 — `_serialize_profile`:**
Add new fields to the returned dict:
```python
'gender': user.gender,
'semester': user.semester,
'department': user.department,
```

**Change 3 — Industry creation by student:**
Change `create_industry` so new student-created industries get `approvalStatus='pending'` instead of `'approved'`.

```python
# In create_industry route, change:
industry = Industry(
    name=name,
    createdBy=current_user.id,
    approvalStatus='pending',    # ← ADD THIS
    isActive=True,
    ...
)
```

**Change 4 — Add project title routes:**
```python
# New endpoint: GET /api/student/project-titles?major=<major_id>
@student_bp.route('/project-titles', methods=['GET'])
@token_required
def get_project_titles(current_user):
    major_id = request.args.get('major', '')
    titles = ProjectTitle.objects(major=major_id, isActive=True).order_by('title')
    return jsonify([{'_id': str(t.id), 'title': t.title} for t in titles])
```

---

### STEP 1.5 — Update Admin Routes for New Fields

**File to change:** `routes/admin.py`

**Change 1 — Industry serializer:** Add new fields (gstNumber, industryType, industrySubType, approvalStatus, etc.)

**Change 2 — Industry approve/reject endpoint (NEW):**
```
PUT /api/admin/industries/<id>/approve   → set approvalStatus='approved', isVerified=True
PUT /api/admin/industries/<id>/reject    → set approvalStatus='rejected', rejectionReason=...
GET /api/admin/industries?status=pending → filter by approvalStatus
```

**Change 3 — Project title CRUD endpoints (NEW):**
```
GET    /api/admin/project-titles?major=<id>   → list
POST   /api/admin/project-titles              → create
PUT    /api/admin/project-titles/<id>         → update
DELETE /api/admin/project-titles/<id>         → delete
```

**Change 4 — User serializer:** Add gender, semester, department to `_serialize_user`.

---

### STEP 1.6 — Update Frontend Templates

**Files to change:**

1. `templates/student/profile.html`
   - Add gender dropdown field
   - Add semester dropdown (1–12)
   - Add department text field with autocomplete suggestions
   - Show pending/approved status badge for industry

2. `templates/student/create_report.html`
   - Replace free-text project title input with searchable dropdown
   - Load titles from `/api/student/project-titles?major=<id>`
   - Add "Not found? Add your own" fallback text input that appears if nothing matches

3. `templates/admin/manage_industries.html`
   - Add "Pending Review" filter tab
   - Add Approve / Reject buttons per row
   - Show approvalStatus badge (color-coded)
   - Add industryType / subType fields in edit modal

4. `templates/admin/manage_majors.html` (or new page)
   - Add "Project Titles" section per major
   - List + add/remove project titles

---

### STEP 1.7 — Test Phase 1

Checklist before moving to Phase 2:
- [ ] Student can set gender, semester, department in profile
- [ ] Student creating new industry → it shows as "Pending" in admin
- [ ] Admin can approve/reject pending industry
- [ ] When industry is pending, student's report still generates with their entered data
- [ ] Admin can add project titles per major
- [ ] Student sees project title dropdown on create report page
- [ ] Existing data completely unaffected

---

---

# PHASE 2 — Admin Operations Dashboard
## "Give admin full control"
**Estimated time: 1–2 weeks**

---

### STEP 2.1 — Redesign Admin Student Grid

**File to change:** `templates/admin/manage_users.html`

**Current:** Basic table with name, email, active toggle, delete.

**New requirements:**
- Columns: Student Name, Roll No, Degree, College, Report Status (last report's status), Registration Date
- Search: by name or email (already exists)
- Filter dropdowns: By University, By Degree, By Report Status (Pending/Generated/Error)
- Color-coded status badges:
  - 🟢 Generated (green)
  - 🟡 Pending/Generating (yellow)
  - 🔴 Failed/Error (red)
  - ⚪ No Report (gray)

**Backend change needed in `routes/admin.py`:**
```python
# Modify GET /api/admin/users to include:
# - last report status for each user
# - filter params: ?university=<id>&degree=<id>&report_status=generated

# Add to _serialize_user:
'lastReportStatus': last_report.status if last_report else 'none',
'lastReportId': str(last_report.id) if last_report else None,
```

Add filter logic:
```python
# New query params to support:
university_id = request.args.get('university', '')
degree_id = request.args.get('degree', '')
report_status = request.args.get('report_status', '')
```

---

### STEP 2.2 — Unified Action Menu Per Student

**In `manage_users.html`:**

Replace scattered buttons with a single "⋮ Actions" dropdown per row containing:
1. **View Profile** → opens student detail modal
2. **Login as Student** → impersonation (see Step 2.3)
3. **Generate Report** → admin triggers report generation for this student
4. **Email Report** → sends PDF to student's email
5. **Download Report** → downloads PDF directly
6. **WhatsApp Report** → opens WhatsApp share link
7. **Reset Password** → auto-generates + emails new password
8. **Update Email** → inline edit with confirmation popup

---

### STEP 2.3 — Admin Impersonation (Login as Student)

**This is a new feature. Here's exactly how to build it:**

**Concept:** Admin generates a short-lived one-time token for a student. Admin's browser loads the student dashboard with that token. No password sharing needed.

**Backend — new route in `routes/admin.py`:**
```python
# POST /api/admin/users/<user_id>/impersonate
# Returns a short-lived JWT (15 min) with the student's userId and role
# BUT also embeds a flag: impersonatedBy: admin_user_id

@admin_bp.route('/users/<user_id>/impersonate', methods=['POST'])
@admin_required
def impersonate_user(current_user, user_id):
    target = User.objects(id=user_id).first()
    if not target or target.role != 'student':
        return jsonify({'message': 'Not found or not a student'}), 404

    # Generate short-lived token (15 min only)
    payload = {
        'userId': str(target.id),
        'role': target.role,
        'impersonatedBy': str(current_user.id),  # audit flag
        'exp': datetime.datetime.utcnow() + datetime.timedelta(minutes=15),
        'iat': datetime.datetime.utcnow()
    }
    token = jwt.encode(payload, os.getenv('JWT_SECRET'), algorithm='HS256')

    # Log audit entry (Phase 4 adds proper audit trail, for now just print/log)
    print(f"[IMPERSONATE] Admin {current_user.email} impersonating student {target.email}")

    return jsonify({'token': token, 'studentName': target.name}), 200
```

**Frontend — in `manage_users.html`:**
```javascript
// When "Login as Student" is clicked:
async function impersonateStudent(userId) {
    const res = await fetch(`/api/admin/users/${userId}/impersonate`, {
        method: 'POST',
        headers: { 'Authorization': 'Bearer ' + adminToken }
    });
    const data = await res.json();
    // Open student dashboard in NEW TAB with the impersonation token
    const url = `/student/dashboard?impersonate=1&token=${data.token}`;
    window.open(url, '_blank');
}
```

**Student pages — show impersonation banner:**
In `templates/base.html` or student layout, add:
```html
<!-- Show when URL has ?impersonate=1 -->
<div id="impersonation-banner" style="display:none; background:#ff9800; color:white; padding:8px; text-align:center;">
    ⚠️ You are viewing this as an Admin. Changes will affect the real student account.
    <a href="/admin/dashboard" style="color:white; margin-left:20px;">← Back to Admin</a>
</div>
```

---

### STEP 2.4 — Admin Generate Report for Student

**New route in `routes/admin.py`:**
```python
# POST /api/admin/users/<user_id>/generate-report
# Admin fills in missing fields and triggers report generation on behalf of student

@admin_bp.route('/users/<user_id>/generate-report', methods=['POST'])
@admin_required
def admin_generate_report(current_user, user_id):
    target_user = User.objects(id=user_id).first()
    if not target_user:
        return jsonify({'message': 'User not found'}), 404
    # Internally call the same logic as POST /api/reports/
    # but uses target_user instead of current_user
    # ... (same payload building logic from routes/reports.py create_report)
    return jsonify({'message': 'Generating...', 'reportId': str(report.id)}), 201
```

---

### STEP 2.5 — Email Report to Student

**New route in `routes/admin.py`:**
```python
# POST /api/admin/reports/<report_id>/email
# Generates PDF and emails it to the student's registered email

@admin_bp.route('/reports/<report_id>/email', methods=['POST'])
@admin_required
def email_report(current_user, report_id):
    # 1. Fetch report
    # 2. Generate PDF bytes (reuse generate_pdf_from_html logic)
    # 3. Send via SMTP with PDF as attachment
    # 4. Return success/failure
```

**Requires:** SMTP config in `.env` (already exists).

---

### STEP 2.6 — WhatsApp Share

**This is a frontend-only feature (no backend needed for basic version):**

```javascript
function shareViaWhatsApp(studentPhone, reportDownloadUrl, studentName) {
    const message = encodeURIComponent(
        `Hi ${studentName}, your internship report is ready.\nDownload: ${reportDownloadUrl}`
    );
    const phone = studentPhone.replace(/\D/g, '');  // strip non-digits
    window.open(`https://wa.me/${phone}?text=${message}`, '_blank');
}
```

Note: For actual file sharing (not just a link), WhatsApp Business API is needed (paid). Basic version sends a download link via WhatsApp chat.

---

### STEP 2.7 — Admin Reset Password

**New route in `routes/admin.py`:**
```python
# POST /api/admin/users/<user_id>/reset-password
# Generates a secure random password, sets it, emails it to student

@admin_bp.route('/users/<user_id>/reset-password', methods=['POST'])
@admin_required
def admin_reset_password(current_user, user_id):
    target = User.objects(id=user_id).first()
    if not target:
        return jsonify({'message': 'Not found'}), 404
    new_password = secrets.token_urlsafe(10)  # e.g. "Kx8mP2nQwV"
    target.set_password(new_password)
    target.updatedAt = datetime.utcnow()
    target.save()
    # Send via email if SMTP configured
    # Return new_password in response if SMTP not configured (admin copies it)
    return jsonify({'message': 'Password reset', 'newPassword': new_password}), 200
```

---

### STEP 2.8 — Admin Update Student Email

**New route in `routes/admin.py`:**
```python
# PUT /api/admin/users/<user_id>/email
# Admin changes student email with confirmation

@admin_bp.route('/users/<user_id>/email', methods=['PUT'])
@admin_required
def update_user_email(current_user, user_id):
    target = User.objects(id=user_id).first()
    data = request.get_json() or {}
    new_email = str(data.get('email', '')).strip().lower()
    # Validate + check uniqueness + save
    target.email = new_email
    target.save()
    return jsonify({'message': 'Email updated'})
```

---

### STEP 2.9 — Test Phase 2

Checklist:
- [ ] Student grid shows roll no, degree, college, last report status
- [ ] Filter by university / degree / report status works
- [ ] Impersonation opens student dashboard in new tab with 15-min token
- [ ] Impersonation banner visible in student view
- [ ] Admin can trigger report generation for a student
- [ ] Email report works (PDF attached)
- [ ] WhatsApp link opens correctly with student phone
- [ ] Reset password generates + emails new password
- [ ] Admin can update student email with uniqueness check

---

---

# PHASE 3 — Bulk Import + Master Data UI
## "Make data entry fast"
**Estimated time: 1 week**

---

### STEP 3.1 — Add Bulk Import Endpoint (Backend)

**New file:** `routes/bulk_import.py`

Install dependency: `pip install openpyxl`

```python
# POST /api/admin/bulk-import/universities   → Excel/CSV file upload
# POST /api/admin/bulk-import/colleges       → requires university mapping
# POST /api/admin/bulk-import/industries     → name, city, state, gst, website
# POST /api/admin/bulk-import/project-titles → title, major_name, degree_name

# Each endpoint:
# 1. Reads uploaded file (xlsx or csv)
# 2. Maps columns to model fields
# 3. Skips duplicates (checks by name)
# 4. Returns: { imported: N, skipped: N, errors: [...] }
```

**Blueprint registration in `app.py`:**
```python
from routes.bulk_import import bulk_import_bp
app.register_blueprint(bulk_import_bp, url_prefix='/api/admin/bulk-import')
```

---

### STEP 3.2 — Downloadable Import Templates

**New route in `routes/bulk_import.py`:**
```python
# GET /api/admin/bulk-import/template/<entity>
# Returns an Excel file with correct column headers for that entity
# Entities: universities, colleges, industries, project-titles

# Example template for colleges:
# Columns: College Name | University Name | City | District | State | Website
```

---

### STEP 3.3 — Double-Pane University + College UI

**File to change:** `templates/admin/manage_universities.html` and `manage_colleges.html`

**Option A (Simpler):** Merge both into one page `manage_universities.html`:
- Left panel: searchable university list with "Add University" button
- Right panel: clicks on a university → shows its colleges below
- Both panels have: Add, Edit, Delete, Logo upload buttons

**Backend change:** Add endpoint:
```python
# GET /api/admin/universities/<id>/colleges
# Returns all colleges belonging to this university
```

---

### STEP 3.4 — Logo Drag-and-Drop Upload (UI Improvement)

**Files to change:** `manage_universities.html`, `manage_colleges.html`, `manage_industries.html`

Replace the current logo text-input with a drag-and-drop zone:
```html
<div class="logo-upload-zone" ondrop="handleDrop(event)" ondragover="event.preventDefault()">
    <img id="logo-preview" src="" style="display:none; max-height:80px;">
    <p>Drag & drop logo here, or <label>click to browse<input type="file" accept="image/*" hidden></label></p>
</div>
```
Reuses existing `/api/upload/logo/<type>` endpoint — no backend change needed.

---

### STEP 3.5 — Pending Approval UI for Universities/Colleges

**In admin pages:**
Add a "Pending" tab that shows student-submitted universities/colleges/industries that need review. These are records where `isVerified=False` and `createdBy` is a student.

**Backend — add filter:**
```python
# GET /api/admin/universities?pending=true
# Returns University.objects(isVerified=False).filter(createdBy exists)
```

Add Approve/Reject/Edit buttons in the pending tab.

---

### STEP 3.6 — Test Phase 3

Checklist:
- [ ] Admin can upload Excel for universities → records created, duplicates skipped
- [ ] Admin can upload Excel for colleges → linked to universities correctly
- [ ] Admin can download template Excel for each entity
- [ ] Double-pane view: click university → see its colleges on right
- [ ] Drag-and-drop logo works for university, college, industry
- [ ] Pending approval tab shows student-submitted records
- [ ] Admin can approve/reject from pending tab

---

---

# PHASE 4 — Payments + Exports + Audit Trail + Video Upload
## "Accountability and reporting"
**Estimated time: 1 week**

---

### STEP 4.1 — Report Download Export (Payment Data)

**New route in `routes/admin.py`:**
```python
# GET /api/admin/exports/reports?from=<date>&to=<date>
# Returns CSV download with:
# Date of Payment | Student Name | College Name | City | Mobile | Amount

@admin_bp.route('/exports/reports', methods=['GET'])
@admin_required
def export_reports(current_user):
    from_date = request.args.get('from', '')
    to_date = request.args.get('to', '')
    # Fetch payments in date range
    # Join with user + college data
    # Build CSV using Python csv module
    # Return as downloadable file
    import csv, io
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Payment Date', 'Student Name', 'College', 'City', 'Mobile', 'Amount'])
    # ... write rows ...
    return Response(output.getvalue(), mimetype='text/csv',
        headers={"Content-Disposition": "attachment; filename=reports_export.csv"})
```

**Also add:** Student registration export:
```python
# GET /api/admin/exports/students?from=<date>&to=<date>
# Columns: Registration Date | Name | Email | College | Degree | City | Mobile
```

---

### STEP 4.2 — Audit Trail Model

**New file:** `models/audit_log.py`

```python
from mongoengine import Document, StringField, DateTimeField, DictField, ReferenceField
import datetime

class AuditLog(Document):
    meta = {'collection': 'audit_logs', 'strict': False}

    adminUser = ReferenceField('User', required=True)   # who did it
    action = StringField(required=True)                  # e.g. "impersonate_student"
    targetType = StringField(default='')                 # "user", "report", "industry"
    targetId = StringField(default='')                   # the affected record's ID
    details = DictField(default=dict)                    # extra context
    ipAddress = StringField(default='')
    createdAt = DateTimeField(default=datetime.datetime.utcnow)
```

**Action types to log:**
- `impersonate_student`
- `admin_generate_report`
- `email_report`
- `reset_password`
- `update_email`
- `approve_industry`
- `reject_industry`
- `bulk_import`
- `delete_user`
- `delete_report`

**Helper function** (add to `routes/admin.py`):
```python
def _log_audit(admin_user, action, target_type='', target_id='', details=None):
    try:
        AuditLog(
            adminUser=admin_user.id,
            action=action,
            targetType=target_type,
            targetId=str(target_id),
            details=details or {},
            ipAddress=request.remote_addr,
        ).save()
    except Exception:
        pass  # Never let audit logging crash the main operation
```

**Add this call inside every admin action** from Phase 2 (impersonate, reset password, etc.).

---

### STEP 4.3 — Audit Log Admin UI

**New template:** `templates/admin/audit_log.html`

Table showing:
- Timestamp | Admin Name | Action | Target | Details
- Filter by: date range, action type, admin user
- Paginated (show 50 per page)

**New route in `routes/pages.py`:**
```python
@pages_bp.route('/admin/audit-log')
def admin_audit_log():
    return render_template('admin/audit_log.html', **get_sidebar_counts())
```

**New API route in `routes/admin.py`:**
```python
# GET /api/admin/audit-logs?from=&to=&action=&limit=50&offset=0
```

---

### STEP 4.4 — How-To Video Upload (Super Admin)

**New model field in `models/user.py`** — No, don't tie videos to users.

**New model:** `models/video_guide.py`

```python
from mongoengine import Document, StringField, BooleanField, DateTimeField, IntField
import datetime

class VideoGuide(Document):
    meta = {'collection': 'video_guides', 'strict': False}

    title = StringField(required=True)
    description = StringField(default='')
    videoUrl = StringField(required=True)     # YouTube embed URL or uploaded file path
    videoType = StringField(choices=('youtube', 'upload'), default='youtube')
    sortOrder = IntField(default=0)
    isActive = BooleanField(default=True)
    createdAt = DateTimeField(default=datetime.datetime.utcnow)
```

**Admin routes (in `routes/admin.py`):**
```python
# GET    /api/admin/video-guides       → list
# POST   /api/admin/video-guides       → create (YouTube URL or upload)
# PUT    /api/admin/video-guides/<id>  → update
# DELETE /api/admin/video-guides/<id>  → delete
```

**Student route (new in `routes/student.py`):**
```python
# GET /api/student/video-guides
# Returns active video guides for student profile/dashboard page
```

**Student UI:** Add a "How-To Videos" section in `templates/student/profile.html` or `dashboard.html` showing embedded YouTube videos or video player.

---

### STEP 4.5 — Test Phase 4

Checklist:
- [ ] Export CSV: payments with date filter → correct columns
- [ ] Export CSV: student registrations with date filter
- [ ] Audit log records impersonation, email send, password reset, approve/reject actions
- [ ] Admin can view audit log with date/action filter
- [ ] Admin can add YouTube video guide with title + description
- [ ] Student sees video guides on their dashboard/profile
- [ ] Admin can reorder, deactivate video guides

---

---

# PHASE 5 — Resume Builder
## "A complete separate module"
**Estimated time: 2–3 weeks**

This is the most complex phase. Treat it as a mini-app inside the existing app.

---

### STEP 5.1 — Resume Data Model

**New file:** `models/resume.py`

```python
from mongoengine import (Document, StringField, BooleanField, DateTimeField,
                          ReferenceField, EmbeddedDocument, EmbeddedDocumentListField,
                          ListField, IntField)
import datetime

class EducationEntry(EmbeddedDocument):
    degreeName = StringField(default='')
    collegeName = StringField(default='')
    passingYear = StringField(default='')
    percentageCgpa = StringField(default='')

class ExperienceEntry(EmbeddedDocument):
    companyName = StringField(default='')
    position = StringField(default='')
    duties = ListField(StringField(), default=list)   # bullet points

class ProjectEntry(EmbeddedDocument):
    projectTitle = StringField(default='')
    bullets = ListField(StringField(), default=list)

class VolunteeringEntry(EmbeddedDocument):
    organizationName = StringField(default='')
    role = StringField(default='')
    duration = StringField(default='')
    contributions = ListField(StringField(), default=list)

class CertificationEntry(EmbeddedDocument):
    certName = StringField(default='')
    issuingAuthority = StringField(default='')
    year = StringField(default='')

class LanguageEntry(EmbeddedDocument):
    languageName = StringField(default='')
    proficiency = StringField(
        choices=('basic', 'intermediate', 'advanced', 'fluent'),
        default='basic'
    )

class Resume(Document):
    meta = {'collection': 'resumes', 'strict': False}

    user = ReferenceField('User', required=True)

    # Personal
    name = StringField(default='')
    address = StringField(default='')
    phone = StringField(default='')
    email = StringField(default='')
    photoUrl = StringField(default='')          # uploaded profile photo path

    # Career Objective
    careerObjective = StringField(default='')   # free text, 100 words max
    careerObjectiveId = StringField(default='') # if picked from admin list

    # Dynamic sections
    education = EmbeddedDocumentListField(EducationEntry, default=list)
    experience = EmbeddedDocumentListField(ExperienceEntry, default=list)
    skills = ListField(StringField(), default=list)
    projects = EmbeddedDocumentListField(ProjectEntry, default=list)
    volunteering = EmbeddedDocumentListField(VolunteeringEntry, default=list)
    certifications = EmbeddedDocumentListField(CertificationEntry, default=list)
    technicalSkills = ListField(StringField(), default=list)
    languages = EmbeddedDocumentListField(LanguageEntry, default=list)

    status = StringField(choices=('draft', 'final'), default='draft')
    downloadCount = IntField(default=0)
    createdAt = DateTimeField(default=datetime.datetime.utcnow)
    updatedAt = DateTimeField(default=datetime.datetime.utcnow)
```

---

### STEP 5.2 — Career Objective Bank Model

**New file:** `models/career_objective.py`

```python
class CareerObjective(Document):
    meta = {'collection': 'career_objectives', 'strict': False}
    text = StringField(required=True)
    category = StringField(default='')       # Engineering, Commerce, Arts, etc.
    isActive = BooleanField(default=True)
    createdAt = DateTimeField(default=datetime.datetime.utcnow)
```

Admin manages these. Student picks one or writes their own (custom goes to admin approval).

---

### STEP 5.3 — Resume API Routes

**New file:** `routes/resume.py`

```python
resume_bp = Blueprint('resume', __name__)

# GET    /api/resume/my              → get student's resume (or empty template)
# POST   /api/resume/                → create resume
# PUT    /api/resume/<id>            → update resume
# GET    /api/resume/<id>/pdf        → generate + download resume PDF
# GET    /api/resume/career-objectives?category= → list admin-approved objectives
```

**Register in `app.py`:**
```python
from routes.resume import resume_bp
app.register_blueprint(resume_bp, url_prefix='/api/resume')
```

---

### STEP 5.4 — Resume PDF Template

**New file:** `templates/resume_template.html`

Layout:
- Header: Name (large) | Contact info on left | Photo on right
- Career Objective (if filled)
- Education (table: degree | college | year | %)
- Experience (company name bold, position, bullet duties)
- Skills (comma-separated or pill tags)
- Projects (title bold, bullet points)
- Volunteering (org, role, duration, contributions)
- Certifications (table)
- Technical Skills
- Languages Known (table: language | proficiency)

**Rule:** If a section has no data → the entire section title is hidden.

PDF generation uses the same `generate_pdf_from_html` from `utils/pdf.py`.

---

### STEP 5.5 — Resume Builder Frontend Pages

**New template:** `templates/student/resume_builder.html`

Step-by-step form with sections that expand/collapse:
1. Personal Information (auto-filled from profile)
2. Career Objective (dropdown from bank + free text option)
3. Education (+ Add button → repeating entry form)
4. Experience (+ Add button)
5. Skills (multi-select/tag input)
6. Projects (+ Add button)
7. Volunteering (+ Add button)
8. Certifications (+ Add button)
9. Technical Skills
10. Languages Known

Bottom: **"Preview Resume"** button (opens PDF in new tab) + **"Download PDF"** button

**New page route in `routes/pages.py`:**
```python
@pages_bp.route('/student/resume')
def student_resume():
    return render_template('student/resume_builder.html')
```

Add resume link in student dashboard/navigation.

---

### STEP 5.6 — Admin Career Objective Management

**In `routes/admin.py`:** Add CRUD for `CareerObjective` model.
**In `templates/admin/`:** New page or section `manage_career_objectives.html`.

---

### STEP 5.7 — Test Phase 5

Checklist:
- [ ] Student can fill all resume sections
- [ ] Sections auto-populate from existing profile (name, email, phone)
- [ ] "+ Add" buttons work for education, experience, projects, etc.
- [ ] Career objective dropdown loads admin bank
- [ ] Free-text objective is saveable
- [ ] Preview generates correct PDF
- [ ] PDF hides sections with no data
- [ ] PDF layout: personal info left, photo right in header
- [ ] Admin can manage career objective bank

---

---

# PHASE 6 — SEO Pages + Pricing Panel
## "Super admin tools"
**Estimated time: 1 week**

---

### STEP 6.1 — SEO / CMS Pages Model

**New file:** `models/seo_page.py`

```python
class SeoPage(Document):
    meta = {'collection': 'seo_pages', 'strict': False}

    slug = StringField(required=True, unique=True)
        # e.g. "how-to-create-project", "best-project-for-engineering"
    title = StringField(required=True)          # page <title> tag
    metaDescription = StringField(default='')   # <meta name="description">
    metaKeywords = StringField(default='')      # <meta name="keywords">
    content = StringField(default='')           # HTML or Markdown body content
    isPublished = BooleanField(default=False)
    createdAt = DateTimeField(default=datetime.datetime.utcnow)
    updatedAt = DateTimeField(default=datetime.datetime.utcnow)
```

---

### STEP 6.2 — SEO Page Routes

**In `routes/admin.py`:**
```python
# GET    /api/admin/seo-pages           → list all pages
# POST   /api/admin/seo-pages           → create page (set slug, title, content)
# PUT    /api/admin/seo-pages/<id>      → edit
# DELETE /api/admin/seo-pages/<id>      → delete
```

**Dynamic public route in `routes/pages.py`:**
```python
# This catches any /slug URL and checks if it's an SEO page
@pages_bp.route('/<slug>')
def seo_page(slug):
    # Skip reserved slugs
    reserved = ['login', 'register', 'logout', 'student', 'admin', 'forgot-password']
    if slug in reserved:
        return "Not found", 404
    from models.seo_page import SeoPage
    page = SeoPage.objects(slug=slug, isPublished=True).first()
    if not page:
        return render_template('404.html'), 404
    return render_template('seo_page.html', page=page)
```

**New template:** `templates/seo_page.html`
- Has proper `<title>`, `<meta description>`, `<meta keywords>` tags
- Renders page content (Markdown → HTML)
- Uses same navbar/footer as landing page

---

### STEP 6.3 — Admin SEO Page Editor

**New template:** `templates/admin/manage_seo_pages.html`
- List of pages with slug, title, published status
- Edit modal with: Slug, Title, Meta Description, Meta Keywords, Content (textarea or rich text)
- Published toggle

---

### STEP 6.4 — Pricing Super Admin Panel (Improvements)

**Current state:** Service model already exists with `price`, `gstPercent`, `freeLimit`, `degreePricing`.

**What needs to change:**

The `freeLimit` field on `Service` already stores free task count. Just make the UI clearer.

**UI improvements in `templates/admin/manage_services.html`:**
- Display each service in a dedicated card (not just a table row)
- Free Report Limit field: "Allow up to N free reports per student" (maps to `freeLimit`)
- GST toggle with live price preview showing base + GST total
- Degree-wise pricing table (already in model as `degreePricing`)
- Clear labels: "Base Price (₹)", "GST %", "GST Included in price / Add on top"

**No backend model changes needed** — Service model already has all required fields.

---

### STEP 6.5 — Test Phase 6

Checklist:
- [ ] Admin creates SEO page with slug `/how-to-create-project`
- [ ] Visiting `domain.com/how-to-create-project` shows the page with correct meta tags
- [ ] Unpublished pages return 404
- [ ] Reserved paths (login, admin, student) are not overridden by SEO pages
- [ ] Pricing panel shows free limit, GST toggle, degree-wise pricing clearly
- [ ] Saving pricing changes reflects in Service model correctly

---

---

# DEPENDENCY MAP — What Depends on What

```
Phase 1 (Foundation)
    ↓ required by
Phase 2 (Admin Dashboard)   ← needs new User fields, Industry approval, Project titles
    ↓ required by
Phase 3 (Bulk Import)       ← needs updated models + admin structure
    ↓
Phase 4 (Exports + Audit)   ← needs admin actions from Phase 2 to exist for logging
    ↓
Phase 5 (Resume)            ← independent, can start after Phase 1
Phase 6 (SEO + Pricing)     ← fully independent, can be done anytime after Phase 1
```

Phases 5 and 6 can be worked on in parallel with Phases 3 and 4.

---

---

# COMPLETE FILE CHANGE SUMMARY

## New Files to Create

| File | Phase |
|------|-------|
| `models/project_title.py` | 1 |
| `models/audit_log.py` | 4 |
| `models/video_guide.py` | 4 |
| `models/resume.py` | 5 |
| `models/career_objective.py` | 5 |
| `models/seo_page.py` | 6 |
| `routes/bulk_import.py` | 3 |
| `routes/resume.py` | 5 |
| `templates/admin/audit_log.html` | 4 |
| `templates/admin/manage_seo_pages.html` | 6 |
| `templates/student/resume_builder.html` | 5 |
| `templates/resume_template.html` | 5 |
| `templates/seo_page.html` | 6 |
| `templates/404.html` | 6 |

## Existing Files to Modify

| File | Phase | What Changes |
|------|-------|-------------|
| `models/user.py` | 1 | Add gender, semester, department |
| `models/industry.py` | 1 | Add gstNumber, industryType, subType, approvalStatus |
| `routes/student.py` | 1 | New profile fields, industry pending flow, project title endpoint |
| `routes/admin.py` | 1,2,3,4 | Many new endpoints (impersonate, approve industry, reset password, etc.) |
| `routes/pages.py` | 2,5,6 | New page routes (resume, audit log, seo page catcher) |
| `app.py` | 3,5 | Register new blueprints |
| `templates/student/profile.html` | 1 | New fields: gender, semester, department |
| `templates/student/create_report.html` | 1 | Project title dropdown |
| `templates/student/dashboard.html` | 4 | Video guides section |
| `templates/admin/manage_users.html` | 2 | Full redesign with grid + action menu |
| `templates/admin/manage_industries.html` | 1 | Pending tab, approve/reject |
| `templates/admin/manage_universities.html` | 3 | Double-pane + bulk upload |
| `templates/admin/manage_services.html` | 6 | Cleaner pricing UI |
| `templates/base.html` | 2 | Impersonation banner |

---

---

# QUICK REFERENCE — New API Endpoints by Phase

## Phase 1
- `GET /api/student/project-titles?major=<id>`
- `GET /api/admin/project-titles?major=<id>`
- `POST /api/admin/project-titles`
- `PUT /api/admin/project-titles/<id>`
- `DELETE /api/admin/project-titles/<id>`
- `PUT /api/admin/industries/<id>/approve`
- `PUT /api/admin/industries/<id>/reject`

## Phase 2
- `POST /api/admin/users/<id>/impersonate`
- `POST /api/admin/users/<id>/generate-report`
- `POST /api/admin/reports/<id>/email`
- `POST /api/admin/users/<id>/reset-password`
- `PUT /api/admin/users/<id>/email`

## Phase 3
- `POST /api/admin/bulk-import/universities`
- `POST /api/admin/bulk-import/colleges`
- `POST /api/admin/bulk-import/industries`
- `POST /api/admin/bulk-import/project-titles`
- `GET /api/admin/bulk-import/template/<entity>`
- `GET /api/admin/universities/<id>/colleges`

## Phase 4
- `GET /api/admin/exports/reports`
- `GET /api/admin/exports/students`
- `GET /api/admin/audit-logs`
- `GET /api/admin/video-guides`
- `POST /api/admin/video-guides`
- `PUT /api/admin/video-guides/<id>`
- `DELETE /api/admin/video-guides/<id>`
- `GET /api/student/video-guides`

## Phase 5
- `GET /api/resume/my`
- `POST /api/resume/`
- `PUT /api/resume/<id>`
- `GET /api/resume/<id>/pdf`
- `GET /api/resume/career-objectives`
- `GET/POST/PUT/DELETE /api/admin/career-objectives`

## Phase 6
- `GET/POST/PUT/DELETE /api/admin/seo-pages`
- `GET /<slug>` (dynamic public page)