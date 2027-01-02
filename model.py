from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from enum import Enum
from datetime import datetime
from decimal import Decimal
from sqlalchemy import event, ForeignKeyConstraint, UniqueConstraint, Index
from sqlalchemy.orm import validates

db = SQLAlchemy()

# --- ENUM DEFINITIONS ---


class UserRole(Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    EMPLOYEE = "employee"



class ContactStatus(Enum):
    CONTACT = "Contact"
    FOLLOW_UP = "Follow Up"
    NOT_INTERESTED = "Not Interested"
    DO_NOT_CALL = "Do Not Call"
    LEAD = "Lead"
    CUSTOMER = "Customer"

class LeadStatus(Enum):
    NEW = "New"
    ACTIVE = "Active"
    INACTIVE = "Inactive"
    PROSPECT = "Prospect"
    CLOSED = "Closed"
    CONVERTED_TO_CUSTOMER = "Converted to Customer"


class CustomerStatus(Enum):
    NEW = "New"
    REQUIREMENT_UNDERSTOOD = "Requirement Understood"
    MEASUREMENT_SCHEDULED = "Measurement Scheduled"
    QUOTATION_SENT = "Quotation Sent"
    FOLLOW_UP = "Follow Up"
    ORDER_CONFIRMED = "Order Confirmed"
    IN_PRODUCTION = "In Production"
    READY_FOR_DISPATCH = "Ready for Dispatch"
    INSTALLATION_SCHEDULED = "Installation Scheduled"
    INSTALLATION_DONE = "Installation Done"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class ProjectStatus(Enum):
    PLANNING = "Planning"
    IN_PROGRESS = "In Progress"
    ON_HOLD = "On Hold"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class QuotationStatus(Enum):
    DRAFT = "Draft"
    SENT = "Sent"
    ACCEPTED = "Accepted"
    REJECTED = "Rejected"


class ProjectWorkType(Enum):
    GLASS = "Glass"
    HARDWARE = "Hardware"
    MIRROR = "Mirror"


class ProjectCategory(Enum):
    COMMERCIAL = "Commercial"
    RESIDENTIAL = "Residential"


class LeadSource(Enum):
    WEBSITE = "Website"
    GOOGLE = "Google"
    SOCIAL_MEDIA = "Social Media"
    REFERRAL = "Referral"
    WALK_IN = "Walk-in"
    OTHER = "Other"


class ActivityType(Enum):
    CALL = "Call"
    MEETING = "Meeting"
    EMAIL = "Email"
    NOTE = "Note"
    TASK = "Task"


class FollowUpMethod(Enum):
    CALL = "Call"
    EMAIL = "Email"
    WHATSAPP = "WhatsApp"
    MEETING = "Meeting"
    SITE_VISIT = "Site Visit"
    SMS = "SMS"
    OTHER = "Other"


class FollowUpOutcome(Enum):
    INTERESTED = "Interested"
    NOT_INTERESTED = "Not Interested"
    CALLBACK = "Callback Requested"
    NO_RESPONSE = "No Response"
    MEETING_SCHEDULED = "Meeting Scheduled"
    CONVERTED = "Converted"
    OTHER = "Other"


class TaskStatus(Enum):
    PENDING = "Pending"
    IN_PROGRESS = "In Progress"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class TaskFollowupPriority(Enum):
    NORMAL = "Normal"
    URGENT = "Urgent"


class TaskFollowupStatus(Enum):
    PENDING = "Pending"
    RESPONDED = "Responded"


class TaskActivityType(Enum):
    CALL = "Call"
    WHATSAPP = "WhatsApp"
    EMAIL = "Email"
    MEETING = "Meeting"
    COMMENT = "Comment"
    FOLLOW_UP = "Follow Up"
    PAYMENT = "Payment"
    UPDATE = "Update"


class CallResult(Enum):
    CONNECTED = "Connected"
    NO_ANSWER = "No Answer"
    BUSY = "Busy"
    SWITCHED_OFF = "Switched Off"
    WRONG_NUMBER = "Wrong Number"
    CALL_BACK_LATER = "Call Back Later"
    REJECTED = "Rejected"
    INTERESTED = "Interested"
    NOT_INTERESTED = "Not Interested"


class InvoiceStatus(Enum):
    UNPAID = "Unpaid"
    PAID = "Paid"
    PARTIALLY_PAID = "Partially Paid"
    CANCELLED = "Cancelled"
    OVERDUE = "Overdue"


class ExpenseCategory(Enum):
    TRAVEL = "Travel"
    MATERIALS = "Materials"
    HARDWARE = "Hardware"
    SALARY = "Salary"
    SITE_EXPENSE = "Site Expense"
    OFFICE_SUPPLIES = "Office Supplies"
    OTHER = "Other"


class ExpenseStatus(Enum):
    PENDING = "Pending"
    APPROVED = "Approved"
    REJECTED = "Rejected"
    PAID = "Paid"


# ---------------------------------------------------------------------------
# Payment Module Enums
# ---------------------------------------------------------------------------

class PaymentStatus(Enum):
    PENDING  = "Pending"
    RECEIVED = "Received"
    # Future: PARTIAL = "Partial" | OVERDUE = "Overdue" | CANCELLED = "Cancelled"


class PaymentPriority(Enum):
    LOW    = "Low"
    MEDIUM = "Medium"
    HIGH   = "High"


class PaymentMode(Enum):
    CASH         = "Cash"
    UPI          = "UPI"
    BANK_TRANSFER = "Bank Transfer"
    CHEQUE       = "Cheque"
    CARD         = "Card"


# ---------------------------------------------------------------------------
# Organisation Customer Module Enums  (CRM entity — NOT the SaaS tenant)
# ---------------------------------------------------------------------------

class OrgCustomerStatus(Enum):
    ACTIVE   = "Active"
    INACTIVE = "Inactive"


class OrgCustomerCoverageType(Enum):
    PAN_INDIA      = "Pan India"
    SELECTED_CITIES = "Selected Cities"


class OrgCustomerType(Enum):
    ARCHITECT_FIRM     = "Architect Firm"
    BUILDER_DEVELOPER  = "Builder / Developer"
    CONTRACTOR         = "Contractor"
    CORPORATE          = "Corporate"
    GOVERNMENT         = "Government"
    HOTEL_HOSPITALITY  = "Hotel / Hospitality"
    INTERIOR_DESIGNER  = "Interior Designer"
    MANUFACTURING      = "Manufacturing"
    RETAIL             = "Retail"
    OTHER              = "Other"


class OrgCustomerMemberRole(Enum):
    OWNER              = "Owner / Director"
    PURCHASE_MANAGER   = "Purchase Manager"
    ACCOUNTS_MANAGER   = "Accounts Manager"
    PROJECT_MANAGER    = "Project Manager"
    ARCHITECT_CONSULTANT = "Architect / Consultant"
    DECISION_MAKER     = "Decision Maker"
    OTHER              = "Other"


# ---------------------------------------------------------------------------
# Vendor Management Module Enums
# ---------------------------------------------------------------------------

class VendorStatus(Enum):
    ACTIVE   = "Active"
    INACTIVE = "Inactive"
    PENDING  = "Pending"


class VendorVerificationStatus(Enum):
    UNVERIFIED = "Unverified"
    PENDING    = "Pending"
    VERIFIED   = "Verified"


class VendorBusinessType(Enum):
    MANUFACTURER   = "Manufacturer"
    TRADER         = "Trader"
    SERVICE_PROVIDER = "Service Provider"
    DISTRIBUTOR    = "Distributor"
    WHOLESALER     = "Wholesaler"
    OTHER          = "Other"


class VendorPaymentTerms(Enum):
    IMMEDIATE    = "Immediate"
    NET_7        = "Net 7"
    NET_15       = "Net 15"
    NET_30       = "Net 30"
    NET_45       = "Net 45"
    NET_60       = "Net 60"
    ADVANCE      = "Advance"
    COD          = "Cash on Delivery"
    CREDIT       = "Credit"


class OrganizationStatus(Enum):
    PENDING   = "pending"     # Awaiting SaaS payment
    ACTIVE    = "active"
    GRACE     = "grace"       # Payment failed, in grace period
    SUSPENDED = "suspended"   # Billing suspended or manually suspended
    ARCHIVED  = "archived"
    CANCELLED = "cancelled"   # Subscription cancelled


class OrgMemberRole(Enum):
    OWNER  = "owner"
    ADMIN  = "admin"
    MEMBER = "member"


class SaaSSubscriptionStatus(Enum):
    PENDING   = "pending"
    ACTIVE    = "active"
    GRACE     = "grace"
    SUSPENDED = "suspended"
    CANCELLED = "cancelled"
    EXPIRED   = "expired"


class SaaSBillingCycle(Enum):
    MONTHLY = "monthly"
    YEARLY  = "yearly"


class SaaSTransactionStatus(Enum):
    SUCCESS = "success"
    FAILED  = "failed"
    PENDING = "pending"
    REFUNDED = "refunded"


class MandateStatus(Enum):
    INITIATED = "INITIATED"
    CREATED = "CREATED"
    ACTIVE = "ACTIVE"
    PAUSE_IN_PROGRESS = "PAUSE_IN_PROGRESS"
    PAUSED = "PAUSED"
    UNPAUSE_IN_PROGRESS = "UNPAUSE_IN_PROGRESS"
    REVOKE_IN_PROGRESS = "REVOKE_IN_PROGRESS"
    REVOKED = "REVOKED"
    CANCEL_IN_PROGRESS = "CANCEL_IN_PROGRESS"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"

    @classmethod
    def terminal_states(cls):
        """Set of terminal mandate states where the mandate cannot be further used."""
        return {cls.REVOKED, cls.CANCELLED, cls.COMPLETED, cls.EXPIRED, cls.FAILED}

    @property
    def is_terminal(self) -> bool:
        return self in self.terminal_states()


class PreDebitNotificationStatus(Enum):
    INITIATED = "INITIATED"
    NOTIFICATION_IN_PROGRESS = "NOTIFICATION_IN_PROGRESS"
    NOTIFIED = "NOTIFIED"
    FAILED = "FAILED"
    CONSUMED = "CONSUMED"
    EXPIRED = "EXPIRED"


class RedemptionAttemptStatus(Enum):
    INITIATED = "INITIATED"
    PENDING_RECONCILIATION = "PENDING_RECONCILIATION"
    AMBIGUOUS_NOT_FOUND = "AMBIGUOUS_NOT_FOUND"
    MANUAL_RECONCILIATION_REQUIRED = "MANUAL_RECONCILIATION_REQUIRED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class BillingPeriodReservationStatus(Enum):
    RESERVED = "RESERVED"
    COMPLETED = "COMPLETED"
    PENDING_RECONCILIATION = "PENDING_RECONCILIATION"
    FAILED = "FAILED"


class WebhookEventStatus(Enum):
    RECEIVED = "RECEIVED"
    PROCESSING = "PROCESSING"
    PROCESSED = "PROCESSED"
    UNRESOLVED = "UNRESOLVED"
    FAILED = "FAILED"


class Plan(db.Model):
    """SaaS Plan definition — defines default limits for organizations."""
    __tablename__ = "plan"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)  # e.g. 'Basic', 'Professional', 'Enterprise'
    display_name = db.Column(db.String(100), nullable=True)
    description = db.Column(db.Text, nullable=True)
    default_member_limit = db.Column(db.Integer, nullable=False, default=5)
    default_storage_limit_gb = db.Column(db.Float, nullable=False, default=10.0)

    # Pricing — stored in paise (INR smallest unit). 0 = free/trial.
    monthly_price_paise = db.Column(db.BigInteger, nullable=False, default=0)
    yearly_price_paise  = db.Column(db.BigInteger, nullable=False, default=0)

    # Razorpay plan IDs — set by Super Admin
    razorpay_monthly_plan_id = db.Column(db.String(100), nullable=True)
    razorpay_yearly_plan_id  = db.Column(db.String(100), nullable=True)

    # Display / feature config (JSON blob for flexibility)
    features_json = db.Column(db.Text, nullable=True)  # e.g. '["Unlimited Leads", "Email Support"]'

    sort_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    organizations = db.relationship("Organization", back_populates="plan")

    @property
    def monthly_price_inr(self):
        return round(self.monthly_price_paise / 100, 2)

    @property
    def yearly_price_inr(self):
        return round(self.yearly_price_paise / 100, 2)

    @property
    def features(self):
        import json
        if self.features_json:
            try:
                return json.loads(self.features_json)
            except Exception:
                return []
        return []

    def __repr__(self):
        return f"<Plan {self.name}>"



class Organization(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    slug = db.Column(db.String(120), unique=True, nullable=True, index=True)
    unique_code = db.Column(db.String(10), unique=True, nullable=False, index=True)
    status = db.Column(
        db.Enum(OrganizationStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=OrganizationStatus.ACTIVE,
        server_default=db.text("'active'"),
        index=True,
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    created_by = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=True
    )
    # Legacy field — kept for backwards compat; use status instead for suspend checks
    is_active = db.Column(db.Boolean, default=True)

    # Phase 2.5: Plan & Limits
    plan_id = db.Column(db.Integer, db.ForeignKey("plan.id"), nullable=True)
    member_limit_override = db.Column(db.Integer, nullable=True)      # overrides plan default
    storage_limit_override_gb = db.Column(db.Float, nullable=True)    # overrides plan default
    storage_used_bytes = db.Column(db.BigInteger, nullable=False, default=0)

    # Phase 2.5: Suspension metadata
    suspended_at = db.Column(db.DateTime, nullable=True)
    suspended_by = db.Column(db.String(100), nullable=True)           # Super Admin identifier
    suspension_reason = db.Column(db.String(100), nullable=True)
    suspension_note = db.Column(db.Text, nullable=True)

    # SaaS billing
    provider_customer_id = db.Column(db.String(100), nullable=True, index=True)
    razorpay_customer_id = db.Column(db.String(100), nullable=True, index=True)
    saas_mode = db.Column(db.Boolean, nullable=False, default=True)   # True = came via SaaS signup

    # Relationships
    plan = db.relationship("Plan", back_populates="organizations")
    users = db.relationship(
        "User", back_populates="organization", foreign_keys="User.organization_id"
    )
    members = db.relationship(
        "OrganizationMember", back_populates="organization", cascade="all, delete-orphan"
    )
    employees = db.relationship("Employee", back_populates="organization")
    leads = db.relationship("Lead", back_populates="organization")
    customers = db.relationship("Customer", back_populates="organization")
    activities = db.relationship("LeadActivity", back_populates="organization")
    expenses = db.relationship("Expense", back_populates="organization")

    @property
    def is_suspended(self):
        return self.status in (
            OrganizationStatus.SUSPENDED,
            OrganizationStatus.CANCELLED,
            OrganizationStatus.ARCHIVED,
        )

    @property
    def has_crm_access(self):
        """True if organization can access the CRM dashboard."""
        return self.status in (OrganizationStatus.ACTIVE, OrganizationStatus.GRACE)

    @property
    def member_count(self):
        return len([m for m in self.members if m.status == 'active'])

    @property
    def effective_member_limit(self):
        """Returns the applicable member limit: org override > plan default > system default."""
        if self.member_limit_override is not None:
            return self.member_limit_override
        if self.plan:
            return self.plan.default_member_limit
        return 5  # system fallback

    @property
    def effective_storage_limit_gb(self):
        """Returns the applicable storage limit in GB."""
        if self.storage_limit_override_gb is not None:
            return self.storage_limit_override_gb
        if self.plan:
            return self.plan.default_storage_limit_gb
        return 10.0  # system fallback

    @property
    def effective_storage_limit_bytes(self):
        return int(self.effective_storage_limit_gb * 1024 * 1024 * 1024)

    @property
    def storage_used_gb(self):
        return round((self.storage_used_bytes or 0) / (1024 ** 3), 3)

    @property
    def storage_usage_pct(self):
        limit = self.effective_storage_limit_bytes
        if not limit:
            return 0
        return min(100, round(((self.storage_used_bytes or 0) / limit) * 100, 1))

    @property
    def member_usage_pct(self):
        limit = self.effective_member_limit
        if not limit:
            return 0
        return min(100, round((self.member_count / limit) * 100, 1))

    @property
    def owner(self):
        """Return the first owner member's user."""
        for m in self.members:
            if m.role == OrgMemberRole.OWNER and m.status == 'active':
                return m.user
        return None

    def __repr__(self):
        return f"<Organization {self.name}>"


class OrganizationMember(db.Model):
    """Many-to-many membership: a user can belong to multiple organizations."""
    __tablename__ = "organization_member"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )
    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=False, index=True
    )
    role = db.Column(
        db.Enum(OrgMemberRole, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=OrgMemberRole.MEMBER,
    )
    status = db.Column(db.String(20), nullable=False, default="active")  # active | suspended | removed
    joined_at = db.Column(db.DateTime, default=datetime.utcnow)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationships
    organization = db.relationship("Organization", back_populates="members")
    user = db.relationship("User", backref=db.backref("org_memberships", lazy="dynamic"))

    __table_args__ = (
        db.UniqueConstraint("organization_id", "user_id", name="uq_org_member"),
        db.Index("ix_org_member_org_user", "organization_id", "user_id"),
    )

    def __repr__(self):
        return f"<OrganizationMember user={self.user_id} org={self.organization_id} role={self.role}>"


class OrgAuditLog(db.Model):
    """Audit log for all Super Admin actions on organizations."""
    __tablename__ = "org_audit_log"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True)
    action = db.Column(db.String(80), nullable=False)         # e.g. 'suspended', 'member_role_changed'
    performed_by = db.Column(db.String(100), nullable=False)  # 'Super Admin' or username
    details = db.Column(db.Text, nullable=True)               # Human-readable description
    meta = db.Column(db.JSON, nullable=True)                  # Structured data
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    organization = db.relationship("Organization", backref=db.backref("audit_logs", lazy="dynamic", order_by="OrgAuditLog.created_at.desc()"))

    def __repr__(self):
        return f"<OrgAuditLog {self.action} on org={self.organization_id}>"




# --- MODELS ---


class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    password = db.Column(
        db.String(255), nullable=False
    )  # Supports Argon2/BCrypt hashes
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    phone_number = db.Column(db.String(20), unique=True, nullable=True)
    role = db.Column(
        db.Enum(UserRole, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=UserRole.EMPLOYEE,
    )
    must_change_password = db.Column(db.Boolean, server_default=db.text("0"), default=False)
    is_active = db.Column(db.Boolean, server_default=db.text("1"), default=True)

    # OAuth SSO fields — supports Google, Microsoft, Facebook, etc.
    oauth_provider    = db.Column(db.String(32), nullable=True)   # e.g. 'google'
    oauth_provider_id = db.Column(db.String(256), nullable=True)  # provider's unique user ID

    # Two-Factor Authentication (email OTP)
    two_fa_enabled     = db.Column(db.Boolean, server_default=db.text("0"), default=False)
    two_fa_otp         = db.Column(db.String(6), nullable=True)
    two_fa_otp_expires = db.Column(db.DateTime, nullable=True)

    # Multi-tenant field
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )

    # 1-to-1 relationship with Employee profile
    employee = db.relationship(
        "Employee", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    organization = db.relationship(
        "Organization", back_populates="users", foreign_keys=[organization_id]
    )

    def __repr__(self):
        return f"<User {self.username}>"


class Employee(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id"), unique=True, nullable=False, index=True
    )
    name = db.Column(db.String(100), nullable=False)
    position = db.Column(db.String(50), nullable=True)

    # Multi-tenant field
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )

    email = db.Column(db.String(120), nullable=True)
    phone_number = db.Column(db.String(20), nullable=True)
    profile_pic = db.Column(
        db.String(255), nullable=True
    )  # Filename of profile picture
    temp_password = db.Column(db.String(100), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # Relationship to User
    user = db.relationship("User", back_populates="employee")
    organization = db.relationship("Organization", back_populates="employees")

    def __repr__(self):
        return f"<Employee {self.name}>"


class Lead(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), nullable=True, index=True)
    phone_number = db.Column(db.String(20), nullable=True)
    company = db.Column(db.String(100), nullable=True)
    source = db.Column(
        db.Enum(LeadSource, values_callable=lambda x: [e.value for e in x]),
        server_default=db.text("'Other'"),
        default=LeadSource.OTHER,
    )
    status = db.Column(
        db.Enum(LeadStatus, values_callable=lambda x: [e.value for e in x]),
        server_default=db.text("'New'"),
        default=LeadStatus.NEW,
        index=True,
    )
    priority = db.Column(db.String(20), nullable=True, index=True)
    notes = db.Column(db.Text, nullable=True)
    address = db.Column(db.String(255), nullable=True)
    city = db.Column(db.String(100), nullable=True)

    # GST Details
    gst_number = db.Column(db.String(15), nullable=True, index=True)
    trade_name = db.Column(db.String(200), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    pincode = db.Column(db.String(10), nullable=True)
    business_type = db.Column(db.String(100), nullable=True)
    gst_status = db.Column(db.String(50), nullable=True)

    # Multi-tenant field — NOT NULL: every lead must belong to an organization
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # Foreign Keys
    contact_id = db.Column(
        db.Integer, db.ForeignKey("contact.id"), nullable=True, index=True
    )
    assigned_to = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )
    created_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    updated_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )

    # Relationships
    contact = db.relationship("Contact", foreign_keys=[contact_id])
    assignee = db.relationship(
        "Employee", foreign_keys=[assigned_to], backref="assigned_leads"
    )
    creator = db.relationship(
        "Employee", foreign_keys=[created_by], backref="leads_created"
    )
    updater = db.relationship(
        "Employee", foreign_keys=[updated_by], backref="leads_updated"
    )
    documents = db.relationship(
        "CRMDocument", backref="lead", lazy="dynamic", cascade="all, delete-orphan"
    )
    organization = db.relationship("Organization", back_populates="leads")
    follow_ups = db.relationship(
        "LeadFollowUp", backref="lead", lazy="dynamic", cascade="all, delete-orphan"
    )
    workflow = db.relationship(
        "LeadWorkflow", back_populates="lead", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        db.UniqueConstraint("email", "organization_id", name="uq_lead_email_org"),
        db.UniqueConstraint("phone_number", "organization_id", name="uq_lead_phone_org"),
    )

    @property
    def status_display(self):
        return self.status.value if self.status else ""

    @property
    def next_follow_up(self):
        """Returns the next upcoming follow-up, if any."""
        from datetime import datetime

        return (
            LeadFollowUp.query.filter_by(lead_id=self.id, is_done=False)
            .filter(LeadFollowUp.follow_up_date >= datetime.utcnow())
            .order_by(LeadFollowUp.follow_up_date.asc())
            .first()
        )

    def __repr__(self):
        return f"<Lead {self.name}>"


class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(
        db.Integer, db.ForeignKey("lead.id"), unique=True, nullable=True, index=True
    )

    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), nullable=False, index=True)
    phone_number = db.Column(db.String(20), nullable=False)
    address = db.Column(db.String(200), nullable=True)
    city = db.Column(db.String(50), nullable=True)
    company = db.Column(db.String(100), nullable=True)
    source = db.Column(
        db.Enum(LeadSource, values_callable=lambda x: [e.value for e in x]),
        server_default=db.text("'Other'"),
        default=LeadSource.OTHER,
    )
    status = db.Column(
        db.Enum(CustomerStatus, values_callable=lambda x: [e.value for e in x]),
        server_default=db.text("'New'"),
        default=CustomerStatus.NEW,
        index=True,
    )
    notes = db.Column(db.Text, nullable=True)

    # GST Details
    gst_number = db.Column(db.String(15), nullable=True, index=True)
    trade_name = db.Column(db.String(200), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    pincode = db.Column(db.String(10), nullable=True)
    business_type = db.Column(db.String(100), nullable=True)
    gst_status = db.Column(db.String(50), nullable=True)

    # Multi-tenant field — NOT NULL: every customer must belong to an organization
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # Foreign Keys
    assigned_to = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )
    created_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    updated_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )

    # Relationships
    lead = db.relationship(
        "Lead", backref=db.backref("converted_customer", uselist=False)
    )
    assignee = db.relationship(
        "Employee", foreign_keys=[assigned_to], backref="assigned_customers"
    )
    creator = db.relationship(
        "Employee", foreign_keys=[created_by], backref="customers_created"
    )
    updater = db.relationship(
        "Employee", foreign_keys=[updated_by], backref="customers_updated"
    )
    organization = db.relationship("Organization", back_populates="customers")

    __table_args__ = (
        db.UniqueConstraint("email", "organization_id", name="uq_customer_email_org"),
        db.UniqueConstraint("phone_number", "organization_id", name="uq_customer_phone_org"),
    )

    @property
    def status_display(self):
        return self.status.value if self.status else ""

    def __repr__(self):
        return f"<Customer {self.name}>"


class CustomerDocument(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(
        db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True
    )
    filename = db.Column(db.String(255), nullable=False)  # Stored filename
    original_name = db.Column(db.String(255), nullable=False)  # Original user filename
    file_type = db.Column(db.String(50), nullable=True)  # e.g. 'pdf', 'docx', 'png'
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )

    # Relationships
    customer = db.relationship(
        "Customer", backref=db.backref("documents", cascade="all, delete-orphan")
    )

    def __repr__(self):
        return f"<CustomerDocument {self.original_name}>"


class LeadActivity(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(
        db.Integer, db.ForeignKey("lead.id"), nullable=False, index=True
    )
    activity_type = db.Column(
        db.Enum(ActivityType, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    description = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    created_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )

    # Multi-tenant field
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )

    # Relationships
    lead = db.relationship(
        "Lead", backref=db.backref("activities", cascade="all, delete-orphan")
    )
    creator = db.relationship(
        "Employee", foreign_keys=[created_by], backref="activities_created"
    )
    organization = db.relationship("Organization", back_populates="activities")

    def __repr__(self):
        return f"<LeadActivity {self.activity_type.name} for Lead {self.lead_id}>"


class LeadComment(db.Model):
    """Comments on a Lead — visible to the team."""

    __tablename__ = "lead_comment"

    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(db.Integer, db.ForeignKey("lead.id"), nullable=False, index=True)
    comment = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)

    lead = db.relationship("Lead", backref=db.backref("comments", cascade="all, delete-orphan", order_by="LeadComment.created_at.desc()"))
    author = db.relationship("Employee", foreign_keys=[created_by])

    def __repr__(self):
        return f"<LeadComment {self.id} on Lead {self.lead_id}>"


class LeadSystemLog(db.Model):
    """Automatic system-generated activity log for a lead."""

    __tablename__ = "lead_system_log"

    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(db.Integer, db.ForeignKey("lead.id"), nullable=False, index=True)
    event_type = db.Column(db.String(80), nullable=False)  # e.g. 'lead_created', 'status_changed'
    message = db.Column(db.Text, nullable=False)
    icon = db.Column(db.String(10), default="🔔")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)

    lead = db.relationship("Lead", backref=db.backref("system_logs", cascade="all, delete-orphan", order_by="LeadSystemLog.created_at.desc()"))
    actor = db.relationship("Employee", foreign_keys=[actor_id])

    def __repr__(self):
        return f"<LeadSystemLog {self.event_type} on Lead {self.lead_id}>"


class LeadFollowUp(db.Model):
    """Tracks follow-up interactions for a specific lead."""

    __tablename__ = "lead_follow_up"

    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(
        db.Integer, db.ForeignKey("lead.id"), nullable=False, index=True
    )

    # Follow-up details
    method = db.Column(
        db.Enum(FollowUpMethod, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=FollowUpMethod.CALL,
    )
    outcome = db.Column(
        db.Enum(FollowUpOutcome, values_callable=lambda x: [e.value for e in x]),
        nullable=True,
    )
    notes = db.Column(db.Text, nullable=True)  # What was discussed
    follow_up_date = db.Column(
        db.DateTime, nullable=False
    )  # When the follow-up is/was scheduled
    next_follow_up_date = db.Column(db.DateTime, nullable=True)  # Schedule the next one

    is_done = db.Column(db.Boolean, default=False, index=True)  # Completed?

    # Multi-tenant
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )

    # Audit
    created_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    creator = db.relationship(
        "Employee", foreign_keys=[created_by], backref="follow_ups_created"
    )
    organization = db.relationship(
        "Organization", backref=db.backref("lead_follow_ups", lazy="dynamic")
    )


class LeadWorkflow(db.Model):
    """Persisted dynamic multi-stage Lead lifecycle & decision workflow."""

    __tablename__ = "lead_workflow"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    lead_id = db.Column(
        db.Integer, db.ForeignKey("lead.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )

    workflow_stage = db.Column(db.String(50), nullable=False, default="REQUIREMENT_COLLECTION", index=True)

    # Step 2: Requirements
    requirement_summary = db.Column(db.Text, nullable=True)
    requirement_uploaded = db.Column(db.Boolean, default=False, nullable=False)

    # Step 3: Sizes & Measurement Branch
    sizes_available = db.Column(db.String(10), nullable=True)  # 'YES' | 'NO' | None
    size_verified = db.Column(db.Boolean, default=False, nullable=False)
    size_notes = db.Column(db.Text, nullable=True)

    measurement_status = db.Column(db.String(30), nullable=False, default="NOT_REQUIRED", index=True)
    measurement_assigned_to_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="SET NULL"), nullable=True, index=True
    )
    measurement_scheduled_at = db.Column(db.DateTime, nullable=True)
    measurement_site_address = db.Column(db.Text, nullable=True)
    measurement_completed_at = db.Column(db.DateTime, nullable=True)
    measurement_remarks = db.Column(db.Text, nullable=True)
    measurement_assignment_version = db.Column(
        db.Integer, nullable=False, default=0, server_default=db.text("0")
    )

    # Step 4: Quotation Branch
    quotation_created = db.Column(db.String(10), nullable=True)  # 'YES' | 'NO' | None
    quotation_id = db.Column(
        db.Integer, db.ForeignKey("quotation.id", ondelete="SET NULL"), nullable=True, index=True
    )
    external_quotation_ref = db.Column(db.String(120), nullable=True)
    external_quotation_amount = db.Column(db.Float, nullable=True)
    quotation_notes = db.Column(db.Text, nullable=True)
    quotation_status = db.Column(db.String(40), nullable=False, default="PENDING", index=True)
    quotation_sent_at = db.Column(db.DateTime, nullable=True)

    # Step 5: Customer Decision & Pre-Order Check
    customer_decision = db.Column(db.String(20), nullable=False, default="PENDING", index=True)
    decision_notes = db.Column(db.Text, nullable=True)
    hold_followup_date = db.Column(db.DateTime, nullable=True)
    decision_at = db.Column(db.DateTime, nullable=True)

    updated_by_id = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    lead = db.relationship("Lead", back_populates="workflow")
    measurement_assignee = db.relationship("Employee", foreign_keys=[measurement_assigned_to_id])
    quotation = db.relationship("Quotation", foreign_keys=[quotation_id])
    updated_by = db.relationship("Employee", foreign_keys=[updated_by_id])

    def __repr__(self):
        return f"<LeadWorkflow lead={self.lead_id} stage={self.workflow_stage}>"

    def __repr__(self):
        return f"<LeadFollowUp {self.method.value} for Lead {self.lead_id} on {self.follow_up_date}>"


class WhatsMarketingSettings(db.Model):
    """Legacy Phase 1 single-webhook configuration (retained for backward-compatible migration)."""

    __tablename__ = "whatsmarketing_settings"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organization.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    webhook_url = db.Column(db.Text, nullable=True)
    is_enabled = db.Column(db.Boolean, default=False, nullable=False)
    migration_status = db.Column(db.String(32), nullable=True)
    migrated_event_type = db.Column(db.String(64), nullable=True)
    migrated_at = db.Column(db.DateTime, nullable=True)
    updated_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    organization = db.relationship(
        "Organization",
        backref=db.backref("whatsmarketing_settings", uselist=False, cascade="all, delete-orphan"),
    )
    updated_by = db.relationship("Employee", foreign_keys=[updated_by_id])

    @property
    def has_webhook_url(self) -> bool:
        return bool((self.webhook_url or "").strip())

    def masked_webhook_hint(self) -> str:
        """Return a non-sensitive masked hint for UI without exposing the real webhook URL."""
        raw = (self.webhook_url or "").strip()
        if not raw:
            return ""
        scheme = "https" if raw.lower().startswith("https://") else "http"
        tail = raw[-4:] if len(raw) >= 4 else "****"
        return f"{scheme}://••••••••/{tail}"

    def __repr__(self):
        return f"<WhatsMarketingSettings org={self.organization_id} enabled={self.is_enabled}>"


class WhatsMarketingWebhookConfig(db.Model):
    """Per-organization, event-scoped WhatsMarketing webhook endpoint configuration."""

    __tablename__ = "whatsmarketing_webhook_config"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organization.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = db.Column(db.String(120), nullable=False)
    event_type = db.Column(db.String(64), nullable=False, index=True)
    webhook_url = db.Column(db.Text, nullable=False)
    is_enabled = db.Column(db.Boolean, default=True, nullable=False, index=True)
    created_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "event_type", name="uq_wm_webhook_cfg_org_event"),
        Index(
            "ix_wm_webhook_cfg_org_event_enabled",
            "organization_id",
            "event_type",
            "is_enabled",
        ),
    )

    organization = db.relationship(
        "Organization",
        backref=db.backref("whatsmarketing_webhooks", cascade="all, delete-orphan"),
    )
    created_by = db.relationship("Employee", foreign_keys=[created_by_id])
    updated_by = db.relationship("Employee", foreign_keys=[updated_by_id])

    @property
    def has_webhook_url(self) -> bool:
        return bool((self.webhook_url or "").strip())

    def masked_webhook_hint(self) -> str:
        """Return a non-sensitive masked hint for UI without exposing the real webhook URL."""
        raw = (self.webhook_url or "").strip()
        if not raw:
            return ""
        scheme = "https" if raw.lower().startswith("https://") else "http"
        tail = raw[-4:] if len(raw) >= 4 else "****"
        return f"{scheme}://••••••••/{tail}"

    def __repr__(self):
        return (
            f"<WhatsMarketingWebhookConfig id={self.id} org={self.organization_id} "
            f"event={self.event_type} enabled={self.is_enabled}>"
        )


class WhatsAppNotificationLog(db.Model):
    """Audit log and retry state for outbound WhatsMarketing webhook notifications."""

    __tablename__ = "whatsapp_notification_log"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lead_id = db.Column(
        db.Integer, db.ForeignKey("lead.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="SET NULL"), nullable=True, index=True
    )
    webhook_config_id = db.Column(
        db.Integer,
        db.ForeignKey("whatsmarketing_webhook_config.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    recipient_phone = db.Column(db.String(30), nullable=False)
    event_type = db.Column(db.String(50), nullable=False, index=True)
    payload_json = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(30), nullable=False, default="FAILED", index=True)
    http_status = db.Column(db.Integer, nullable=True)
    response_body = db.Column(db.Text, nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    assignment_generation = db.Column(
        db.Integer, nullable=False, default=1, server_default=db.text("1")
    )
    retry_count = db.Column(db.Integer, default=0, nullable=False)
    retry_claimed_at = db.Column(db.DateTime, nullable=True, index=True)
    retry_lease_expires_at = db.Column(db.DateTime, nullable=True, index=True)
    retry_claim_token = db.Column(db.String(64), nullable=True)
    retried_from_id = db.Column(
        db.Integer,
        db.ForeignKey("whatsapp_notification_log.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True
    )
    sent_at = db.Column(db.DateTime, nullable=True)

    organization = db.relationship("Organization", backref="whatsapp_notification_logs")
    lead = db.relationship(
        "Lead",
        backref=db.backref("whatsapp_logs", lazy="dynamic", cascade="all, delete-orphan"),
    )
    employee = db.relationship("Employee", foreign_keys=[employee_id])
    webhook_config = db.relationship(
        "WhatsMarketingWebhookConfig",
        foreign_keys=[webhook_config_id],
        backref=db.backref("notification_logs", lazy="dynamic"),
    )
    created_by = db.relationship("Employee", foreign_keys=[created_by_id])

    def __repr__(self):
        return (
            f"<WhatsAppNotificationLog id={self.id} lead={self.lead_id} "
            f"status={self.status} event={self.event_type}>"
        )


class MeasurementPortalToken(db.Model):
    """Expiring, revocable single-assignment access token hash for Technician Mobile Measurement Portal."""

    __tablename__ = "measurement_portal_token"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lead_id = db.Column(
        db.Integer, db.ForeignKey("lead.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workflow_id = db.Column(
        db.Integer, db.ForeignKey("lead_workflow.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="CASCADE"), nullable=False, index=True
    )
    assignment_generation = db.Column(db.Integer, nullable=False, default=1)
    token_hash = db.Column(db.String(128), nullable=False, unique=True, index=True)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    is_revoked = db.Column(db.Boolean, default=False, nullable=False, index=True)
    revoked_at = db.Column(db.DateTime, nullable=True)
    revoked_reason = db.Column(db.String(200), nullable=True)
    first_opened_at = db.Column(db.DateTime, nullable=True)
    last_opened_at = db.Column(db.DateTime, nullable=True)
    submitted_at = db.Column(db.DateTime, nullable=True, index=True)
    created_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_meas_portal_tok_org_lead_gen", "organization_id", "lead_id", "assignment_generation"),
        Index("ix_meas_portal_tok_org_emp_active", "organization_id", "employee_id", "is_revoked"),
    )

    organization = db.relationship("Organization", backref="measurement_portal_tokens")
    lead = db.relationship(
        "Lead",
        backref=db.backref("measurement_portal_tokens", lazy="dynamic", cascade="all, delete-orphan"),
    )
    workflow = db.relationship(
        "LeadWorkflow",
        backref=db.backref("portal_tokens", lazy="dynamic", cascade="all, delete-orphan"),
    )
    employee = db.relationship("Employee", foreign_keys=[employee_id])
    created_by = db.relationship("Employee", foreign_keys=[created_by_id])

    def __repr__(self):
        return (
            f"<MeasurementPortalToken id={self.id} lead={self.lead_id} "
            f"emp={self.employee_id} gen={self.assignment_generation} revoked={self.is_revoked}>"
        )


class MeasurementSubmission(db.Model):
    """Audit record of field technician measurement photos and remarks submitted via Mobile Portal."""

    __tablename__ = "measurement_submission"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lead_id = db.Column(
        db.Integer, db.ForeignKey("lead.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workflow_id = db.Column(
        db.Integer, db.ForeignKey("lead_workflow.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="SET NULL"), nullable=True, index=True
    )
    portal_token_id = db.Column(
        db.Integer,
        db.ForeignKey("measurement_portal_token.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
        index=True,
    )
    assignment_generation = db.Column(db.Integer, nullable=False, default=1)
    remarks = db.Column(db.Text, nullable=True)
    photo_count = db.Column(db.Integer, nullable=False, default=0)
    source = db.Column(db.String(30), nullable=False, default="MOBILE_PORTAL")
    submitted_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    __table_args__ = (
        Index("ix_meas_sub_org_lead", "organization_id", "lead_id", "submitted_at"),
    )

    organization = db.relationship("Organization", backref="measurement_submissions")
    lead = db.relationship(
        "Lead",
        backref=db.backref("measurement_submissions", lazy="dynamic", cascade="all, delete-orphan"),
    )
    workflow = db.relationship(
        "LeadWorkflow",
        backref=db.backref("measurement_submissions", lazy="dynamic", cascade="all, delete-orphan"),
    )
    employee = db.relationship("Employee", foreign_keys=[employee_id])
    portal_token = db.relationship("MeasurementPortalToken", foreign_keys=[portal_token_id])

    def __repr__(self):
        return f"<MeasurementSubmission id={self.id} lead={self.lead_id} emp={self.employee_id} photos={self.photo_count}>"


class TaskActivity(db.Model):
    """Per-task collaborative activity timeline — never overwrites description."""

    __tablename__ = "task_activity"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(
        db.Integer, db.ForeignKey("task.id"), nullable=False, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )
    employee_id = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    activity_type = db.Column(
        db.Enum(TaskActivityType, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=TaskActivityType.COMMENT,
    )
    call_result = db.Column(
        db.Enum(CallResult, values_callable=lambda x: [e.value for e in x]),
        nullable=True,
    )
    message = db.Column(db.Text, nullable=False)
    next_follow_up_datetime = db.Column(db.DateTime, nullable=True)
    is_deleted = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    employee = db.relationship(
        "Employee",
        foreign_keys=[employee_id],
        backref=db.backref("task_activities", lazy="dynamic"),
    )
    organization = db.relationship(
        "Organization",
        backref=db.backref("task_activities", lazy="dynamic"),
    )
    attachments = db.relationship(
        "CRMDocument",
        backref="task_activity",
        lazy="dynamic",
        cascade="all, delete-orphan",
        foreign_keys="CRMDocument.task_activity_id",
    )

    def __repr__(self):
        return f"<TaskActivity {self.activity_type.value} on Task {self.task_id}>"


class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False, server_default=db.text("'Generic Task'"))
    description = db.Column(db.Text, nullable=True)
    due_date = db.Column(db.DateTime, nullable=True)
    status = db.Column(
        db.Enum(TaskStatus, values_callable=lambda x: [e.value for e in x]),
        default=TaskStatus.PENDING,
        index=True,
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    is_deleted = db.Column(db.Boolean, default=False, server_default=db.text('0'))
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # Multi-tenant field
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )

    # Foreign Keys
    assigned_to = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )
    created_by = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=False, index=True, server_default=db.text("'1'")
    )
    lead_id = db.Column(db.Integer, db.ForeignKey("lead.id"), nullable=True, index=True)
    project_id = db.Column(
        db.Integer, db.ForeignKey("project.id"), nullable=True, index=True
    )

    # Relationships
    assignee = db.relationship(
        "Employee",
        foreign_keys=[assigned_to],
        backref=db.backref("tasks_assigned", lazy="dynamic"),
    )
    creator = db.relationship(
        "User",
        foreign_keys=[created_by],
        backref=db.backref("tasks_created", lazy="dynamic"),
    )
    lead_record = db.relationship(
        "Lead",
        foreign_keys=[lead_id],
        backref=db.backref("tasks_related", lazy="dynamic"),
    )
    project = db.relationship(
        "Project",
        foreign_keys=[project_id],
        backref=db.backref("tasks_related", lazy="dynamic"),
    )
    organization = db.relationship(
        "Organization",
        foreign_keys=[organization_id],
        backref=db.backref("tasks", lazy="dynamic"),
    )
    documents = db.relationship(
        "CRMDocument", backref="task", lazy="dynamic", cascade="all, delete-orphan"
    )

    @property
    def status_display(self):
        return self.status.value if self.status else ""

    def __repr__(self):
        return f"<Task {self.title}>"


class TaskFollowupRequest(db.Model):
    __tablename__ = "task_followup_requests"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("task.id"), nullable=False, index=True)
    requested_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)
    requested_to = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)
    message = db.Column(db.Text, nullable=False)
    priority = db.Column(
        db.Enum(TaskFollowupPriority, values_callable=lambda x: [e.value for e in x]),
        default=TaskFollowupPriority.NORMAL
    )
    status = db.Column(
        db.Enum(TaskFollowupStatus, values_callable=lambda x: [e.value for e in x]),
        default=TaskFollowupStatus.PENDING
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationships
    task = db.relationship("Task", backref=db.backref("followup_requests", lazy="dynamic", cascade="all, delete-orphan"))
    requester = db.relationship("Employee", foreign_keys=[requested_by])
    assignee = db.relationship("Employee", foreign_keys=[requested_to])


class TaskFollowupResponse(db.Model):
    __tablename__ = "task_followup_responses"

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(db.Integer, db.ForeignKey("task_followup_requests.id"), nullable=False, index=True)
    progress_percentage = db.Column(db.Integer, nullable=False, default=0)
    current_status = db.Column(
        db.Enum(TaskStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=True
    )
    remark = db.Column(db.Text, nullable=False)
    attachment_path = db.Column(db.String(255), nullable=True)
    responded_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)
    responded_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationships
    request = db.relationship("TaskFollowupRequest", backref=db.backref("responses", lazy="dynamic", cascade="all, delete-orphan"))
    responder = db.relationship("Employee", foreign_keys=[responded_by])


class DailyTask(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    date = db.Column(db.Date, default=datetime.utcnow().date, nullable=False)
    task_description = db.Column(db.Text, nullable=False)
    hours_spent = db.Column(db.Float, nullable=True)
    work_category = db.Column(
        db.String(50), nullable=True, default="General"
    )  # Site visit, fabrication, office, etc.

    # Tenancy
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )
    project_id = db.Column(
        db.Integer, db.ForeignKey("project.id"), nullable=True, index=True
    )

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    # Relationships
    employee = db.relationship(
        "Employee", backref=db.backref("daily_tasks", lazy="dynamic")
    )
    organization = db.relationship(
        "Organization", backref=db.backref("daily_tasks", lazy="dynamic")
    )
    project = db.relationship(
        "Project", backref=db.backref("daily_tasks", lazy="dynamic")
    )
    documents = db.relationship(
        "CRMDocument",
        backref="daily_task",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<DailyTask {self.id} for Employee {self.employee_id}>"


class Project(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)
    status = db.Column(
        db.Enum(ProjectStatus, values_callable=lambda x: [e.value for e in x]),
        default=ProjectStatus.PLANNING,
        index=True,
    )
    work_type = db.Column(
        db.Enum(ProjectWorkType, values_callable=lambda x: [e.value for e in x]),
        default=ProjectWorkType.GLASS,
        nullable=True,
    )
    category = db.Column(
        db.Enum(ProjectCategory, values_callable=lambda x: [e.value for e in x]),
        default=ProjectCategory.COMMERCIAL,
        nullable=True,
    )

    # Multi-tenant field
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )

    # Optional link to individual customer
    customer_id = db.Column(
        db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True
    )

    # Optional link to org customer + responsible member
    org_customer_id = db.Column(
        db.Integer, db.ForeignKey("org_customer.id"), nullable=True, index=True
    )
    org_customer_member_id = db.Column(
        db.Integer, db.ForeignKey("org_customer_member.id"), nullable=True, index=True
    )

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # Foreign Keys
    assigned_to = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )
    created_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    updated_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )

    # Relationships
    customer = db.relationship(
        "Customer", backref=db.backref("projects", lazy="dynamic")
    )
    org_customer = db.relationship(
        "OrgCustomer",
        foreign_keys=[org_customer_id],
        backref=db.backref("projects", lazy="dynamic"),
    )
    org_customer_member = db.relationship(
        "OrgCustomerMember",
        foreign_keys=[org_customer_member_id],
        backref=db.backref("projects", lazy="dynamic"),
    )
    assignee = db.relationship(
        "Employee", foreign_keys=[assigned_to], backref="assigned_projects"
    )
    creator = db.relationship(
        "Employee", foreign_keys=[created_by], backref="projects_created"
    )
    updater = db.relationship(
        "Employee", foreign_keys=[updated_by], backref="projects_updated"
    )
    documents = db.relationship(
        "CRMDocument", backref="project", lazy="dynamic", cascade="all, delete-orphan"
    )
    organization = db.relationship("Organization", backref="projects")

    @property
    def status_display(self):
        return self.status.value if self.status else ""

    def __repr__(self):
        return f"<Project {self.name}>"


class ActivityLog(db.Model):
    """Universal activity log for all CRM actions."""

    __tablename__ = "activity_log"

    id = db.Column(db.Integer, primary_key=True)

    # What happened
    action = db.Column(
        db.String(50), nullable=False
    )  # e.g. 'customer_added', 'project_updated'
    entity_type = db.Column(
        db.String(30), nullable=False
    )  # 'customer', 'lead', 'project', 'document'
    entity_id = db.Column(db.Integer, nullable=True)  # ID of the affected record
    entity_name = db.Column(db.String(200), nullable=True)  # Name snapshot for display
    description = db.Column(db.Text, nullable=True)  # Full human-readable description

    # Who did it
    actor_id = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )

    # Detailed change tracking
    field_name = db.Column(db.String(100), nullable=True)
    old_value = db.Column(db.Text, nullable=True)
    new_value = db.Column(db.Text, nullable=True)
    meta_data = db.Column(db.JSON, nullable=True)  # Named meta_data to avoid SQLAlchemy conflict
    related_entity_type = db.Column(db.String(50), nullable=True)
    related_entity_id = db.Column(db.Integer, nullable=True)

    # Multi-tenancy
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    # Relationships
    actor = db.relationship(
        "Employee", foreign_keys=[actor_id], backref="activity_logs"
    )
    organization = db.relationship("Organization", backref="activity_logs")

    def __repr__(self):
        return f"<ActivityLog {self.action} on {self.entity_type} {self.entity_id}>"


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    recipient_id = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    sender_id = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )

    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    link = db.Column(db.String(255), nullable=True)  # URL to redirect when clicked

    is_read = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Tenancy
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    # Relationships
    recipient = db.relationship(
        "Employee",
        foreign_keys=[recipient_id],
        backref=db.backref("notifications", lazy="dynamic"),
    )
    sender = db.relationship(
        "Employee",
        foreign_keys=[sender_id],
        backref=db.backref("sent_notifications", lazy="dynamic"),
    )
    organization = db.relationship("Organization", backref="notifications_list")

    def __repr__(self):
        return f"<Notification {self.title} for {self.recipient_id}>"


class Invoice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_number = db.Column(db.String(20), unique=True, nullable=False, index=True)
    customer_id = db.Column(
        db.Integer, db.ForeignKey("customer.id"), nullable=False, index=True
    )
    project_id = db.Column(
        db.Integer, db.ForeignKey("project.id"), nullable=True, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )
    invoice_title = db.Column(db.String(100), default="Tax Invoice")

    subtotal = db.Column(db.Float, default=0.0)
    amount = db.Column(db.Float, default=0.0)  # Used as taxable amount in some contexts
    total_discount = db.Column(db.Float, default=0.0)
    total_discount_type = db.Column(db.String(10), default="flat")  # 'flat' | 'percent'

    additional_charges = db.Column(db.Float, default=0.0)
    additional_charges_taxable = db.Column(db.Boolean, default=False)
    additional_charges_label = db.Column(db.String(100), nullable=True)

    sgst = db.Column(db.Float, default=0.0)
    cgst = db.Column(db.Float, default=0.0)
    igst = db.Column(db.Float, default=0.0)
    gst_amount = db.Column(db.Float, default=0.0)
    total_amount = db.Column(db.Float, default=0.0)
    total_in_words = db.Column(db.String(255), nullable=True)
    total_quantity = db.Column(db.Float, default=0.0)

    status = db.Column(
        db.Enum(InvoiceStatus, values_callable=lambda x: [e.value for e in x]),
        default=InvoiceStatus.UNPAID,
        index=True,
    )

    issue_date = db.Column(db.DateTime, default=datetime.utcnow)
    due_date = db.Column(db.DateTime, nullable=True)

    # GST type for auto split
    is_igst = db.Column(db.Boolean, default=False)

    notes = db.Column(db.Text, nullable=True)
    terms_conditions = db.Column(db.Text, nullable=True)
    references = db.Column(db.String(100), nullable=True)  # PO/Reference number

    # Signature
    signature_label = db.Column(db.String(100), default="Authorised Signatory")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, nullable=True)

    # Relationships
    customer = db.relationship(
        "Customer", backref=db.backref("invoices", lazy="dynamic")
    )
    project = db.relationship("Project", backref=db.backref("invoices", lazy="dynamic"))
    organization = db.relationship("Organization", backref="invoices")
    creator = db.relationship(
        "Employee", foreign_keys=[created_by], backref="invoices_created"
    )
    items = db.relationship(
        "InvoiceItem",
        primaryjoin="and_(Invoice.id==InvoiceItem.invoice_id, InvoiceItem.is_deleted.isnot(True))",
        backref="invoice",
        cascade="save-update, merge",
    )

    @property
    def status_display(self):
        return self.status.value if self.status else ""

    def __repr__(self):
        return f"<Invoice {self.invoice_number}>"


class InvoiceItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(
        db.Integer, db.ForeignKey("invoice.id"), nullable=False, index=True
    )

    sort_order = db.Column(db.Integer, default=0)
    group_name = db.Column(db.String(100), nullable=True)
    item_name = db.Column(db.String(255), nullable=True)
    description = db.Column(db.Text, nullable=True)
    hsn_sac = db.Column(db.String(20), nullable=True)  # HSN or SAC code

    width = db.Column(db.Float, nullable=True)
    height = db.Column(db.Float, nullable=True)
    dimensions = db.Column(db.String(100), nullable=True)

    formula_type = db.Column(
        db.String(50), nullable=True, default="standard"
    )  # 'sqft', 'pcs', 'custom'
    quantity = db.Column(db.Float, default=1.0)
    chargeable_quantity = db.Column(db.Float, nullable=True)

    unit = db.Column(db.String(20), nullable=True, default="Sq.Ft")
    rate = db.Column(db.Float, default=0.0)
    discount = db.Column(db.Float, default=0.0)
    discount_type = db.Column(db.String(10), default="flat")  # 'flat' | 'percent'

    # Tax
    gst_percentage = db.Column(db.Float, default=18.0)
    sgst_rate = db.Column(db.Float, default=9.0)
    cgst_rate = db.Column(db.Float, default=9.0)
    igst_rate = db.Column(db.Float, default=0.0)

    # Amounts
    amount = db.Column(db.Float, default=0.0)  # pre-tax subtotal
    gst_amount = db.Column(db.Float, default=0.0)
    total = db.Column(db.Float, default=0.0)  # amount + gst
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    def __repr__(self):
        return f"<InvoiceItem {self.description}>"


class Expense(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    date = db.Column(db.DateTime, default=datetime.utcnow)
    category = db.Column(
        db.Enum(ExpenseCategory, values_callable=lambda x: [e.value for e in x]),
        default=ExpenseCategory.OTHER,
    )
    status = db.Column(
        db.Enum(ExpenseStatus, values_callable=lambda x: [e.value for e in x]),
        default=ExpenseStatus.PENDING,
    )
    description = db.Column(db.Text, nullable=True)
    receipt_path = db.Column(db.String(255), nullable=True)  # Filename of the proof
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, nullable=True)

    # Foreign Keys
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )
    employee_id = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    project_id = db.Column(
        db.Integer, db.ForeignKey("project.id"), nullable=True, index=True
    )

    # Relationships
    organization = db.relationship("Organization", back_populates="expenses")
    employee = db.relationship(
        "Employee", backref=db.backref("expenses", lazy="dynamic")
    )
    project = db.relationship("Project", backref=db.backref("expenses", lazy="dynamic"))

    @property
    def category_display(self):
        return self.category.value if self.category else "Other"

    @property
    def status_display(self):
        return self.status.value if self.status else "Pending"

    def __repr__(self):
        return f"<Expense {self.title} - {self.amount}>"


class QuotationDocType(Enum):
    QUOTATION = "Quotation"
    PROFORMA_INVOICE = "Proforma Invoice"
    SALES_ORDER = "Sales Order"


class ValidTillType(Enum):
    DATE = "date"
    DAYS = "days"
    NONE = "none"


class Quotation(db.Model):
    __tablename__ = "quotation"
    id = db.Column(db.Integer, primary_key=True)

    # Header
    quotation_title = db.Column(db.String(100), default="Quotation")
    doc_type = db.Column(
        db.Enum(QuotationDocType, values_callable=lambda x: [e.value for e in x]),
        default=QuotationDocType.QUOTATION,
    )
    quotation_number = db.Column(db.String(50), unique=True, nullable=False, index=True)
    issue_date = db.Column(db.DateTime, default=datetime.utcnow)
    due_date = db.Column(db.DateTime, nullable=True)
    valid_till_type = db.Column(
        db.String(10), default="date"
    )  # 'date' | 'days' | 'none'
    valid_till_days = db.Column(db.Integer, nullable=True)

    # Links
    customer_id = db.Column(
        db.Integer, db.ForeignKey("customer.id"), nullable=True, index=True
    )
    lead_id = db.Column(db.Integer, db.ForeignKey("lead.id"), nullable=True, index=True)
    project_id = db.Column(
        db.Integer, db.ForeignKey("project.id"), nullable=True, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    # Standard custom fields
    source = db.Column(db.String(255), nullable=True)
    timeline = db.Column(db.String(255), nullable=True)
    amendment_no = db.Column(db.String(50), nullable=True)
    measurements = db.Column(db.String(255), nullable=True)
    quote_level = db.Column(db.String(255), nullable=True)
    sales_source = db.Column(db.String(255), nullable=True)
    delivery_terms = db.Column(db.String(500), nullable=True)
    payment_terms = db.Column(db.String(500), nullable=True)
    shop_drawings = db.Column(db.String(255), nullable=True)
    project_lead_name = db.Column(db.String(255), nullable=True)
    application = db.Column(db.String(255), nullable=True)
    manager_in_charge = db.Column(db.String(255), nullable=True)
    references = db.Column(db.String(255), nullable=True)
    delivery_tat = db.Column(db.String(255), nullable=True)
    mode_of_delivery = db.Column(db.String(255), nullable=True)
    unloading = db.Column(db.String(255), nullable=True)
    freight_unloading = db.Column(db.String(255), nullable=True)

    # Financials
    subtotal = db.Column(db.Float, default=0.0)
    total_discount = db.Column(db.Float, default=0.0)
    total_discount_type = db.Column(db.String(10), default="flat")  # 'flat' | 'percent'
    additional_charges = db.Column(db.Float, default=0.0)
    additional_charges_taxable = db.Column(db.Boolean, default=False)
    additional_charges_label = db.Column(db.String(100), nullable=True)
    sgst = db.Column(db.Float, default=0.0)
    cgst = db.Column(db.Float, default=0.0)
    igst = db.Column(db.Float, default=0.0)
    gst_amount = db.Column(db.Float, default=0.0)
    total_amount = db.Column(db.Float, default=0.0)
    total_in_words = db.Column(db.String(255), nullable=True)
    total_quantity = db.Column(db.Float, default=0.0)

    # Payment
    advance_payment = db.Column(db.Float, default=0.0)
    mode_of_payment = db.Column(db.String(100), nullable=True)
    balance_payment = db.Column(db.Float, default=0.0)

    # GST type for auto split
    is_igst = db.Column(db.Boolean, default=False)  # If True → IGST, else SGST+CGST

    # Notes / Terms / Annexure
    notes = db.Column(db.Text, nullable=True)
    additional_info = db.Column(db.Text, nullable=True)
    terms_conditions = db.Column(db.Text, nullable=True)

    # Signature
    signature_label = db.Column(db.String(100), default="Authorised Signatory")

    # Status
    status = db.Column(
        db.Enum(QuotationStatus, values_callable=lambda x: [e.value for e in x]),
        default=QuotationStatus.DRAFT,
        index=True,
    )

    # Audit
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, nullable=True)

    # Relationships
    customer = db.relationship(
        "Customer", backref=db.backref("quotations", lazy="dynamic")
    )
    lead = db.relationship("Lead", backref=db.backref("quotations", lazy="dynamic"))
    project = db.relationship(
        "Project", backref=db.backref("quotations", lazy="dynamic")
    )
    organization = db.relationship("Organization", backref="quotations")
    creator = db.relationship(
        "Employee", foreign_keys=[created_by], backref="quotations_created"
    )
    items = db.relationship(
        "QuotationItem",
        primaryjoin="and_(Quotation.id==QuotationItem.quotation_id, QuotationItem.is_deleted.isnot(True))",
        backref="quotation",
        cascade="save-update, merge",
        order_by="QuotationItem.sort_order",
    )
    custom_field_values = db.relationship(
        "QuotationCustomFieldValue",
        primaryjoin="and_(Quotation.id==QuotationCustomFieldValue.quotation_id, QuotationCustomFieldValue.is_deleted.isnot(True))",
        backref="quotation",
        cascade="save-update, merge",
    )
    attachments = db.relationship(
        "QuotationAttachment",
        primaryjoin="and_(Quotation.id==QuotationAttachment.quotation_id, QuotationAttachment.is_deleted.isnot(True))",
        backref="quotation",
        cascade="save-update, merge",
    )
    signatures = db.relationship(
        "QuotationSignature",
        primaryjoin="and_(Quotation.id==QuotationSignature.quotation_id, QuotationSignature.is_deleted.isnot(True))",
        backref="quotation",
        cascade="save-update, merge",
    )
    tax_summary = db.relationship(
        "QuotationTaxSummary",
        primaryjoin="and_(Quotation.id==QuotationTaxSummary.quotation_id, QuotationTaxSummary.is_deleted.isnot(True))",
        backref="quotation",
        cascade="save-update, merge",
    )
    term_links = db.relationship(
        "QuotationTermLink",
        primaryjoin="and_(Quotation.id==QuotationTermLink.quotation_id, QuotationTermLink.is_deleted.isnot(True))",
        backref="quotation",
        cascade="save-update, merge",
    )

    @property
    def status_display(self):
        return self.status.value if self.status else ""

    @property
    def doc_type_display(self):
        return self.doc_type.value if self.doc_type else "Quotation"

    def __repr__(self):
        return f"<Quotation {self.quotation_number}>"


class QuotationItem(db.Model):
    __tablename__ = "quotation_item"
    id = db.Column(db.Integer, primary_key=True)
    quotation_id = db.Column(
        db.Integer, db.ForeignKey("quotation.id"), nullable=False, index=True
    )

    sort_order = db.Column(db.Integer, default=0)
    group_name = db.Column(db.String(100), nullable=True)  # E.g., 'Glass', 'Hardware'
    item_name = db.Column(db.String(255), nullable=True)
    description = db.Column(db.Text, nullable=True)
    image = db.Column(db.String(255), nullable=True)  # Path to uploaded picture

    width = db.Column(db.Float, nullable=True)
    height = db.Column(db.Float, nullable=True)
    dimensions = db.Column(db.String(100), nullable=True)

    formula_type = db.Column(
        db.String(50), nullable=True, default="standard"
    )  # 'sqft', 'pcs', 'custom'
    quantity = db.Column(db.Float, nullable=False, default=1.0)
    chargeable_quantity = db.Column(
        db.Float, nullable=True
    )  # E.g., Area if sqft formula

    unit = db.Column(db.String(20), nullable=True, default="Sq.Ft")
    rate = db.Column(db.Float, nullable=False, default=0.0)
    discount = db.Column(db.Float, default=0.0)
    discount_type = db.Column(db.String(10), default="flat")  # 'flat' | 'percent'

    # Tax
    hsn_sac = db.Column(db.String(50), nullable=True)
    gst_percentage = db.Column(db.Float, default=18.0)
    sgst_rate = db.Column(db.Float, default=9.0)
    cgst_rate = db.Column(db.Float, default=9.0)
    igst_rate = db.Column(db.Float, default=0.0)

    # Amounts
    amount = db.Column(db.Float, default=0.0)  # pre-tax subtotal
    gst_amount = db.Column(db.Float, default=0.0)
    total = db.Column(db.Float, default=0.0)  # amount + gst

    # Flags
    is_undefined_size = db.Column(db.Boolean, default=False)
    is_all_selection = db.Column(db.Boolean, default=False)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    def __repr__(self):
        return f"<QuotationItem {self.item_name} for Quotation {self.quotation_id}>"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# QUOTATION SETTINGS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class QuotationSettings(db.Model):
    __tablename__ = "quotation_settings"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organization.id"),
        nullable=False,
        unique=True,
        index=True,
    )

    # Numbering
    number_prefix = db.Column(db.String(10), default="GL")
    number_counter = db.Column(db.Integer, default=1)
    number_format = db.Column(
        db.String(30), default="{prefix}/{year}/{seq:04d}"
    )  # e.g. GL/26/0001
    invoice_counter = db.Column(db.Integer, server_default=db.text("'1'"), default=1)  # Atomic invoice number counter

    # Defaults
    validity_days = db.Column(db.Integer, default=30)
    default_gst_rate = db.Column(db.Float, default=18.0)
    default_sgst_rate = db.Column(db.Float, default=9.0)
    default_cgst_rate = db.Column(db.Float, default=9.0)
    default_igst_rate = db.Column(db.Float, default=18.0)
    default_payment_terms = db.Column(db.Text, nullable=True)
    default_delivery_terms = db.Column(db.Text, nullable=True)
    default_notes = db.Column(db.Text, nullable=True)

    # Company profile for quotation header
    company_name = db.Column(db.String(200), nullable=True)
    company_address = db.Column(db.Text, nullable=True)
    company_gstin = db.Column(db.String(15), nullable=True)
    company_pan = db.Column(db.String(10), nullable=True)
    company_email = db.Column(db.String(120), nullable=True)
    company_phone = db.Column(db.String(20), nullable=True)
    company_logo = db.Column(db.String(255), nullable=True)
    company_state = db.Column(db.String(100), nullable=True)

    # Bank details
    bank_name = db.Column(db.String(100), nullable=True)
    bank_account_no = db.Column(db.String(50), nullable=True)
    bank_ifsc = db.Column(db.String(20), nullable=True)
    bank_branch = db.Column(db.String(100), nullable=True)
    beneficiary_name = db.Column(db.String(100), nullable=True)

    # PDF footer
    pdf_footer_text = db.Column(db.Text, nullable=True)
    show_bank_details_on_pdf = db.Column(db.Boolean, default=True)
    show_signature_on_pdf = db.Column(db.Boolean, default=True)

    # Default signature
    default_signature_path = db.Column(db.String(255), nullable=True)
    default_signature_label = db.Column(db.String(100), default="Authorised Signatory")
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    organization = db.relationship(
        "Organization", backref=db.backref("quotation_settings", uselist=False)
    )

    def __repr__(self):
        return f"<QuotationSettings org={self.organization_id}>"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CUSTOM FIELDS SYSTEM
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class QuotationCustomField(db.Model):
    """Field definitions — reusable blueprint (like a field schema)"""

    __tablename__ = "quotation_custom_field"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    label = db.Column(db.String(100), nullable=False)
    field_key = db.Column(db.String(50), nullable=False)  # snake_case key used in forms
    field_type = db.Column(
        db.String(20), default="text"
    )  # text | number | date | select | textarea
    options = db.Column(db.Text, nullable=True)  # JSON array for select type
    sort_order = db.Column(db.Integer, default=0)
    is_active = db.Column(db.Boolean, default=True)
    is_default_visible = db.Column(db.Boolean, default=False)
    is_system = db.Column(db.Boolean, default=False)  # System fields can't be deleted
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    organization = db.relationship(
        "Organization", backref=db.backref("quotation_custom_fields", lazy="dynamic")
    )

    def __repr__(self):
        return f"<QuotationCustomField {self.label}>"


class QuotationCustomFieldValue(db.Model):
    """Per-quotation values of custom fields"""

    __tablename__ = "quotation_custom_field_value"
    id = db.Column(db.Integer, primary_key=True)
    quotation_id = db.Column(
        db.Integer, db.ForeignKey("quotation.id"), nullable=False, index=True
    )
    field_id = db.Column(
        db.Integer,
        db.ForeignKey("quotation_custom_field.id"),
        nullable=False,
        index=True,
    )
    value = db.Column(db.Text, nullable=True)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    field = db.relationship("QuotationCustomField", backref="field_values")

    def __repr__(self):
        return f"<QuotationCustomFieldValue quotation={self.quotation_id} field={self.field_id}>"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# TERMS & CONDITIONS SYSTEM
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class QuotationTermGroup(db.Model):
    __tablename__ = "quotation_term_group"
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )
    name = db.Column(db.String(100), nullable=False)  # e.g. "Annexure-1"
    description = db.Column(db.String(255), nullable=True)
    sort_order = db.Column(db.Integer, default=0)
    is_active = db.Column(db.Boolean, default=True)
    is_default = db.Column(db.Boolean, default=False)  # auto-attach to new quotations
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    organization = db.relationship(
        "Organization", backref=db.backref("quotation_term_groups", lazy="dynamic")
    )
    terms = db.relationship(
        "QuotationTerm",
        primaryjoin="and_(QuotationTermGroup.id==QuotationTerm.group_id, QuotationTerm.is_deleted.isnot(True))",
        backref="group",
        cascade="save-update, merge",
        order_by="QuotationTerm.sort_order",
    )

    def __repr__(self):
        return f"<QuotationTermGroup {self.name}>"


class QuotationTerm(db.Model):
    __tablename__ = "quotation_term"
    id = db.Column(db.Integer, primary_key=True)
    group_id = db.Column(
        db.Integer, db.ForeignKey("quotation_term_group.id"), nullable=False, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )
    term_title = db.Column(db.String(255), nullable=False)
    term_body = db.Column(db.Text, nullable=False)
    sort_order = db.Column(db.Integer, default=0)
    is_active = db.Column(db.Boolean, default=True)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    version = db.Column(db.Integer, default=1)

    organization = db.relationship(
        "Organization", backref=db.backref("quotation_terms", lazy="dynamic")
    )

    def __repr__(self):
        return f"<QuotationTerm {self.term_title}>"


class QuotationTermLink(db.Model):
    """Links a specific term (or override) to a quotation"""

    __tablename__ = "quotation_term_link"
    id = db.Column(db.Integer, primary_key=True)
    quotation_id = db.Column(
        db.Integer, db.ForeignKey("quotation.id"), nullable=False, index=True
    )
    term_id = db.Column(
        db.Integer, db.ForeignKey("quotation_term.id"), nullable=True, index=True
    )
    group_id = db.Column(
        db.Integer, db.ForeignKey("quotation_term_group.id"), nullable=True, index=True
    )
    # Override / quotation-specific text
    custom_title = db.Column(db.String(255), nullable=True)
    custom_body = db.Column(db.Text, nullable=True)
    sort_order = db.Column(db.Integer, default=0)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    term = db.relationship("QuotationTerm", backref="term_links")
    group = db.relationship("QuotationTermGroup", backref="term_links")

    def __repr__(self):
        return f"<QuotationTermLink quotation={self.quotation_id} term={self.term_id}>"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# ATTACHMENTS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class QuotationAttachment(db.Model):
    __tablename__ = "quotation_attachment"
    id = db.Column(db.Integer, primary_key=True)
    quotation_id = db.Column(
        db.Integer, db.ForeignKey("quotation.id"), nullable=False, index=True
    )
    filename = db.Column(db.String(255), nullable=False)
    original_name = db.Column(db.String(255), nullable=False)
    file_type = db.Column(db.String(50), nullable=True)
    file_size = db.Column(db.Integer, nullable=True)  # bytes
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True
    )
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    def __repr__(self):
        return f"<QuotationAttachment {self.original_name}>"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SIGNATURE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class QuotationSignature(db.Model):
    __tablename__ = "quotation_signature"
    id = db.Column(db.Integer, primary_key=True)
    quotation_id = db.Column(
        db.Integer, db.ForeignKey("quotation.id"), nullable=False, index=True
    )
    sig_type = db.Column(db.String(10), default="upload")  # 'upload' | 'pad'
    image_path = db.Column(db.String(255), nullable=True)  # for uploaded image
    pad_data = db.Column(db.Text, nullable=True)  # base64 data URL from pad
    label = db.Column(db.String(100), default="Authorised Signatory")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    def __repr__(self):
        return f"<QuotationSignature quotation={self.quotation_id}>"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# TAX SUMMARY
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class QuotationTaxSummary(db.Model):
    __tablename__ = "quotation_tax_summary"
    id = db.Column(db.Integer, primary_key=True)
    quotation_id = db.Column(
        db.Integer, db.ForeignKey("quotation.id"), nullable=False, index=True
    )
    gst_rate = db.Column(db.Float, nullable=False)  # e.g. 18.0
    taxable_amount = db.Column(db.Float, default=0.0)
    sgst_amount = db.Column(db.Float, default=0.0)
    cgst_amount = db.Column(db.Float, default=0.0)
    igst_amount = db.Column(db.Float, default=0.0)
    total_tax = db.Column(db.Float, default=0.0)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)

    def __repr__(self):
        return (
            f"<QuotationTaxSummary quotation={self.quotation_id} rate={self.gst_rate}%>"
        )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# PRODUCTS / CATALOGUE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class ProductCategory(Enum):
    GLASS = "Glass"
    HARDWARE = "Hardware"
    MIRROR = "Mirror"
    ALUMINIUM = "Aluminium"
    ACCESSORIES = "Accessories"
    RAW_MATERIAL = "Raw Material"
    OTHER = "Other"


class ProductStatus(Enum):
    ACTIVE = "Active"
    INACTIVE = "Inactive"
    DISCONTINUED = "Discontinued"


class Product(db.Model):
    __tablename__ = "product"
    id = db.Column(db.Integer, primary_key=True)

    # Identity
    name = db.Column(db.String(200), nullable=False)
    sku = db.Column(db.String(50), nullable=True, index=True)  # Stock Keeping Unit code
    description = db.Column(db.Text, nullable=True)
    image = db.Column(db.String(255), nullable=True)  # Stored image filename

    # Classification
    category = db.Column(
        db.Enum(ProductCategory, values_callable=lambda x: [e.value for e in x]),
        default=ProductCategory.OTHER,
    )
    unit = db.Column(
        db.String(30), nullable=True, default="Sq.Ft"
    )  # Sq.Ft, Pcs, Rft, Kg …
    status = db.Column(
        db.Enum(ProductStatus, values_callable=lambda x: [e.value for e in x]),
        default=ProductStatus.ACTIVE,
        index=True,
    )

    # Pricing
    cost_price = db.Column(db.Float, default=0.0)  # Purchase/cost price
    selling_price = db.Column(db.Float, default=0.0)  # Default selling/rate
    min_price = db.Column(db.Float, nullable=True)  # Floor price (optional)
    gst_rate = db.Column(db.Float, default=18.0)  # GST %
    hsn_code = db.Column(db.String(20), nullable=True)  # HSN/SAC code for GST

    # Stock
    stock_quantity = db.Column(db.Float, default=0.0)
    min_stock_alert = db.Column(db.Float, nullable=True)  # Alert when stock < this

    # Additional info
    notes = db.Column(db.Text, nullable=True)
    tags = db.Column(db.String(255), nullable=True)  # Comma-separated tags

    # Multi-tenant
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    # Audit
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)
    is_deleted = db.Column(db.Boolean, default=False)

    # Relationships
    organization = db.relationship(
        "Organization", backref=db.backref("products", lazy="dynamic")
    )
    creator = db.relationship(
        "Employee", foreign_keys=[created_by], backref="products_created"
    )

    @property
    def category_display(self):
        return self.category.value if self.category else "Other"

    @property
    def status_display(self):
        return self.status.value if self.status else "Active"

    @property
    def margin_percent(self):
        if self.cost_price and self.cost_price > 0:
            return round(
                ((self.selling_price - self.cost_price) / self.cost_price) * 100, 1
            )
        return None

    @property
    def is_low_stock(self):
        if self.min_stock_alert is not None:
            return self.stock_quantity <= self.min_stock_alert
        return False

    def __repr__(self):
        return f"<Product {self.name}>"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CRM DOCUMENT MANAGEMENT (LEADS & PROJECTS)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class CRMDocument(db.Model):
    __tablename__ = "crm_document"
    id = db.Column(db.Integer, primary_key=True)

    # Links to standard entities
    lead_id = db.Column(db.Integer, db.ForeignKey("lead.id"), nullable=True, index=True)
    project_id = db.Column(
        db.Integer, db.ForeignKey("project.id"), nullable=True, index=True
    )
    task_id = db.Column(db.Integer, db.ForeignKey("task.id"), nullable=True, index=True)
    daily_task_id = db.Column(
        db.Integer, db.ForeignKey("daily_task.id"), nullable=True, index=True
    )
    task_activity_id = db.Column(
        db.Integer, db.ForeignKey("task_activity.id"), nullable=True, index=True
    )
    measurement_submission_id = db.Column(
        db.Integer,
        db.ForeignKey("measurement_submission.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # File details
    filename = db.Column(db.String(255), nullable=False)  # Unique stored name
    original_name = db.Column(db.String(255), nullable=False)  # User-uploaded name
    file_type = db.Column(db.String(50), nullable=True)  # Extension or Mime
    file_size = db.Column(db.Integer, nullable=True)  # In bytes

    # Meta
    description = db.Column(db.String(255), nullable=True)
    workflow_category = db.Column(db.String(40), nullable=True, index=True)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)
    uploaded_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False)

    # Tenancy
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    # Relationships
    uploader = db.relationship(
        "Employee", foreign_keys=[uploaded_by], backref="uploaded_docs"
    )
    organization = db.relationship("Organization", backref="crm_documents")
    measurement_submission = db.relationship(
        "MeasurementSubmission",
        foreign_keys=[measurement_submission_id],
        backref=db.backref("documents", order_by="CRMDocument.uploaded_at.asc(), CRMDocument.id.asc()"),
    )

    def __repr__(self):
        return f"<CRMDocument {self.original_name}>"


# --- CONTACT MODULE MODELS ---

class Contact(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    
    first_name = db.Column(db.String(100), nullable=False)
    last_name = db.Column(db.String(100), nullable=True)
    company = db.Column(db.String(100), nullable=True)
    designation = db.Column(db.String(100), nullable=True)
    
    email = db.Column(db.String(120), nullable=True, index=True)
    phone_number = db.Column(db.String(20), nullable=False)
    secondary_phone = db.Column(db.String(20), nullable=True)
    whatsapp_number = db.Column(db.String(20), nullable=True)
    website = db.Column(db.String(255), nullable=True)
    
    address = db.Column(db.String(255), nullable=True)
    city = db.Column(db.String(100), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    country = db.Column(db.String(100), nullable=True)
    pincode = db.Column(db.String(20), nullable=True)
    
    birthday = db.Column(db.Date, nullable=True)
    
    source = db.Column(
        db.Enum(LeadSource, values_callable=lambda x: [e.value for e in x]),
        server_default=db.text("'Other'"),
        default=LeadSource.OTHER,
    )
    status = db.Column(
        db.Enum(ContactStatus, values_callable=lambda x: [e.value for e in x]),
        server_default=db.text("'Contact'"),
        default=ContactStatus.CONTACT,
        index=True,
    )
    tags = db.Column(db.String(255), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    
    # Lead relationship if converted
    lead_id = db.Column(db.Integer, db.ForeignKey("lead.id"), nullable=True, index=True)

    # Multi-tenant field
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # Foreign Keys
    assigned_to = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )
    created_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    updated_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )

    # Relationships
    assignee = db.relationship("Employee", foreign_keys=[assigned_to], backref="assigned_contacts")
    creator = db.relationship("Employee", foreign_keys=[created_by], backref="contacts_created")
    updater = db.relationship("Employee", foreign_keys=[updated_by], backref="contacts_updated")
    organization = db.relationship("Organization", backref=db.backref("contacts", lazy="dynamic"))
    
    converted_lead = db.relationship("Lead", foreign_keys=[lead_id], uselist=False)

    __table_args__ = (
        db.UniqueConstraint("phone_number", "organization_id", name="uq_contact_phone_org"),
    )
    
    @property
    def name(self):
        if self.last_name:
            return f"{self.first_name} {self.last_name}"
        return self.first_name

    @property
    def status_display(self):
        return self.status.value if self.status else "" 

    def __repr__(self):
        return f"<Contact {self.name}>"


class ContactActivity(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    contact_id = db.Column(
        db.Integer, db.ForeignKey("contact.id"), nullable=False, index=True
    )
    activity_type = db.Column(
        db.Enum(ActivityType, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    description = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    created_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )

    contact = db.relationship("Contact", backref=db.backref("activities", cascade="all, delete-orphan"))
    creator = db.relationship("Employee", foreign_keys=[created_by])
    organization = db.relationship("Organization")


class ContactNote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    contact_id = db.Column(db.Integer, db.ForeignKey("contact.id"), nullable=False, index=True)
    note = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)

    contact = db.relationship("Contact", backref=db.backref("notes_list", cascade="all, delete-orphan", order_by="ContactNote.created_at.desc()"))
    author = db.relationship("Employee", foreign_keys=[created_by])


class ContactSystemLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    contact_id = db.Column(db.Integer, db.ForeignKey("contact.id"), nullable=False, index=True)
    event_type = db.Column(db.String(80), nullable=False)
    message = db.Column(db.Text, nullable=False)
    icon = db.Column(db.String(10), default="🔔")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True)

    contact = db.relationship("Contact", backref=db.backref("system_logs", cascade="all, delete-orphan", order_by="ContactSystemLog.created_at.desc()"))
    actor = db.relationship("Employee", foreign_keys=[actor_id])


class ContactDocument(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    contact_id = db.Column(
        db.Integer, db.ForeignKey("contact.id"), nullable=False, index=True
    )
    filename = db.Column(db.String(255), nullable=False)
    original_name = db.Column(db.String(255), nullable=False)
    file_type = db.Column(db.String(50), nullable=True)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=True, index=True
    )
    contact = db.relationship("Contact", backref=db.backref("documents", cascade="all, delete-orphan"))


# ---------------------------------------------------------------------------
# Password Reset Token — Forgot Password Module
# ---------------------------------------------------------------------------

class PasswordResetToken(db.Model):
    """Cryptographically secure, single-use, time-limited reset tokens."""

    __tablename__ = "password_reset_token"

    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    token      = db.Column(db.String(128), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    used       = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship("User", backref=db.backref("reset_tokens", cascade="all, delete-orphan"))

    def is_valid(self):
        """Returns True only if token has not been used and has not expired."""
        return not self.used and datetime.utcnow() < self.expires_at

    def __repr__(self):
        return f"<PasswordResetToken user_id={self.user_id} used={self.used}>"


# ---------------------------------------------------------------------------
# Payment Module — Phase 1
# Architecture is future-ready for invoice_id integration (Phase 2)
# ---------------------------------------------------------------------------

class Payment(db.Model):
    __tablename__ = "payment"

    id                    = db.Column(db.Integer, primary_key=True)
    payment_number        = db.Column(db.String(20), unique=True, nullable=False, index=True)
    customer_name         = db.Column(db.String(120), nullable=False)
    company_name          = db.Column(db.String(120), nullable=True)
    mobile                = db.Column(db.String(20), nullable=False)
    email                 = db.Column(db.String(120), nullable=True)
    amount                = db.Column(db.Numeric(12, 2), nullable=False)
    due_date              = db.Column(db.Date, nullable=False)
    priority              = db.Column(
        db.Enum(PaymentPriority, values_callable=lambda x: [e.value for e in x]),
        default=PaymentPriority.MEDIUM,
        server_default=db.text("'Medium'"),
    )
    status                = db.Column(
        db.Enum(PaymentStatus, values_callable=lambda x: [e.value for e in x]),
        default=PaymentStatus.PENDING,
        server_default=db.text("'Pending'"),
        index=True,
    )
    notes                 = db.Column(db.Text, nullable=True)

    # Received payment details (filled when marked as received)
    payment_mode          = db.Column(
        db.Enum(PaymentMode, values_callable=lambda x: [e.value for e in x]),
        nullable=True,
    )
    transaction_reference = db.Column(db.String(100), nullable=True)
    received_date         = db.Column(db.Date, nullable=True)
    received_remarks      = db.Column(db.Text, nullable=True)

    # FK: Future invoice integration (Phase 2)
    invoice_id            = db.Column(db.Integer, nullable=True)  # Will become FK to Invoice

    # Multi-tenant
    organization_id       = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    # Assigned employee
    assigned_to           = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )
    # Received by employee
    received_by           = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True
    )
    # Created by user
    created_by            = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=True
    )

    created_at            = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at            = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    is_deleted            = db.Column(db.Boolean, default=False)
    deleted_at            = db.Column(db.DateTime, nullable=True)
    deleted_by            = db.Column(db.Integer, nullable=True)

    # Relationships
    assigned_employee     = db.relationship("Employee", foreign_keys=[assigned_to], backref="assigned_payments")
    received_employee     = db.relationship("Employee", foreign_keys=[received_by], backref="received_payments")
    creator               = db.relationship("User", foreign_keys=[created_by], backref="created_payments")
    remarks               = db.relationship(
        "PaymentRemark",
        primaryjoin="and_(Payment.id==PaymentRemark.payment_id, PaymentRemark.is_deleted.isnot(True))",
        back_populates="payment",
        cascade="save-update, merge",
        order_by="PaymentRemark.created_at.desc()"
    )
    documents             = db.relationship(
        "PaymentDocument",
        primaryjoin="and_(Payment.id==PaymentDocument.payment_id, PaymentDocument.is_deleted.isnot(True))",
        back_populates="payment",
        cascade="save-update, merge",
        order_by="PaymentDocument.uploaded_at.desc()"
    )

    def __repr__(self):
        return f"<Payment {self.payment_number} - {self.customer_name} - {self.status}>"


class PaymentRemark(db.Model):
    __tablename__ = "payment_remark"

    id          = db.Column(db.Integer, primary_key=True)
    payment_id  = db.Column(
        db.Integer, db.ForeignKey("payment.id"), nullable=False, index=True
    )
    remark      = db.Column(db.Text, nullable=False)
    created_by  = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at  = db.Column(db.DateTime, default=datetime.utcnow)
    is_deleted  = db.Column(db.Boolean, default=False, server_default=db.text("0"), nullable=False)
    deleted_at  = db.Column(db.DateTime, nullable=True)

    # Future: next_followup_date = db.Column(db.Date, nullable=True)

    payment     = db.relationship("Payment", back_populates="remarks")
    creator     = db.relationship("User", foreign_keys=[created_by], backref="payment_remarks")

    def __repr__(self):
        return f"<PaymentRemark payment_id={self.payment_id}>"


class PaymentDocument(db.Model):
    __tablename__ = "payment_document"

    id              = db.Column(db.Integer, primary_key=True)
    payment_id      = db.Column(db.Integer, db.ForeignKey("payment.id"), nullable=False, index=True)
    filename        = db.Column(db.String(255), nullable=False)
    original_name   = db.Column(db.String(255), nullable=False)
    file_type       = db.Column(db.String(50), nullable=True)
    uploaded_at     = db.Column(db.DateTime, default=datetime.utcnow)
    uploaded_by     = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    is_deleted      = db.Column(db.Boolean, default=False, server_default=db.text("0"), nullable=False)
    deleted_at      = db.Column(db.DateTime, nullable=True)

    payment         = db.relationship("Payment", back_populates="documents")
    uploader        = db.relationship("User", foreign_keys=[uploaded_by], backref="uploaded_payment_docs")

    def __repr__(self):
        return f"<PaymentDocument {self.original_name} for Payment {self.payment_id}>"


# ===========================================================================
# CALL LOGGER MODULE — NEW
# ===========================================================================

class CallType(Enum):
    RECEIVED = "received"
    MISSED   = "missed"
    OUTGOING = "outgoing"


class CallFollowUpStatus(Enum):
    PENDING      = "Pending"
    COMPLETED    = "Completed"
    NOT_REQUIRED = "Not Required"


class DeviceStatus(Enum):
    ACTIVE  = "active"
    REVOKED = "revoked"
    INACTIVE = "inactive"


class CallDevice(db.Model):
    """
    Registered Android phone that is authorised to send call logs.
    The credential is stored only as a SHA-256 hash — the raw token is
    shown to the admin exactly once at registration and never stored again.
    """
    __tablename__ = "call_device"

    id              = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True)
    device_name     = db.Column(db.String(120), nullable=False)
    employee_id     = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True)

    # SHA-256 hash of the raw Bearer token
    credential_hash  = db.Column(db.String(64), nullable=False, unique=True)

    # Optional metadata sent by the Android app
    device_identifier    = db.Column(db.String(200), nullable=True)   # Android ANDROID_ID or similar
    subscription_identifier = db.Column(db.String(200), nullable=True)  # SIM subscription ID

    status     = db.Column(
        db.Enum(DeviceStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=DeviceStatus.ACTIVE,
        index=True,
    )
    last_seen  = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    revoked_at = db.Column(db.DateTime, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # Relationships
    organization = db.relationship("Organization", backref=db.backref("call_devices", lazy="dynamic"))
    employee     = db.relationship("Employee", foreign_keys=[employee_id], backref=db.backref("call_devices", lazy="dynamic"))
    creator      = db.relationship("Employee", foreign_keys=[created_by])
    call_logs    = db.relationship("CallLog", back_populates="device", lazy="dynamic")

    @property
    def is_active(self):
        return self.status == DeviceStatus.ACTIVE

    @property
    def last_seen_display(self):
        if not self.last_seen:
            return "Never"
        delta = datetime.utcnow() - self.last_seen
        if delta.total_seconds() < 60:
            return "Just now"
        if delta.total_seconds() < 3600:
            return f"{int(delta.total_seconds() // 60)} min ago"
        if delta.total_seconds() < 86400:
            return f"{int(delta.total_seconds() // 3600)} hr ago"
        return f"{delta.days} days ago"

    def __repr__(self):
        return f"<CallDevice {self.device_name} status={self.status.value}>"


class CallLog(db.Model):
    """
    A single phone call event received from an authorised Android device.
    """
    __tablename__ = "call_log"

    id              = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True)
    device_id       = db.Column(db.Integer, db.ForeignKey("call_device.id"), nullable=False, index=True)
    employee_id     = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=False, index=True)

    # Caller info
    caller_number        = db.Column(db.String(30), nullable=False, index=True)
    caller_name_snapshot = db.Column(db.String(150), nullable=True)   # name at the time of the call

    # Linked CRM records (nullable — unknown caller has neither)
    lead_id    = db.Column(db.Integer, db.ForeignKey("lead.id"), nullable=True, index=True)
    contact_id = db.Column(db.Integer, db.ForeignKey("contact.id"), nullable=True, index=True)

    # Call metadata
    call_type = db.Column(
        db.Enum(CallType, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        index=True,
    )
    call_status       = db.Column(db.String(50), nullable=True)   # raw string from Android
    started_at        = db.Column(db.DateTime, nullable=False, index=True)
    ended_at          = db.Column(db.DateTime, nullable=True)
    duration          = db.Column(db.Integer, nullable=True)       # seconds
    subscription_id   = db.Column(db.String(100), nullable=True)   # SIM slot identifier

    # Idempotency key supplied by Android app
    client_event_id   = db.Column(db.String(200), nullable=True, unique=True, index=True)

    # Follow-up tracking
    follow_up_status = db.Column(
        db.Enum(CallFollowUpStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=CallFollowUpStatus.NOT_REQUIRED,
        index=True,
    )
    follow_up_notes = db.Column(db.Text, nullable=True)

    # Audit
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    device   = db.relationship("CallDevice", back_populates="call_logs")
    employee = db.relationship("Employee", foreign_keys=[employee_id], backref=db.backref("call_logs", lazy="dynamic"))
    lead     = db.relationship("Lead", foreign_keys=[lead_id], backref=db.backref("call_logs", lazy="dynamic"))
    contact  = db.relationship("Contact", foreign_keys=[contact_id], backref=db.backref("call_logs", lazy="dynamic"))

    __table_args__ = (
        db.Index("ix_call_log_org_started", "organization_id", "started_at"),
        db.Index("ix_call_log_employee_type", "employee_id", "call_type"),
    )

    @property
    def duration_display(self):
        if not self.duration:
            return "—"
        mins, secs = divmod(self.duration, 60)
        return f"{mins:02d}:{secs:02d}"

    @property
    def contact_name(self):
        if self.caller_name_snapshot:
            return self.caller_name_snapshot
        if self.lead:
            return self.lead.name
        if self.contact:
            return self.contact.name
        return "Unknown Caller"

    def __repr__(self):
        return f"<CallLog {self.call_type.value} from {self.caller_number} at {self.started_at}>"



# ===========================================================================
# SAAS BILLING MODELS
# ===========================================================================

class SaaSSubscription(db.Model):
    """Tracks SaaS subscription for each organization (PhonePe AutoPay / Razorpay)."""
    __tablename__ = "saas_subscription"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, unique=True, index=True
    )
    plan_id = db.Column(db.Integer, db.ForeignKey("plan.id"), nullable=False)
    payment_provider = db.Column(
        db.String(50), nullable=False, default="phonepe",
        server_default=db.text("'phonepe'"), index=True
    )
    # Provider-independent subscription and mandate IDs
    provider_subscription_id = db.Column(db.String(100), nullable=True, unique=True, index=True)
    provider_order_id = db.Column(db.String(100), nullable=True, index=True)
    provider_transaction_id = db.Column(db.String(100), nullable=True, index=True)
    provider_customer_reference = db.Column(db.String(100), nullable=True, index=True)
    mandate_reference = db.Column(db.String(100), nullable=True, index=True)
    amount_paise = db.Column(db.BigInteger, nullable=False, default=0, server_default=db.text("0"))
    currency = db.Column(db.String(10), nullable=False, default="INR", server_default=db.text("'INR'"))

    # Legacy fields preserved for backward compatibility
    razorpay_subscription_id = db.Column(db.String(100), nullable=True, unique=True, index=True)
    razorpay_plan_id = db.Column(db.String(100), nullable=True)

    status = db.Column(
        db.Enum(SaaSSubscriptionStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=False, default=SaaSSubscriptionStatus.PENDING,
        server_default=db.text("'pending'"), index=True,
    )
    billing_cycle = db.Column(
        db.Enum(SaaSBillingCycle, values_callable=lambda x: [e.value for e in x]),
        nullable=False, default=SaaSBillingCycle.MONTHLY,
    )
    current_period_start = db.Column(db.DateTime, nullable=True)
    current_period_end   = db.Column(db.DateTime, nullable=True)
    next_billing_at      = db.Column(db.DateTime, nullable=True, index=True)
    cancelled_at         = db.Column(db.DateTime, nullable=True)
    cancellation_reason  = db.Column(db.String(255), nullable=True)
    cancel_at_period_end = db.Column(db.Boolean, nullable=False, default=False)
    grace_period_end     = db.Column(db.DateTime, nullable=True)
    last_webhook_event_id = db.Column(db.String(100), nullable=True)
    # PhonePe AutoPay V2 extensions
    active_mandate_id = db.Column(
        db.Integer, db.ForeignKey("saas_mandate.id", ondelete="RESTRICT"), nullable=True
    )
    claim_token = db.Column(db.String(64), nullable=True)
    claim_expires_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint("id", "organization_id", name="uq_saas_sub_id_org"),
        db.Index("ix_saas_sub_claim", "claim_token", "claim_expires_at"),
    )

    organization = db.relationship("Organization", backref=db.backref("saas_subscription", uselist=False))
    plan = db.relationship("Plan", backref="saas_subscriptions")
    transactions = db.relationship(
        "SaaSTransaction", back_populates="subscription",
        cascade="all, delete-orphan"
    )
    active_mandate = db.relationship("SaaSMandate", foreign_keys=[active_mandate_id], post_update=True)

    @property
    def subscription_id(self):
        """Unified subscription identifier across providers."""
        if self.active_mandate and self.active_mandate.merchant_subscription_id:
            return self.active_mandate.merchant_subscription_id
        return self.provider_subscription_id or self.razorpay_subscription_id

    @property
    def amount_inr(self):
        return round(self.amount_paise / 100, 2)

    def __repr__(self):
        return f"<SaaSSubscription org={self.organization_id} provider={self.payment_provider} status={self.status.value}>"


class SaaSTransaction(db.Model):
    """Records every SaaS payment transaction (PhonePe / Razorpay)."""
    __tablename__ = "saas_transaction"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )
    subscription_id = db.Column(
        db.Integer, db.ForeignKey("saas_subscription.id"), nullable=True, index=True
    )
    payment_provider = db.Column(
        db.String(50), nullable=False, default="phonepe",
        server_default=db.text("'phonepe'"), index=True
    )
    # Provider-independent transaction and order IDs
    provider_payment_id      = db.Column(db.String(100), nullable=True, unique=True, index=True)
    provider_order_id        = db.Column(db.String(100), nullable=True, index=True)
    provider_transaction_id  = db.Column(db.String(100), nullable=True, index=True)
    provider_subscription_id = db.Column(db.String(100), nullable=True, index=True)

    # Legacy fields preserved for backward compatibility
    razorpay_payment_id      = db.Column(db.String(100), nullable=True, unique=True, index=True)
    razorpay_invoice_id      = db.Column(db.String(100), nullable=True, index=True)
    razorpay_subscription_id = db.Column(db.String(100), nullable=True, index=True)
    razorpay_event_id        = db.Column(db.String(100), nullable=True, unique=True, index=True)
    amount_paise = db.Column(db.BigInteger, nullable=False, default=0)
    currency     = db.Column(db.String(10), nullable=False, default="INR")
    status = db.Column(
        db.Enum(SaaSTransactionStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=False, default=SaaSTransactionStatus.PENDING,
        server_default=db.text("'pending'"), index=True,
    )
    payment_method  = db.Column(db.String(50), nullable=True)
    failure_reason  = db.Column(db.Text, nullable=True)
    billing_period_start = db.Column(db.DateTime, nullable=True)
    billing_period_end   = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # PhonePe AutoPay V2 linkages
    mandate_id = db.Column(
        db.Integer, db.ForeignKey("saas_mandate.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    redemption_attempt_id = db.Column(
        db.Integer, db.ForeignKey("saas_redemption_attempt.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    organization = db.relationship("Organization", backref="saas_transactions")
    subscription = db.relationship("SaaSSubscription", back_populates="transactions")
    mandate = db.relationship("SaaSMandate", back_populates="transactions")
    redemption_attempt = db.relationship("SaaSRedemptionAttempt", back_populates="transactions")

    @property
    def amount_inr(self):
        return round(self.amount_paise / 100, 2)

    @property
    def payment_id(self):
        """Unified payment/transaction identifier across providers."""
        return self.provider_payment_id or self.razorpay_payment_id

    def __repr__(self):
        return f"<SaaSTransaction id={self.id} payment={self.payment_id} provider={self.payment_provider} status={self.status.value}>"


class SaaSWebhookEvent(db.Model):
    """
    Idempotency and distributed execution log for processed webhook events (PhonePe / Razorpay).
    Enforces provider-scoped event uniqueness: (payment_provider, event_id).
    Maintains explicit processing state machine: RECEIVED, PROCESSING, PROCESSED, UNRESOLVED, FAILED.
    Supports atomic worker claiming via owner_token and owner_expires_at fencing.
    """
    __tablename__ = "saas_webhook_event"
    __table_args__ = (
        db.UniqueConstraint("payment_provider", "event_id", name="uq_saas_webhook_provider_event"),
    )

    id           = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    payment_provider = db.Column(db.String(50), nullable=False, default="phonepe", server_default=db.text("'phonepe'"))
    event_id     = db.Column(db.String(100), nullable=False, index=True)
    event_type   = db.Column(db.String(100), nullable=False)
    status       = db.Column(
        db.String(30), nullable=False, default=WebhookEventStatus.RECEIVED.value,
        server_default=db.text("'RECEIVED'"), index=True
    )
    owner_token  = db.Column(db.String(64), nullable=True, index=True)
    owner_expires_at = db.Column(db.DateTime, nullable=True, index=True)
    error_message = db.Column(db.Text, nullable=True)
    processed_at = db.Column(db.DateTime, default=datetime.utcnow)
    payload_summary = db.Column(db.Text, nullable=True)

    organization = db.relationship("Organization", backref="saas_webhook_events")

    @validates("status")
    def validate_status(self, key, value):
        if hasattr(value, "value"):
            return value.value
        return str(value)

    def __repr__(self):
        return f"<SaaSWebhookEvent {self.payment_provider}:{self.event_id} type={self.event_type} status={self.status}>"


# ===========================================================================
# PHONEPE AUTOPAY V2 MODELS
# ===========================================================================

class SaaSMandate(db.Model):
    """
    SaaSMandate — Single Source of Truth (SSOT) for Banking / Gateway Mandate State.
    Enforces tenant isolation via composite unique constraints and RESTRICT foreign keys.
    """
    __tablename__ = "saas_mandate"
    __table_args__ = (
        db.UniqueConstraint("id", "organization_id", name="uq_saas_mandate_id_org"),
        db.UniqueConstraint("organization_id", "merchant_subscription_id", name="uq_saas_mandate_merchant_sub"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    subscription_id = db.Column(
        db.Integer, db.ForeignKey("saas_subscription.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    payment_provider = db.Column(
        db.String(50), nullable=False, default="phonepe_v2", server_default=db.text("'phonepe_v2'")
    )
    merchant_subscription_id = db.Column(db.String(100), nullable=False)
    provider_subscription_id = db.Column(db.String(100), nullable=True)
    mandate_reference = db.Column(db.String(100), nullable=True)
    mandate_status = db.Column(
        db.String(50), nullable=False, default=MandateStatus.INITIATED.value,
        server_default=db.text("'INITIATED'"), index=True
    )
    auth_workflow_type = db.Column(
        db.String(50), nullable=False, default="TRANSACTION", server_default=db.text("'TRANSACTION'")
    )
    amount_type = db.Column(
        db.String(20), nullable=False, default="VARIABLE", server_default=db.text("'VARIABLE'")
    )
    max_amount_paise = db.Column(db.BigInteger, nullable=False)
    frequency = db.Column(db.String(20), nullable=False)
    # auto_debit: SSOT for mandate debit mode (gateway-managed vs merchant-initiated)
    auto_debit = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text("0"))
    start_date = db.Column(db.DateTime, nullable=True)
    end_date = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    organization = db.relationship("Organization", backref="saas_mandates")
    subscription = db.relationship("SaaSSubscription", backref="mandates", foreign_keys=[subscription_id])
    pre_debit_notifications = db.relationship("SaaSPreDebitNotification", back_populates="mandate")
    transactions = db.relationship("SaaSTransaction", back_populates="mandate")

    @validates("mandate_status")
    def validate_mandate_status(self, key, value):
        if hasattr(value, "value"):
            return value.value
        return str(value)

    @property
    def max_amount_inr(self):
        return round(self.max_amount_paise / 100, 2)

    def __repr__(self):
        return f"<SaaSMandate id={self.id} org={self.organization_id} msub={self.merchant_subscription_id} status={self.mandate_status}>"


class SaaSPreDebitNotification(db.Model):
    """
    SaaSPreDebitNotification — RBI-mandated 24-48h pre-debit notification lifecycle.
    
    CRITICAL CONTRACT: auto_debit_snapshot is IMMUTABLE at creation. It records an
    immutable historical snapshot of mandate.auto_debit at the exact moment the notification
    was dispatched to PhonePe. It must never be mutated after creation.
    """
    __tablename__ = "saas_pre_debit_notification"
    __table_args__ = (
        db.UniqueConstraint("id", "organization_id", name="uq_saas_pdn_id_org"),
        db.UniqueConstraint("organization_id", "merchant_order_id", name="uq_saas_pdn_order"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    subscription_id = db.Column(
        db.Integer, db.ForeignKey("saas_subscription.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    mandate_id = db.Column(
        db.Integer, db.ForeignKey("saas_mandate.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    merchant_order_id = db.Column(db.String(100), nullable=False)
    phonepe_order_id = db.Column(db.String(100), nullable=True)
    amount_paise = db.Column(db.BigInteger, nullable=False)
    # auto_debit_snapshot: IMMUTABLE historical snapshot at notification dispatch. Never update.
    auto_debit_snapshot = db.Column(db.Boolean, nullable=False, default=False, server_default=db.text("0"))
    valid_after_at = db.Column(db.DateTime, nullable=True)
    valid_upto_at = db.Column(db.DateTime, nullable=True)
    notified_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(
        db.String(50), nullable=False, default=PreDebitNotificationStatus.INITIATED.value,
        server_default=db.text("'INITIATED'"), index=True
    )
    billing_period_key = db.Column(db.String(64), nullable=True)
    error_code = db.Column(db.String(100), nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    raw_response_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    organization = db.relationship("Organization", backref="saas_pre_debit_notifications")
    subscription = db.relationship("SaaSSubscription", backref="pre_debit_notifications")
    mandate = db.relationship("SaaSMandate", back_populates="pre_debit_notifications")
    redemption_attempts = db.relationship("SaaSRedemptionAttempt", back_populates="notification")

    @validates("status")
    def validate_status(self, key, value):
        if hasattr(value, "value"):
            return value.value
        return str(value)

    @property
    def amount_inr(self):
        return round(self.amount_paise / 100, 2)

    def __repr__(self):
        return f"<SaaSPreDebitNotification id={self.id} org={self.organization_id} order={self.merchant_order_id} status={self.status}>"


class SaaSRedemptionAttempt(db.Model):
    """
    SaaSRedemptionAttempt — Tracks explicit recurring debit execution attempts
    and status reconciliation under PhonePe AutoPay V2.
    """
    __tablename__ = "saas_redemption_attempt"
    __table_args__ = (
        db.UniqueConstraint("id", "organization_id", name="uq_saas_redemption_id_org"),
        db.UniqueConstraint("organization_id", "merchant_order_id", "attempt_number", name="uq_saas_redemption_attempt"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    subscription_id = db.Column(
        db.Integer, db.ForeignKey("saas_subscription.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    notification_id = db.Column(
        db.Integer, db.ForeignKey("saas_pre_debit_notification.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    merchant_order_id = db.Column(db.String(100), nullable=False)
    phonepe_transaction_id = db.Column(db.String(100), nullable=True)
    amount_paise = db.Column(db.BigInteger, nullable=False)
    status = db.Column(
        db.String(50), nullable=False, default=RedemptionAttemptStatus.INITIATED.value,
        server_default=db.text("'INITIATED'"), index=True
    )
    attempt_number = db.Column(db.Integer, nullable=False, default=1, server_default=db.text("1"))
    failure_reason = db.Column(db.Text, nullable=True)
    billing_period_key = db.Column(db.String(64), nullable=True)
    raw_response_json = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    organization = db.relationship("Organization", backref="saas_redemption_attempts")
    subscription = db.relationship("SaaSSubscription", backref="redemption_attempts")
    notification = db.relationship("SaaSPreDebitNotification", back_populates="redemption_attempts")
    transactions = db.relationship("SaaSTransaction", back_populates="redemption_attempt")

    @validates("status")
    def validate_status(self, key, value):
        if hasattr(value, "value"):
            return value.value
        return str(value)

    @property
    def amount_inr(self):
        return round(self.amount_paise / 100, 2)

    def __repr__(self):
        return f"<SaaSRedemptionAttempt id={self.id} org={self.organization_id} order={self.merchant_order_id} attempt={self.attempt_number} status={self.status}>"


class SaaSBillingPeriodReservation(db.Model):
    """
    SaaSBillingPeriodReservation - Durable database-level idempotency reservation
    for subscription billing periods. Prevents concurrent and sequential duplicate
    debits within the same billing period across all workers and order IDs.
    """
    __tablename__ = "saas_billing_period_reservation"
    __table_args__ = (
        db.UniqueConstraint(
            "organization_id", "subscription_id", "billing_period_key",
            name="uq_bpr_org_sub_period"
        ),
        db.UniqueConstraint("id", "organization_id", name="uq_bpr_id_org"),
        db.ForeignKeyConstraint(
            ["subscription_id", "organization_id"],
            ["saas_subscription.id", "saas_subscription.organization_id"],
            name="fk_bpr_sub_org",
            ondelete="RESTRICT",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    subscription_id = db.Column(db.Integer, nullable=False, index=True)
    billing_period_key = db.Column(db.String(64), nullable=False, index=True)
    merchant_order_id = db.Column(db.String(100), nullable=False, index=True)
    status = db.Column(
        db.String(50), nullable=False, default=BillingPeriodReservationStatus.RESERVED.value,
        server_default=db.text("'RESERVED'"), index=True
    )
    # Execution ownership fields to prevent concurrent debits for the same order
    owner_token = db.Column(db.String(64), nullable=True, index=True)
    owner_expires_at = db.Column(db.DateTime, nullable=True, index=True)
    redemption_initiated_at = db.Column(db.DateTime, nullable=True, index=True)
    gateway_state = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    organization = db.relationship("Organization")
    subscription = db.relationship("SaaSSubscription", overlaps="organization")

    @validates("status")
    def validate_status(self, key, value):
        if hasattr(value, "value"):
            return value.value
        return str(value)

    def __repr__(self):
        return f"<SaaSBillingPeriodReservation id={self.id} org={self.organization_id} sub={self.subscription_id} key={self.billing_period_key} order={self.merchant_order_id} status={self.status}>"


# ─────────────────────────────────────────────────────────────────────────────
# Phase 2: Internal Employee Messaging — Persistent DB-backed models
# ─────────────────────────────────────────────────────────────────────────────

class Conversation(db.Model):
    """
    A private direct-message conversation between two employees in the same org.

    Design decisions:
    - Scoped to organization_id to enforce tenant isolation.
    - conversation_type reserved for future group chats (currently always 'direct').
    - last_message_at is denormalised and updated on each new message for
      efficient sidebar sorting without an aggregate query.
    - The uniqueness of the two-participant pair is enforced by a unique
      constraint on ConversationMember (handled with get_or_create logic in
      the API with ON DUPLICATE KEY / exception handling for concurrency safety).
    """
    __tablename__ = "msg_conversation"

    id              = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organization.id"),
                                nullable=False, index=True)
    conversation_type = db.Column(db.String(20), nullable=False, default="direct",
                                  server_default="direct")
    created_at      = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at      = db.Column(db.DateTime, default=datetime.utcnow,
                                onupdate=datetime.utcnow)
    last_message_at = db.Column(db.DateTime, nullable=True, index=True)

    organization = db.relationship("Organization",
                                   backref=db.backref("msg_conversations", lazy="dynamic"))
    members      = db.relationship("ConversationMember", back_populates="conversation",
                                   cascade="all, delete-orphan")
    messages     = db.relationship("Message", back_populates="conversation",
                                   lazy="dynamic", cascade="all, delete-orphan")

    __table_args__ = (
        db.Index("ix_msg_conv_org_last", "organization_id", "last_message_at"),
    )

    def __repr__(self):
        return f"<Conversation id={self.id} org={self.organization_id}>"


class ConversationMember(db.Model):
    """
    Tracks participants in a conversation and their last-read state.

    - One row per (conversation, employee) pair.
    - last_read_at: the timestamp up to which this member has read messages.
      Used to compute per-member unread counts.
    - UniqueConstraint on (conversation_id, employee_id) prevents duplicate
      membership rows.
    """
    __tablename__ = "msg_conversation_member"

    id              = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("msg_conversation.id"),
                                nullable=False, index=True)
    employee_id     = db.Column(db.Integer, db.ForeignKey("employee.id"),
                                nullable=False, index=True)
    joined_at       = db.Column(db.DateTime, default=datetime.utcnow)
    # last_read_at: nullable — NULL means user has never explicitly read this chat
    last_read_at    = db.Column(db.DateTime, nullable=True)
    # last_delivered_at: nullable — timestamp when user polled or loaded messages
    last_delivered_at = db.Column(db.DateTime, nullable=True)

    conversation = db.relationship("Conversation", back_populates="members")
    employee     = db.relationship("Employee",
                                   backref=db.backref("msg_memberships", lazy="dynamic"))

    __table_args__ = (
        db.UniqueConstraint("conversation_id", "employee_id",
                            name="uq_msg_conv_member"),
        db.Index("ix_msg_conv_member_emp", "employee_id", "conversation_id"),
    )

    def __repr__(self):
        return f"<ConversationMember conv={self.conversation_id} emp={self.employee_id}>"


class Message(db.Model):
    """
    A single persisted message in a conversation.

    Security notes:
    - sender_employee_id is derived server-side from current_user.employee.id;
      clients cannot supply it.
    - body is stored as plain text; rendering is done with textContent (not innerHTML)
      in the frontend, and Jinja2 templates escape it by default.
    - Indexes on (conversation_id, created_at) for efficient paginated history queries.
    """
    __tablename__ = "msg_message"

    id                 = db.Column(db.Integer, primary_key=True)
    conversation_id    = db.Column(db.Integer, db.ForeignKey("msg_conversation.id"),
                                   nullable=False, index=True)
    sender_employee_id = db.Column(db.Integer, db.ForeignKey("employee.id"),
                                   nullable=False, index=True)
    body               = db.Column(db.Text, nullable=False)
    created_at         = db.Column(db.DateTime, default=datetime.utcnow)
    # updated_at reserved for future message-edit support
    updated_at         = db.Column(db.DateTime, nullable=True)
    attachment_url     = db.Column(db.String(500), nullable=True)
    attachment_name    = db.Column(db.String(255), nullable=True)
    attachment_type    = db.Column(db.String(100), nullable=True)
    attachment_size    = db.Column(db.Integer, nullable=True)

    conversation = db.relationship("Conversation", back_populates="messages")
    sender       = db.relationship("Employee",
                                   foreign_keys=[sender_employee_id],
                                   backref=db.backref("sent_messages", lazy="dynamic"))

    __table_args__ = (
        # Primary query pattern: messages for a conversation in chronological order
        db.Index("ix_msg_message_conv_created", "conversation_id", "created_at"),
    )

    def to_dict(self, current_employee_id=None, recipient_member=None):
        """Minimal safe serialisation for API responses with tick status (sent, delivered, read)."""
        is_self = (self.sender_employee_id == current_employee_id)
        status = "sent"
        if is_self and recipient_member:
            if recipient_member.last_read_at and recipient_member.last_read_at >= self.created_at:
                status = "read"
            elif recipient_member.last_delivered_at and recipient_member.last_delivered_at >= self.created_at:
                status = "delivered"
            else:
                status = "sent"

        attachment = None
        if self.attachment_url:
            is_img = bool(self.attachment_type and self.attachment_type.startswith("image/"))
            attachment = {
                "url": self.attachment_url,
                "name": self.attachment_name or "attachment",
                "type": self.attachment_type or "",
                "size": self.attachment_size or 0,
                "is_image": is_img,
            }

        return {
            "id":              self.id,
            "from":            "self" if is_self else "other",
            "sender_id":       self.sender_employee_id,
            "text":            self.body,          # plain text — never HTML
            "ts":              self.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status":          status,
            "attachment":      attachment,
            "attachment_url":  self.attachment_url,
            "attachment_name": self.attachment_name,
            "attachment_type": self.attachment_type,
            "attachment_size": self.attachment_size,
        }

    def __repr__(self):
        return f"<Message id={self.id} conv={self.conversation_id}>"


# ---------------------------------------------------------------------------
# Organisation Customer Module  (CRM entity — NOT the SaaS tenant org)
# ---------------------------------------------------------------------------

class OrgCustomer(db.Model):
    """A business/organisation that is a customer of GlassEntials."""
    __tablename__ = "org_customer"

    id = db.Column(db.Integer, primary_key=True)

    # Code — auto-generated, human-readable, e.g. ORG-00042
    code = db.Column(db.String(20), nullable=True, index=True)

    # Identity
    name = db.Column(db.String(150), nullable=False, index=True)
    legal_name = db.Column(db.String(200), nullable=True)
    org_type = db.Column(
        db.Enum(OrgCustomerType, values_callable=lambda x: [e.value for e in x]),
        nullable=True,
    )
    website = db.Column(db.String(255), nullable=True)
    industry = db.Column(db.String(100), nullable=True)

    # Compliance
    gstin = db.Column(db.String(15), nullable=True, index=True)
    pan = db.Column(db.String(10), nullable=True)

    # Address
    address = db.Column(db.String(300), nullable=True)
    city = db.Column(db.String(100), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    pincode = db.Column(db.String(10), nullable=True)
    country = db.Column(db.String(100), nullable=True, default="India")

    # Primary contact (denormalised for quick display)
    primary_phone = db.Column(db.String(20), nullable=True)
    primary_email = db.Column(db.String(120), nullable=True)

    # Coverage
    coverage_type = db.Column(
        db.Enum(OrgCustomerCoverageType, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=OrgCustomerCoverageType.PAN_INDIA,
        index=True,
    )

    # Status & notes
    status = db.Column(
        db.Enum(OrgCustomerStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=OrgCustomerStatus.ACTIVE,
        index=True,
    )
    notes = db.Column(db.Text, nullable=True)

    # Multi-tenant
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    # Audit
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    is_deleted = db.Column(db.Boolean, default=False, index=True)
    deleted_at = db.Column(db.DateTime, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # Relationships
    tenant_org = db.relationship(
        "Organization",
        foreign_keys=[organization_id],
        backref=db.backref("org_customers", lazy="dynamic"),
    )
    creator = db.relationship("Employee", foreign_keys=[created_by], backref="org_customers_created")
    updater = db.relationship("Employee", foreign_keys=[updated_by], backref="org_customers_updated")
    members = db.relationship(
        "OrgCustomerMember",
        backref="org_customer",
        lazy="dynamic",
        cascade="all, delete-orphan",
        foreign_keys="OrgCustomerMember.org_customer_id",
    )
    cities = db.relationship(
        "OrgCustomerCity",
        backref="org_customer",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        db.Index("ix_org_customer_org_name", "organization_id", "name"),
    )

    @property
    def status_display(self):
        return self.status.value if self.status else ""

    @property
    def coverage_display(self):
        return self.coverage_type.value if self.coverage_type else ""

    @property
    def org_type_display(self):
        return self.org_type.value if self.org_type else ""

    @property
    def primary_contact(self):
        """Return the primary member, or first active member."""
        m = self.members.filter_by(is_primary=True, is_active=True, is_deleted=False).first()
        if not m:
            m = self.members.filter_by(is_active=True, is_deleted=False).first()
        return m

    @property
    def member_count(self):
        return self.members.filter_by(is_active=True, is_deleted=False).count()

    @property
    def project_count(self):
        return self.projects.filter_by(is_deleted=False).count()

    @property
    def primary_member(self):
        return self.primary_contact

    @property
    def active_members_count(self):
        return self.member_count

    @property
    def projects_count(self):
        return self.project_count

    @property
    def city_names(self):
        return [c.city for c in self.cities]

    @property
    def phone(self):
        return self.primary_phone

    @property
    def email(self):
        return self.primary_email

    @property
    def address_line1(self):
        return self.address

    @property
    def address_line2(self):
        return ""

    def __repr__(self):
        return f"<OrgCustomer {self.name}>"


class OrgCustomerCity(db.Model):
    """Normalised city coverage for an OrgCustomer (Selected Cities mode)."""
    __tablename__ = "org_customer_city"

    id = db.Column(db.Integer, primary_key=True)
    org_customer_id = db.Column(
        db.Integer, db.ForeignKey("org_customer.id"), nullable=False, index=True
    )
    city = db.Column(db.String(100), nullable=False)
    state = db.Column(db.String(100), nullable=True)

    __table_args__ = (
        db.UniqueConstraint("org_customer_id", "city", name="uq_org_customer_city"),
    )

    def __repr__(self):
        return f"<OrgCustomerCity {self.city} for OrgCustomer {self.org_customer_id}>"


class OrgCustomerMember(db.Model):
    """A contact / decision-maker inside an OrgCustomer."""
    __tablename__ = "org_customer_member"

    id = db.Column(db.Integer, primary_key=True)
    org_customer_id = db.Column(
        db.Integer, db.ForeignKey("org_customer.id"), nullable=False, index=True
    )

    # Identity
    name = db.Column(db.String(100), nullable=False)
    mobile = db.Column(db.String(20), nullable=True)
    email = db.Column(db.String(120), nullable=True)
    designation = db.Column(db.String(100), nullable=True)
    department = db.Column(db.String(100), nullable=True)
    role = db.Column(
        db.Enum(OrgCustomerMemberRole, values_callable=lambda x: [e.value for e in x]),
        nullable=True,
    )
    notes = db.Column(db.Text, nullable=True)

    # Flags
    is_primary = db.Column(db.Boolean, default=False, index=True)
    is_active = db.Column(db.Boolean, default=True, index=True)
    is_deleted = db.Column(db.Boolean, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)

    # Multi-tenant for fast filtering
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    # Audit
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # Relationships
    creator = db.relationship("Employee", foreign_keys=[created_by], backref="org_members_created")

    __table_args__ = (
        db.Index("ix_org_customer_member_org", "organization_id", "org_customer_id"),
    )

    @property
    def role_display(self):
        return self.role.value if self.role else ""

    def __repr__(self):
        return f"<OrgCustomerMember {self.name} in OrgCustomer {self.org_customer_id}>"


# ===========================================================================
# VENDOR MANAGEMENT MODULE
# ===========================================================================

class VendorCategory(db.Model):
    """Vendor categories — managed per organisation."""
    __tablename__ = "vendor_category"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    vendors = db.relationship("Vendor", back_populates="category", lazy="dynamic")

    __table_args__ = (
        db.UniqueConstraint("name", "organization_id", name="uq_vendor_category_name_org"),
    )

    def __repr__(self):
        return f"<VendorCategory {self.name}>"


class Vendor(db.Model):
    """Core vendor / supplier record."""
    __tablename__ = "vendor"

    id = db.Column(db.Integer, primary_key=True)

    # ── Identity ──────────────────────────────────────────────────────────────
    code = db.Column(db.String(20), nullable=False)          # e.g. VEN-00001
    company_name = db.Column(db.String(150), nullable=False, index=True)
    legal_name = db.Column(db.String(150), nullable=True)
    category_id = db.Column(
        db.Integer, db.ForeignKey("vendor_category.id"), nullable=True, index=True
    )
    products_services = db.Column(db.Text, nullable=True)    # comma-sep or free text

    # ── Primary Contact ───────────────────────────────────────────────────────
    contact_person = db.Column(db.String(100), nullable=True)
    designation = db.Column(db.String(100), nullable=True)
    phone = db.Column(db.String(20), nullable=True, index=True)
    alt_phone = db.Column(db.String(20), nullable=True)
    email = db.Column(db.String(120), nullable=True, index=True)
    website = db.Column(db.String(255), nullable=True)

    # ── Tax & Business ────────────────────────────────────────────────────────
    gstin = db.Column(db.String(15), nullable=True, index=True)
    pan = db.Column(db.String(10), nullable=True, index=True)
    business_type = db.Column(
        db.Enum(VendorBusinessType, values_callable=lambda x: [e.value for e in x]),
        nullable=True,
    )

    # ── Address ───────────────────────────────────────────────────────────────
    address = db.Column(db.Text, nullable=True)
    city = db.Column(db.String(100), nullable=True, index=True)
    state = db.Column(db.String(100), nullable=True)
    pincode = db.Column(db.String(10), nullable=True)
    country = db.Column(db.String(100), nullable=True, default="India")
    warehouse_address = db.Column(db.Text, nullable=True)

    # ── Commercial ────────────────────────────────────────────────────────────
    payment_terms = db.Column(
        db.Enum(VendorPaymentTerms, values_callable=lambda x: [e.value for e in x]),
        nullable=True,
    )
    credit_period_days = db.Column(db.Integer, nullable=True)
    bank_name = db.Column(db.String(100), nullable=True)
    bank_account_no = db.Column(db.String(30), nullable=True)
    bank_ifsc = db.Column(db.String(15), nullable=True)

    # ── Status & Verification ─────────────────────────────────────────────────
    status = db.Column(
        db.Enum(VendorStatus, values_callable=lambda x: [e.value for e in x]),
        default=VendorStatus.ACTIVE,
        server_default=db.text("'Active'"),
        nullable=False,
        index=True,
    )
    verification_status = db.Column(
        db.Enum(VendorVerificationStatus, values_callable=lambda x: [e.value for e in x]),
        default=VendorVerificationStatus.UNVERIFIED,
        server_default=db.text("'Unverified'"),
        nullable=False,
    )

    # ── Internal ──────────────────────────────────────────────────────────────
    notes = db.Column(db.Text, nullable=True)
    assigned_to = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True, index=True
    )

    # ── Multi-tenant ──────────────────────────────────────────────────────────
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    # ── Audit ─────────────────────────────────────────────────────────────────
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)
    is_deleted = db.Column(db.Boolean, default=False, server_default=db.text("0"), nullable=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)

    # ── Relationships ─────────────────────────────────────────────────────────
    category = db.relationship("VendorCategory", back_populates="vendors")
    assignee = db.relationship("Employee", foreign_keys=[assigned_to], backref="assigned_vendors")
    creator = db.relationship("Employee", foreign_keys=[created_by], backref="vendors_created")
    updater = db.relationship("Employee", foreign_keys=[updated_by], backref="vendors_updated")
    documents = db.relationship(
        "VendorDocument", back_populates="vendor", lazy="dynamic",
        cascade="all, delete-orphan"
    )
    activities = db.relationship(
        "VendorActivity", back_populates="vendor", lazy="dynamic",
        cascade="all, delete-orphan"
    )

    __table_args__ = (
        db.UniqueConstraint("code", "organization_id", name="uq_vendor_code_org"),
        db.Index("ix_vendor_company_org", "organization_id", "company_name"),
    )

    @property
    def status_display(self):
        return self.status.value if self.status else ""

    @property
    def verification_display(self):
        return self.verification_status.value if self.verification_status else ""

    @property
    def business_type_display(self):
        return self.business_type.value if self.business_type else ""

    @property
    def payment_terms_display(self):
        return self.payment_terms.value if self.payment_terms else ""

    @property
    def name(self):
        return self.company_name

    def __repr__(self):
        return f"<Vendor {self.company_name}>"


class VendorDocument(db.Model):
    """Documents attached to a Vendor (GST cert, PAN, contracts, catalogues…)."""
    __tablename__ = "vendor_document"

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(
        db.Integer, db.ForeignKey("vendor.id"), nullable=False, index=True
    )

    filename = db.Column(db.String(255), nullable=False)        # stored name on disk
    original_name = db.Column(db.String(255), nullable=False)   # original file name
    file_type = db.Column(db.String(50), nullable=True)
    file_size = db.Column(db.Integer, nullable=True)
    document_type = db.Column(db.String(50), nullable=True)     # e.g. "GST Certificate"
    description = db.Column(db.String(255), nullable=True)

    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)
    uploaded_by = db.Column(
        db.Integer, db.ForeignKey("employee.id"), nullable=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    vendor = db.relationship("Vendor", back_populates="documents")
    uploader = db.relationship("Employee", foreign_keys=[uploaded_by])

    def __repr__(self):
        return f"<VendorDocument {self.original_name}>"


class VendorActivity(db.Model):
    """Audit / activity log for a Vendor."""
    __tablename__ = "vendor_activity"

    id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(
        db.Integer, db.ForeignKey("vendor.id"), nullable=False, index=True
    )
    action = db.Column(db.String(50), nullable=False)           # e.g. "created", "updated"
    description = db.Column(db.Text, nullable=True)
    changes_json = db.Column(db.Text, nullable=True)            # JSON diff

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    actor_id = db.Column(db.Integer, db.ForeignKey("employee.id"), nullable=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id"), nullable=False, index=True
    )

    vendor = db.relationship("Vendor", back_populates="activities")
    actor = db.relationship("Employee", foreign_keys=[actor_id])

    def __repr__(self):
        return f"<VendorActivity {self.action} on Vendor {self.vendor_id}>"


# ============================================================================
# ORDER MANAGEMENT SYSTEM (OMS) - PHASE 1 DATABASE FOUNDATION
# ============================================================================

# --- OMS ENUMS ---

class MasterOrderStatus(Enum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    IN_PROCUREMENT = "IN_PROCUREMENT"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    RECEIVED = "RECEIVED"
    IN_DELIVERY = "IN_DELIVERY"
    PARTIALLY_DELIVERED = "PARTIALLY_DELIVERED"
    DELIVERED = "DELIVERED"
    IN_FITTING = "IN_FITTING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    CLOSED = "CLOSED"
    ON_HOLD = "ON_HOLD"


class OrderProcurementStatus(Enum):
    DRAFT = "DRAFT"
    PO_ISSUED = "PO_ISSUED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    IN_TRANSIT = "IN_TRANSIT"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    RECEIVED = "RECEIVED"
    CANCELLED = "CANCELLED"


class OrderDeliveryStatus(Enum):
    SCHEDULED = "SCHEDULED"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    PARTIALLY_DELIVERED = "PARTIALLY_DELIVERED"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    RETURNED = "RETURNED"


class OrderFittingStatus(Enum):
    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING_SCHEDULE = "PENDING_SCHEDULE"
    SCHEDULED = "SCHEDULED"
    IN_PROGRESS = "IN_PROGRESS"
    PARTIALLY_FITTED = "PARTIALLY_FITTED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class OrderCustomerPaymentStatus(Enum):
    UNPAID = "UNPAID"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"
    OVERPAID = "OVERPAID"


class OrderVendorPaymentStatus(Enum):
    UNPAID = "UNPAID"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"


class OrderItemAllocationStatus(Enum):
    PENDING = "PENDING"
    PO_CREATED = "PO_CREATED"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    RECEIVED = "RECEIVED"
    CANCELLED = "CANCELLED"


class OrderConsignmentStatus(Enum):
    DISPATCHED = "DISPATCHED"
    IN_TRANSIT = "IN_TRANSIT"
    DELIVERED = "DELIVERED"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    DAMAGED = "DAMAGED"
    RETURNED = "RETURNED"


class OrderFittingVisitStatus(Enum):
    SCHEDULED = "SCHEDULED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    INCOMPLETE = "INCOMPLETE"
    CANCELLED = "CANCELLED"


class OrderPaymentAllocationType(Enum):
    DIRECT_PAYMENT = "DIRECT_PAYMENT"
    ADVANCE_UNLINK = "ADVANCE_UNLINK"
    INVOICE_SETTLEMENT = "INVOICE_SETTLEMENT"


class VendorBillStatus(Enum):
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"
    CANCELLED = "CANCELLED"


class OrderDocumentType(Enum):
    QUOTATION = "QUOTATION"
    PURCHASE_ORDER = "PURCHASE_ORDER"
    DELIVERY_CHALLAN = "DELIVERY_CHALLAN"
    FITTING_REPORT = "FITTING_REPORT"
    VENDOR_BILL = "VENDOR_BILL"
    CUSTOMER_INVOICE = "CUSTOMER_INVOICE"
    PAYMENT_RECEIPT = "PAYMENT_RECEIPT"
    SITE_PHOTO = "SITE_PHOTO"
    VENDOR_PROFORMA_INVOICE = "VENDOR_PROFORMA_INVOICE"
    OTHER = "OTHER"


class OrderClosureType(Enum):
    CANCELLED = "CANCELLED"
    FORCE_COMPLETED = "FORCE_COMPLETED"
    TERMINATED = "TERMINATED"


class ImmutableModelError(RuntimeError):
    """Raised when an update or delete is attempted on an immutable audit record."""
    pass


# --- 19 OMS MODELS ---

class OrderMaster(db.Model):
    """Central Master Order entity managing the complete business lifecycle."""
    __tablename__ = "order_master"

    id = db.Column(db.Integer, primary_key=True)
    master_order_number = db.Column(db.String(50), nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    customer_id = db.Column(
        db.Integer, db.ForeignKey("customer.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    lead_id = db.Column(
        db.Integer, db.ForeignKey("lead.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    quotation_id = db.Column(
        db.Integer, db.ForeignKey("quotation.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    project_id = db.Column(
        db.Integer, db.ForeignKey("project.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    # Status Fields
    status = db.Column(
        db.String(50), nullable=False, default=MasterOrderStatus.DRAFT.value, index=True
    )
    procurement_status = db.Column(
        db.String(50), nullable=False, default=OrderProcurementStatus.DRAFT.value, index=True
    )
    delivery_status = db.Column(
        db.String(50), nullable=False, default=OrderDeliveryStatus.SCHEDULED.value, index=True
    )
    fitting_status = db.Column(
        db.String(50), nullable=False, default=OrderFittingStatus.NOT_REQUIRED.value, index=True
    )
    customer_payment_status = db.Column(
        db.String(50), nullable=False, default=OrderCustomerPaymentStatus.UNPAID.value, index=True
    )
    vendor_payment_status = db.Column(
        db.String(50), nullable=False, default=OrderVendorPaymentStatus.UNPAID.value, index=True
    )

    # Financial Summary (Numeric/Decimal for absolute precision)
    total_ordered_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_tax_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_discount_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    net_order_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_procurement_cost = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_customer_paid = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_vendor_billed = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_vendor_paid = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))

    # Dates
    order_date = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    expected_delivery_date = db.Column(db.DateTime, nullable=True)
    actual_delivery_date = db.Column(db.DateTime, nullable=True)
    expected_fitting_date = db.Column(db.DateTime, nullable=True)
    actual_fitting_date = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    cancelled_at = db.Column(db.DateTime, nullable=True)

    # Addresses & Notes
    shipping_address = db.Column(db.Text, nullable=True)
    billing_address = db.Column(db.Text, nullable=True)
    site_address = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    # Client PO & Priority
    priority = db.Column(db.String(20), nullable=False, server_default="MEDIUM")
    customer_po_number = db.Column(db.String(100), nullable=True)
    customer_po_date = db.Column(db.DateTime, nullable=True)

    # Concurrency, Auditing & Ownership
    version_id = db.Column(db.Integer, nullable=False, default=1)
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    assigned_to_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __mapper_args__ = {"version_id_col": version_id}
    __table_args__ = (
        UniqueConstraint("organization_id", "master_order_number", name="uq_order_master_org_num"),
        UniqueConstraint("id", "organization_id", name="uq_order_master_id_org"),
        Index("ix_order_master_org_date", "organization_id", "order_date"),
    )

    # Existing module associations
    organization = db.relationship("Organization")
    customer = db.relationship("Customer")
    lead = db.relationship("Lead")
    quotation = db.relationship("Quotation")
    project = db.relationship("Project")
    created_by = db.relationship("Employee", foreign_keys=[created_by_id])
    assigned_to = db.relationship("Employee", foreign_keys=[assigned_to_id])

    # OMS Child Collections
    items = db.relationship("OrderItem", back_populates="order", cascade="all, delete-orphan", passive_deletes=True)
    vendor_allocations = db.relationship("OrderItemVendorAllocation", back_populates="order", viewonly=True)
    procurements = db.relationship("OrderVendorProcurement", back_populates="order")
    consignments = db.relationship("OrderConsignment", back_populates="order")
    deliveries = db.relationship("OrderDelivery", back_populates="order")
    fitting_visits = db.relationship("OrderFittingVisit", back_populates="order")
    payment_allocations = db.relationship("OrderPaymentAllocation", back_populates="order")
    vendor_bills = db.relationship("VendorBill", back_populates="order", viewonly=True)
    vendor_payments = db.relationship("VendorPayment", back_populates="order", viewonly=True)
    documents = db.relationship("OrderDocument", back_populates="order")
    revisions = db.relationship("OrderRevision", back_populates="order")
    status_history = db.relationship("OrderStatusHistory", back_populates="order")
    exceptional_closure = db.relationship("OrderExceptionalClosure", back_populates="order", uselist=False)
    closure_checklist = db.relationship("OrderClosureChecklist", back_populates="order", uselist=False)
    driver_assignments = db.relationship(
        "OrderDriverAssignmentHistory",
        back_populates="order",
        order_by="OrderDriverAssignmentHistory.assigned_at.desc(), OrderDriverAssignmentHistory.id.desc()",
    )
    feedback_entries = db.relationship(
        "OrderFeedbackCompliance",
        back_populates="order",
        order_by="OrderFeedbackCompliance.created_at.desc(), OrderFeedbackCompliance.id.desc()",
    )

    @property
    def order_title(self):
        if self.notes and self.notes.startswith("[") and "]" in self.notes:
            return self.notes[1:self.notes.index("]")]
        return self.notes or f"Order #{self.master_order_number}"

    @property
    def client_name(self):
        if self.lead:
            return self.lead.name
        if self.customer:
            return self.customer.name
        return "Unknown"

    @property
    def client_type(self):
        if self.lead_id and self.customer_id:
            return "LEAD_CUSTOMER"
        elif self.lead_id:
            return "LEAD"
        return "CUSTOMER"

    @property
    def delivery_site_address(self):
        return self.site_address or self.shipping_address

    @property
    def tax_amount(self):
        return self.total_tax_amount

    @property
    def total_ordered_quantity(self):
        return sum((it.quantity for it in self.items if not it.is_deleted), Decimal("0.000"))

    @property
    def total_delivered_quantity(self):
        return sum((it.delivered_quantity for it in self.items if not it.is_deleted), Decimal("0.000"))

    def __repr__(self):
        return f"<OrderMaster {self.master_order_number} status={self.status}>"


class OrderItem(db.Model):
    """Line items belonging to an Order."""
    __tablename__ = "order_item"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id = db.Column(
        db.Integer, db.ForeignKey("product.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    item_description = db.Column(db.Text, nullable=False)
    specifications = db.Column(db.Text, nullable=True)

    # Pricing & Quantities
    quantity = db.Column(db.Numeric(12, 3), nullable=False)
    unit_price = db.Column(db.Numeric(14, 2), nullable=False)
    tax_rate = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    tax_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    discount_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_price = db.Column(db.Numeric(14, 2), nullable=False)

    # Progress tracking counters
    allocated_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    procured_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    delivered_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    installed_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_order_item_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_order_item_id_order_org"),
        Index("ix_order_item_order_org", "order_id", "organization_id"),
    )

    order = db.relationship("OrderMaster", back_populates="items")
    product = db.relationship("Product")
    allocations = db.relationship("OrderItemVendorAllocation", back_populates="order_item")
    fitting_items = db.relationship("FittingVisitItem", back_populates="order_item", overlaps="fitting_items,fitting_visit,items")
    delivery_items = db.relationship("DeliveryItem", back_populates="order_item", overlaps="delivery_items,consignment_item,order_item")

    def __repr__(self):
        return f"<OrderItem id={self.id} order={self.order_id} qty={self.quantity}>"


class OrderVendorProcurement(db.Model):
    """Purchase Order issued to a vendor for one or more items of an order."""
    __tablename__ = "order_vendor_procurement"

    id = db.Column(db.Integer, primary_key=True)
    po_number = db.Column(db.String(50), nullable=False, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    vendor_id = db.Column(
        db.Integer, db.ForeignKey("vendor.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    status = db.Column(
        db.String(50), nullable=False, default=OrderProcurementStatus.DRAFT.value, index=True
    )
    po_date = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    expected_delivery_date = db.Column(db.DateTime, nullable=True)
    actual_delivery_date = db.Column(db.DateTime, nullable=True)

    total_procurement_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    tax_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    net_procurement_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))

    created_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    notes = db.Column(db.Text, nullable=True)
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_proc_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "vendor_id", "order_id", "organization_id", name="uq_proc_id_vendor_order_org"),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_proc_id_order_org"),
        UniqueConstraint("organization_id", "po_number", name="uq_proc_org_num"),
    )

    order = db.relationship("OrderMaster", back_populates="procurements")
    vendor = db.relationship("Vendor")
    created_by = db.relationship("Employee", foreign_keys=[created_by_id])
    allocations = db.relationship("OrderItemVendorAllocation", back_populates="procurement")
    items = db.relationship("OrderProcurementItem", back_populates="procurement", overlaps="items,procurement_items,procurement,allocation")
    consignments = db.relationship("OrderConsignment", back_populates="procurement")
    vendor_bills = db.relationship("VendorBill", back_populates="procurement")

    def __repr__(self):
        return f"<OrderVendorProcurement {self.po_number} vendor={self.vendor_id} status={self.status}>"


class OrderItemVendorAllocation(db.Model):
    """Split allocation of an OrderItem to a specific vendor."""
    __tablename__ = "order_item_vendor_allocation"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    order_item_id = db.Column(db.Integer, nullable=False, index=True)
    vendor_id = db.Column(
        db.Integer, db.ForeignKey("vendor.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    procurement_id = db.Column(
        db.Integer, db.ForeignKey("order_vendor_procurement.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    allocated_quantity = db.Column(db.Numeric(12, 3), nullable=False)
    expected_rate = db.Column(db.Numeric(14, 2), nullable=False)
    estimated_cost = db.Column(db.Numeric(14, 2), nullable=False)
    received_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))

    expected_supply_date = db.Column(db.DateTime, nullable=True)
    actual_supply_date = db.Column(db.DateTime, nullable=True)
    allocation_status = db.Column(
        db.String(50), nullable=False, default=OrderItemAllocationStatus.PENDING.value, index=True
    )
    notes = db.Column(db.Text, nullable=True)

    created_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_alloc_order_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["order_item_id", "order_id", "organization_id"],
            ["order_item.id", "order_item.order_id", "order_item.organization_id"],
            name="fk_alloc_order_item_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "vendor_id", "order_id", "organization_id", name="uq_alloc_id_vendor_order_org"),
        UniqueConstraint("id", "order_item_id", "order_id", "organization_id", name="uq_alloc_id_item_order_org"),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_alloc_id_order_org"),
    )

    order = db.relationship("OrderMaster", back_populates="vendor_allocations", viewonly=True)
    order_item = db.relationship("OrderItem", back_populates="allocations")
    vendor = db.relationship("Vendor")
    procurement = db.relationship("OrderVendorProcurement", back_populates="allocations", foreign_keys=[procurement_id])
    created_by = db.relationship("Employee", foreign_keys=[created_by_id])
    procurement_items = db.relationship("OrderProcurementItem", back_populates="allocation", overlaps="items,procurement_items,procurement,allocation")

    def __repr__(self):
        return f"<OrderItemVendorAllocation id={self.id} item={self.order_item_id} vendor={self.vendor_id} qty={self.allocated_quantity}>"


class OrderProcurementItem(db.Model):
    """Line items in a Purchase Order, strictly referencing vendor allocations."""
    __tablename__ = "order_procurement_item"

    id = db.Column(db.Integer, primary_key=True)
    procurement_id = db.Column(db.Integer, nullable=False, index=True)
    allocation_id = db.Column(db.Integer, nullable=False, index=True)
    vendor_id = db.Column(db.Integer, nullable=False, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    quantity = db.Column(db.Numeric(12, 3), nullable=False)
    unit_rate = db.Column(db.Numeric(14, 2), nullable=False)
    total_rate = db.Column(db.Numeric(14, 2), nullable=False)
    tax_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    line_total = db.Column(db.Numeric(14, 2), nullable=False)

    received_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    accepted_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    rejected_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    billed_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["procurement_id", "vendor_id", "order_id", "organization_id"],
            ["order_vendor_procurement.id", "order_vendor_procurement.vendor_id", "order_vendor_procurement.order_id", "order_vendor_procurement.organization_id"],
            name="fk_proc_item_proc_vendor",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["allocation_id", "vendor_id", "order_id", "organization_id"],
            ["order_item_vendor_allocation.id", "order_item_vendor_allocation.vendor_id", "order_item_vendor_allocation.order_id", "order_item_vendor_allocation.organization_id"],
            name="fk_proc_item_alloc_vendor",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_proc_item_id_order_org"),
        UniqueConstraint("id", "procurement_id", "order_id", "organization_id", name="uq_proc_item_id_proc_order_org"),
        UniqueConstraint("procurement_id", "allocation_id", name="uq_proc_item_proc_alloc"),
    )

    procurement = db.relationship("OrderVendorProcurement", back_populates="items", overlaps="items,procurement_items,procurement,allocation")
    allocation = db.relationship("OrderItemVendorAllocation", back_populates="procurement_items", foreign_keys=[allocation_id], overlaps="items,procurement_items,procurement,allocation")
    consignment_items = db.relationship("ConsignmentItem", back_populates="procurement_item", overlaps="consignment,items,consignment_items")
    bill_items = db.relationship("VendorBillItem", back_populates="procurement_item", overlaps="items,bill,bill_items,vendor_bill_items")

    def __repr__(self):
        return f"<OrderProcurementItem id={self.id} po={self.procurement_id} alloc={self.allocation_id} qty={self.quantity}>"


class OrderConsignment(db.Model):
    """Transport and shipping consignment for order materials."""
    __tablename__ = "order_consignment"

    id = db.Column(db.Integer, primary_key=True)
    consignment_number = db.Column(db.String(50), nullable=False, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    procurement_id = db.Column(
        db.Integer, db.ForeignKey("order_vendor_procurement.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    transporter_name = db.Column(db.String(100), nullable=True)
    lr_number = db.Column(db.String(50), nullable=True)
    vehicle_number = db.Column(db.String(50), nullable=True)
    dispatch_date = db.Column(db.DateTime, nullable=True)
    expected_arrival_date = db.Column(db.DateTime, nullable=True)
    actual_arrival_date = db.Column(db.DateTime, nullable=True)
    status = db.Column(
        db.String(50), nullable=False, default=OrderConsignmentStatus.DISPATCHED.value, index=True
    )
    shipping_cost = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))

    received_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    notes = db.Column(db.Text, nullable=True)

    # Extended transport fields
    driver_id = db.Column(db.Integer, nullable=True, index=True)
    vehicle_type_id = db.Column(db.Integer, nullable=True, index=True)
    vehicle_type_name = db.Column(db.String(100), nullable=True)
    driver_name = db.Column(db.String(100), nullable=True)
    driver_contact = db.Column(db.String(20), nullable=True)
    pickup_location = db.Column(db.String(200), nullable=True)
    packing_verified = db.Column(db.Boolean, default=False, nullable=False, server_default="0")
    site_receiver_name = db.Column(db.String(100), nullable=True)
    site_receiver_contact = db.Column(db.String(20), nullable=True)
    pod_signed = db.Column(db.Boolean, default=False, nullable=False, server_default="0")
    pod_signed_at = db.Column(db.DateTime, nullable=True)
    failure_reason = db.Column(db.Text, nullable=True)

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_consignment_order_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["driver_id", "organization_id"],
            ["driver_master.id", "driver_master.organization_id"],
            name="fk_consignment_driver_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["vehicle_type_id", "organization_id"],
            ["vehicle_type_master.id", "vehicle_type_master.organization_id"],
            name="fk_consignment_vtype_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_consignment_id_order_org"),
        UniqueConstraint("organization_id", "consignment_number", name="uq_consignment_org_num"),
    )

    order = db.relationship("OrderMaster", back_populates="consignments")
    procurement = db.relationship("OrderVendorProcurement", back_populates="consignments", foreign_keys=[procurement_id])
    received_by = db.relationship("Employee", foreign_keys=[received_by_id])
    driver = db.relationship("DriverMaster", foreign_keys=[driver_id])
    vehicle_type = db.relationship("VehicleTypeMaster", foreign_keys=[vehicle_type_id])
    items = db.relationship("ConsignmentItem", back_populates="consignment", overlaps="consignment,items,consignment_items")

    def __repr__(self):
        return f"<OrderConsignment {self.consignment_number} status={self.status}>"


class ConsignmentItem(db.Model):
    """Line items inside a consignment shipment."""
    __tablename__ = "consignment_item"

    id = db.Column(db.Integer, primary_key=True)
    consignment_id = db.Column(db.Integer, nullable=False, index=True)
    procurement_item_id = db.Column(db.Integer, nullable=False, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    shipped_quantity = db.Column(db.Numeric(12, 3), nullable=False)
    received_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    accepted_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    damaged_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    rejected_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))

    qc_status = db.Column(db.String(50), nullable=False, default="PENDING", index=True)
    qc_remarks = db.Column(db.Text, nullable=True)

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["consignment_id", "order_id", "organization_id"],
            ["order_consignment.id", "order_consignment.order_id", "order_consignment.organization_id"],
            name="fk_cons_item_cons_order_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["procurement_item_id", "order_id", "organization_id"],
            ["order_procurement_item.id", "order_procurement_item.order_id", "order_procurement_item.organization_id"],
            name="fk_cons_item_proc_item",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_cons_item_id_order_org"),
    )

    consignment = db.relationship("OrderConsignment", back_populates="items", overlaps="consignment,items,consignment_items")
    procurement_item = db.relationship("OrderProcurementItem", back_populates="consignment_items", foreign_keys=[procurement_item_id], overlaps="consignment,items,consignment_items")
    delivery_items = db.relationship("DeliveryItem", back_populates="consignment_item", overlaps="delivery_items,consignment_item,order_item")

    def __repr__(self):
        return f"<ConsignmentItem id={self.id} consignment={self.consignment_id} qty={self.shipped_quantity}>"


class OrderDelivery(db.Model):
    """Delivery Challan / Dispatch to the Customer."""
    __tablename__ = "order_delivery"

    id = db.Column(db.Integer, primary_key=True)
    delivery_number = db.Column(db.String(50), nullable=False, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    delivery_date = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    recipient_name = db.Column(db.String(100), nullable=True)
    recipient_phone = db.Column(db.String(20), nullable=True)
    delivery_address = db.Column(db.Text, nullable=True)
    challan_number = db.Column(db.String(50), nullable=True)
    status = db.Column(
        db.String(50), nullable=False, default=OrderDeliveryStatus.SCHEDULED.value, index=True
    )

    delivered_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    proof_of_delivery_document_id = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_delivery_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_delivery_id_order_org"),
        UniqueConstraint("organization_id", "delivery_number", name="uq_delivery_org_num"),
    )

    order = db.relationship("OrderMaster", back_populates="deliveries")
    delivered_by = db.relationship("Employee", foreign_keys=[delivered_by_id])
    items = db.relationship("DeliveryItem", back_populates="delivery", overlaps="delivery_items,delivery")

    def __repr__(self):
        return f"<OrderDelivery {self.delivery_number} status={self.status}>"


class DeliveryItem(db.Model):
    """Line items included in a delivery to the customer."""
    __tablename__ = "delivery_item"

    id = db.Column(db.Integer, primary_key=True)
    delivery_id = db.Column(db.Integer, nullable=False, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    order_item_id = db.Column(db.Integer, nullable=False, index=True)
    consignment_item_id = db.Column(db.Integer, nullable=True, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    delivered_quantity = db.Column(db.Numeric(12, 3), nullable=False)
    accepted_quantity = db.Column(db.Numeric(12, 3), nullable=False)
    damaged_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    returned_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    notes = db.Column(db.Text, nullable=True)

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["delivery_id", "order_id", "organization_id"],
            ["order_delivery.id", "order_delivery.order_id", "order_delivery.organization_id"],
            name="fk_del_item_del_order_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["order_item_id", "order_id", "organization_id"],
            ["order_item.id", "order_item.order_id", "order_item.organization_id"],
            name="fk_del_item_order_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["consignment_item_id", "order_id", "organization_id"],
            ["consignment_item.id", "consignment_item.order_id", "consignment_item.organization_id"],
            name="fk_del_item_cons_item",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_del_item_id_order_org"),
    )

    delivery = db.relationship("OrderDelivery", back_populates="items", overlaps="delivery_items,delivery")
    order_item = db.relationship("OrderItem", back_populates="delivery_items", foreign_keys=[order_item_id], overlaps="items,delivery")
    consignment_item = db.relationship("ConsignmentItem", back_populates="delivery_items", foreign_keys=[consignment_item_id], overlaps="items,delivery,delivery_items,order_item")
    vendor_bill_items = db.relationship("VendorBillItem", back_populates="delivery_item", overlaps="items,bill,bill_items,vendor_bill_items")

    def __repr__(self):
        return f"<DeliveryItem id={self.id} del={self.delivery_id} accepted={self.accepted_quantity}>"


class OrderFittingVisit(db.Model):
    """Site installation/fitting visit for an order."""
    __tablename__ = "order_fitting_visit"

    id = db.Column(db.Integer, primary_key=True)
    visit_number = db.Column(db.String(50), nullable=False, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    technician_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    scheduled_date = db.Column(db.DateTime, nullable=False)
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(
        db.String(50), nullable=False, default=OrderFittingVisitStatus.SCHEDULED.value, index=True
    )

    client_signoff = db.Column(db.Boolean, default=False, nullable=False)
    signoff_document_id = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_fitting_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_fitting_id_order_org"),
        UniqueConstraint("organization_id", "visit_number", name="uq_fitting_org_num"),
    )

    order = db.relationship("OrderMaster", back_populates="fitting_visits")
    technician = db.relationship("Employee", foreign_keys=[technician_id])
    items = db.relationship("FittingVisitItem", back_populates="fitting_visit", overlaps="fitting_items,fitting_visit,items")

    def __repr__(self):
        return f"<OrderFittingVisit {self.visit_number} status={self.status}>"


class FittingVisitItem(db.Model):
    """Installation progress per order item for a specific visit."""
    __tablename__ = "fitting_visit_item"

    id = db.Column(db.Integer, primary_key=True)
    visit_id = db.Column(db.Integer, nullable=False, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    order_item_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    planned_quantity = db.Column(db.Numeric(12, 3), nullable=False)
    installed_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    remaining_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=Decimal("0.000"))
    issues_reported = db.Column(db.Text, nullable=True)

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["visit_id", "order_id", "organization_id"],
            ["order_fitting_visit.id", "order_fitting_visit.order_id", "order_fitting_visit.organization_id"],
            name="fk_fit_item_visit_order_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["order_item_id", "order_id", "organization_id"],
            ["order_item.id", "order_item.order_id", "order_item.organization_id"],
            name="fk_fit_item_order_item",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_fit_item_id_order_org"),
        UniqueConstraint("visit_id", "order_item_id", name="uq_fit_item_visit_item"),
    )

    fitting_visit = db.relationship("OrderFittingVisit", back_populates="items", overlaps="fitting_items,fitting_visit,items")
    order_item = db.relationship("OrderItem", back_populates="fitting_items", foreign_keys=[order_item_id], overlaps="fitting_items,fitting_visit,items")

    def __repr__(self):
        return f"<FittingVisitItem id={self.id} visit={self.visit_id} installed={self.installed_quantity}>"


class OrderPaymentAllocation(db.Model):
    """Customer payment allocations linked to master orders and optional invoices."""
    __tablename__ = "order_payment_allocation"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    payment_id = db.Column(
        db.Integer, db.ForeignKey("payment.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    invoice_id = db.Column(
        db.Integer, db.ForeignKey("invoice.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    allocation_type = db.Column(
        db.String(50), nullable=False, default=OrderPaymentAllocationType.DIRECT_PAYMENT.value, index=True
    )
    allocated_amount = db.Column(db.Numeric(14, 2), nullable=False)
    allocation_date = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    notes = db.Column(db.Text, nullable=True)

    allocated_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_payment_alloc_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_pay_alloc_id_order_org"),
    )

    order = db.relationship("OrderMaster", back_populates="payment_allocations")
    payment = db.relationship("Payment")
    invoice = db.relationship("Invoice")
    allocated_by = db.relationship("Employee", foreign_keys=[allocated_by_id])

    def __repr__(self):
        return f"<OrderPaymentAllocation id={self.id} order={self.order_id} amount={self.allocated_amount} type={self.allocation_type}>"


class VendorBill(db.Model):
    """Vendor bills matched to Purchase Orders and deliveries."""
    __tablename__ = "vendor_bill"

    id = db.Column(db.Integer, primary_key=True)
    bill_number = db.Column(db.String(50), nullable=False, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    procurement_id = db.Column(db.Integer, nullable=False, index=True)
    vendor_id = db.Column(
        db.Integer, db.ForeignKey("vendor.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    bill_date = db.Column(db.DateTime, nullable=False)
    due_date = db.Column(db.DateTime, nullable=True)
    status = db.Column(
        db.String(50), nullable=False, default=VendorBillStatus.DRAFT.value, index=True
    )

    subtotal_amount = db.Column(db.Numeric(14, 2), nullable=False)
    tax_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_amount = db.Column(db.Numeric(14, 2), nullable=False)
    paid_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))

    approved_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    approved_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_vbill_order_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["procurement_id", "vendor_id", "order_id", "organization_id"],
            ["order_vendor_procurement.id", "order_vendor_procurement.vendor_id", "order_vendor_procurement.order_id", "order_vendor_procurement.organization_id"],
            name="fk_vbill_proc_vendor",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_vbill_id_order_org"),
        UniqueConstraint("id", "vendor_id", "order_id", "organization_id", name="uq_vbill_id_vendor_order_org"),
        UniqueConstraint("organization_id", "vendor_id", "bill_number", name="uq_vbill_org_vendor_num"),
    )

    order = db.relationship("OrderMaster", back_populates="vendor_bills", viewonly=True)
    procurement = db.relationship("OrderVendorProcurement", back_populates="vendor_bills")
    vendor = db.relationship("Vendor", overlaps="procurement,vendor_bills,vendor")
    approved_by = db.relationship("Employee", foreign_keys=[approved_by_id])
    items = db.relationship("VendorBillItem", back_populates="bill", overlaps="items,bill,bill_items,vendor_bill_items")
    payments = db.relationship("VendorPayment", back_populates="bill")

    def __repr__(self):
        return f"<VendorBill {self.bill_number} vendor={self.vendor_id} total={self.total_amount}>"


class VendorBillItem(db.Model):
    """Line items on a vendor bill with 3-way matching."""
    __tablename__ = "vendor_bill_item"

    id = db.Column(db.Integer, primary_key=True)
    bill_id = db.Column(db.Integer, nullable=False, index=True)
    procurement_item_id = db.Column(db.Integer, nullable=False, index=True)
    delivery_item_id = db.Column(db.Integer, nullable=True, index=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    billed_quantity = db.Column(db.Numeric(12, 3), nullable=False)
    unit_rate = db.Column(db.Numeric(14, 2), nullable=False)
    tax_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_amount = db.Column(db.Numeric(14, 2), nullable=False)

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["bill_id", "order_id", "organization_id"],
            ["vendor_bill.id", "vendor_bill.order_id", "vendor_bill.organization_id"],
            name="fk_vbill_item_bill_order_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["procurement_item_id", "order_id", "organization_id"],
            ["order_procurement_item.id", "order_procurement_item.order_id", "order_procurement_item.organization_id"],
            name="fk_vbill_item_proc_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["delivery_item_id", "order_id", "organization_id"],
            ["delivery_item.id", "delivery_item.order_id", "delivery_item.organization_id"],
            name="fk_vbill_item_del_item",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_vbill_item_id_order_org"),
    )

    bill = db.relationship("VendorBill", back_populates="items", overlaps="items,bill,bill_items,vendor_bill_items")
    procurement_item = db.relationship("OrderProcurementItem", back_populates="bill_items", foreign_keys=[procurement_item_id], overlaps="items,bill,bill_items,vendor_bill_items")
    delivery_item = db.relationship("DeliveryItem", back_populates="vendor_bill_items", foreign_keys=[delivery_item_id], overlaps="items,bill,bill_items,vendor_bill_items")

    def __repr__(self):
        return f"<VendorBillItem id={self.id} bill={self.bill_id} qty={self.billed_quantity} total={self.total_amount}>"


class VendorPayment(db.Model):
    """Payment disbursement to a vendor against a verified bill."""
    __tablename__ = "vendor_payment"

    id = db.Column(db.Integer, primary_key=True)
    payment_reference = db.Column(db.String(50), nullable=False, index=True)
    bill_id = db.Column(db.Integer, nullable=False, index=True)
    vendor_id = db.Column(
        db.Integer, db.ForeignKey("vendor.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    payment_date = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    payment_mode = db.Column(db.String(50), nullable=False)
    transaction_reference = db.Column(db.String(100), nullable=True)
    notes = db.Column(db.Text, nullable=True)

    created_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["bill_id", "vendor_id", "order_id", "organization_id"],
            ["vendor_bill.id", "vendor_bill.vendor_id", "vendor_bill.order_id", "vendor_bill.organization_id"],
            name="fk_vpay_bill_vendor",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_vpay_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_vpay_id_order_org"),
        UniqueConstraint("organization_id", "payment_reference", name="uq_vpay_org_ref"),
    )

    order = db.relationship("OrderMaster", back_populates="vendor_payments", viewonly=True)
    bill = db.relationship("VendorBill", back_populates="payments")
    vendor = db.relationship("Vendor", foreign_keys=[vendor_id], overlaps="bill,payments")
    created_by = db.relationship("Employee", foreign_keys=[created_by_id])

    def __repr__(self):
        return f"<VendorPayment ref={self.payment_reference} amount={self.amount}>"


class OrderDocument(db.Model):
    """File attachments, drawings, challans, and PO documents."""
    __tablename__ = "order_document"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    document_type = db.Column(db.String(50), nullable=False, index=True)
    title = db.Column(db.String(255), nullable=False)
    file_path = db.Column(db.String(500), nullable=False)
    file_size = db.Column(db.Integer, nullable=True)
    mime_type = db.Column(db.String(100), nullable=True)
    is_customer_visible = db.Column(db.Boolean, default=False, nullable=False)

    uploaded_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_doc_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_doc_id_order_org"),
    )

    order = db.relationship("OrderMaster", back_populates="documents")
    uploaded_by = db.relationship("Employee", foreign_keys=[uploaded_by_id])

    def __repr__(self):
        return f"<OrderDocument {self.title} type={self.document_type}>"


class OrderRevision(db.Model):
    """Immutable audit snapshot of order changes."""
    __tablename__ = "order_revision"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    revision_number = db.Column(db.Integer, nullable=False)

    snapshot_json = db.Column(db.Text, nullable=False)
    change_reason = db.Column(db.Text, nullable=False)

    created_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_rev_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("order_id", "revision_number", name="uq_rev_order_num"),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_rev_id_order_org"),
    )

    order = db.relationship("OrderMaster", back_populates="revisions")
    created_by = db.relationship("Employee", foreign_keys=[created_by_id])

    def __repr__(self):
        return f"<OrderRevision order={self.order_id} rev={self.revision_number}>"


class OrderStatusHistory(db.Model):
    """Immutable log of state transitions for orders."""
    __tablename__ = "order_status_history"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    status_type = db.Column(db.String(50), nullable=False, default="MASTER")
    from_status = db.Column(db.String(50), nullable=True)
    to_status = db.Column(db.String(50), nullable=False)
    remarks = db.Column(db.Text, nullable=True)

    changed_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_status_hist_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_status_hist_id_order_org"),
    )

    order = db.relationship("OrderMaster", back_populates="status_history")
    changed_by = db.relationship("Employee", foreign_keys=[changed_by_id])

    def __repr__(self):
        return f"<OrderStatusHistory order={self.order_id} {self.from_status} -> {self.to_status}>"


class OrderExceptionalClosure(db.Model):
    """Immutable audit record for cancelled or force-terminated orders."""
    __tablename__ = "order_exceptional_closure"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, nullable=False, unique=True, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    closure_type = db.Column(
        db.String(50), nullable=False, default=OrderClosureType.CANCELLED.value
    )
    closure_reason = db.Column(db.Text, nullable=False)
    financial_impact_notes = db.Column(db.Text, nullable=True)

    approved_by_id = db.Column(
        db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_closure_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("order_id", name="uq_closure_order_id"),
        UniqueConstraint("id", "order_id", "organization_id", name="uq_closure_id_order_org"),
    )

    order = db.relationship("OrderMaster", back_populates="exceptional_closure")
    approved_by = db.relationship("Employee", foreign_keys=[approved_by_id])

    def __repr__(self):
        return f"<OrderExceptionalClosure order={self.order_id} type={self.closure_type}>"


# --- IMMUTABILITY EVENT LISTENERS ---

@event.listens_for(OrderStatusHistory, "before_update")
def _prevent_order_status_history_update(mapper, connection, target):
    raise ImmutableModelError("OrderStatusHistory records are immutable and cannot be updated.")


@event.listens_for(OrderStatusHistory, "before_delete")
def _prevent_order_status_history_delete(mapper, connection, target):
    raise ImmutableModelError("OrderStatusHistory records are immutable and cannot be deleted.")


@event.listens_for(OrderExceptionalClosure, "before_update")
def _prevent_order_exceptional_closure_update(mapper, connection, target):
    raise ImmutableModelError("OrderExceptionalClosure records are immutable and cannot be updated.")


@event.listens_for(OrderExceptionalClosure, "before_delete")
def _prevent_order_exceptional_closure_delete(mapper, connection, target):
    raise ImmutableModelError("OrderExceptionalClosure records are immutable and cannot be deleted.")


@event.listens_for(OrderRevision, "before_update")
def _prevent_order_revision_update(mapper, connection, target):
    raise ImmutableModelError("OrderRevision records are immutable and cannot be updated.")


@event.listens_for(OrderRevision, "before_delete")
def _prevent_order_revision_delete(mapper, connection, target):
    raise ImmutableModelError("OrderRevision records are immutable and cannot be deleted.")


# --- DRIVER & VEHICLE MANAGEMENT (OMS LOGISTICS MASTER) ---

class DriverRecordStatus(Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class VehicleTypeMaster(db.Model):
    """Centrally managed, tenant-isolated Vehicle Type Master (no hardcoded types)."""
    __tablename__ = "vehicle_type_master"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    display_name = db.Column(db.String(100), nullable=False)
    normalized_name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(20), nullable=False, default=DriverRecordStatus.ACTIVE.value, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True)

    __table_args__ = (
        UniqueConstraint("organization_id", "normalized_name", name="uq_vehicle_type_org_norm"),
        UniqueConstraint("id", "organization_id", name="uq_vehicle_type_id_org"),
        Index("ix_vehicle_type_org_status", "organization_id", "status"),
    )

    drivers = db.relationship("DriverMaster", back_populates="vehicle_type")
    creator = db.relationship("Employee", foreign_keys=[created_by])
    updater = db.relationship("Employee", foreign_keys=[updated_by])

    @property
    def is_active(self):
        return self.status == DriverRecordStatus.ACTIVE.value

    def __repr__(self):
        return f"<VehicleTypeMaster id={self.id} '{self.display_name}' ({self.status})>"


class DriverMaster(db.Model):
    """Centralized Company Driver & Assigned Vehicle Master."""
    __tablename__ = "driver_master"

    id = db.Column(db.Integer, primary_key=True)
    driver_code = db.Column(db.String(30), nullable=False)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    driver_name = db.Column(db.String(120), nullable=False, index=True)
    phone_number = db.Column(db.String(20), nullable=False, index=True)
    normalized_phone = db.Column(db.String(20), nullable=False, index=True)
    city = db.Column(db.String(100), nullable=True, index=True)
    vehicle_type_id = db.Column(db.Integer, nullable=False, index=True)
    vehicle_number = db.Column(db.String(50), nullable=True, index=True)
    status = db.Column(db.String(20), nullable=False, default=DriverRecordStatus.ACTIVE.value, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["vehicle_type_id", "organization_id"],
            ["vehicle_type_master.id", "vehicle_type_master.organization_id"],
            name="fk_driver_vehicle_type_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("organization_id", "driver_code", name="uq_driver_org_code"),
        UniqueConstraint("id", "organization_id", name="uq_driver_id_org"),
        Index("ix_driver_org_status", "organization_id", "status"),
        Index("ix_driver_org_city", "organization_id", "city"),
        Index("ix_driver_org_phone_status", "organization_id", "normalized_phone", "status"),
    )

    vehicle_type = db.relationship(
        "VehicleTypeMaster",
        back_populates="drivers",
        foreign_keys=[vehicle_type_id, organization_id],
        overlaps="drivers",
    )
    vehicles = db.relationship(
        "DriverVehicle",
        back_populates="driver",
        foreign_keys="DriverVehicle.driver_id",
        order_by="DriverVehicle.is_primary.desc(), DriverVehicle.id.asc()",
        cascade="all, delete-orphan",
        overlaps="vehicle_type",
    )
    creator = db.relationship("Employee", foreign_keys=[created_by])
    updater = db.relationship("Employee", foreign_keys=[updated_by])
    assignments = db.relationship(
        "OrderDriverAssignmentHistory",
        back_populates="driver",
        foreign_keys="OrderDriverAssignmentHistory.driver_id",
        order_by="OrderDriverAssignmentHistory.assigned_at.desc(), OrderDriverAssignmentHistory.id.desc()",
    )

    @property
    def is_active(self):
        return self.status == DriverRecordStatus.ACTIVE.value

    def __repr__(self):
        return f"<DriverMaster {self.driver_code} '{self.driver_name}' ({self.status})>"


class DriverVehicle(db.Model):
    """Vehicles assigned to a driver (supports multiple vehicles per driver)."""
    __tablename__ = "driver_vehicle"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    driver_id = db.Column(db.Integer, nullable=False, index=True)
    vehicle_type_id = db.Column(db.Integer, nullable=False, index=True)
    vehicle_number = db.Column(db.String(50), nullable=True, index=True)
    is_primary = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(20), nullable=False, default=DriverRecordStatus.ACTIVE.value, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["driver_id", "organization_id"],
            ["driver_master.id", "driver_master.organization_id"],
            name="fk_driver_vehicle_driver_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["vehicle_type_id", "organization_id"],
            ["vehicle_type_master.id", "vehicle_type_master.organization_id"],
            name="fk_driver_vehicle_vtype_org",
            ondelete="RESTRICT",
        ),
        Index("ix_driver_vehicle_org_driver", "organization_id", "driver_id"),
        Index("ix_driver_vehicle_org_vtype", "organization_id", "vehicle_type_id"),
    )

    driver = db.relationship(
        "DriverMaster",
        back_populates="vehicles",
        foreign_keys=[driver_id, organization_id],
        overlaps="vehicles,vehicle_type",
    )
    vehicle_type = db.relationship(
        "VehicleTypeMaster",
        foreign_keys=[vehicle_type_id, organization_id],
        overlaps="drivers,driver,vehicles",
    )
    creator = db.relationship("Employee", foreign_keys=[created_by])

    def __repr__(self):
        return f"<DriverVehicle driver={self.driver_id} type={self.vehicle_type_id} num={self.vehicle_number}>"


class OrderDriverAssignmentHistory(db.Model):
    """Immutable audit log of OMS order driver assignments and reassignments."""
    __tablename__ = "order_driver_assignment_history"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_id = db.Column(db.Integer, nullable=False, index=True)
    consignment_id = db.Column(db.Integer, nullable=True, index=True)
    driver_id = db.Column(db.Integer, nullable=False, index=True)
    previous_driver_id = db.Column(db.Integer, nullable=True, index=True)

    # Immutable snapshots preserving historical order visibility
    driver_code = db.Column(db.String(30), nullable=True)
    driver_name = db.Column(db.String(120), nullable=False)
    driver_phone = db.Column(db.String(20), nullable=False)
    vehicle_type_name = db.Column(db.String(100), nullable=False)
    vehicle_number = db.Column(db.String(50), nullable=True)

    assignment_action = db.Column(db.String(30), nullable=False, default="ASSIGNED")
    remarks = db.Column(db.Text, nullable=True)
    assigned_by_id = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True)
    assigned_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_driver_hist_order_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["driver_id", "organization_id"],
            ["driver_master.id", "driver_master.organization_id"],
            name="fk_driver_hist_driver_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["previous_driver_id", "organization_id"],
            ["driver_master.id", "driver_master.organization_id"],
            name="fk_driver_hist_prev_driver_org",
            ondelete="RESTRICT",
        ),
        Index("ix_driver_hist_order_org", "organization_id", "order_id", "assigned_at"),
    )

    order = db.relationship("OrderMaster", back_populates="driver_assignments", overlaps="driver_assignments")
    driver = db.relationship(
        "DriverMaster",
        back_populates="assignments",
        foreign_keys=[driver_id, organization_id],
        overlaps="assignments,driver_assignments,order",
    )
    previous_driver = db.relationship(
        "DriverMaster",
        foreign_keys=[previous_driver_id, organization_id],
        overlaps="driver,assignments,order,driver_assignments",
    )
    assigned_by = db.relationship("Employee", foreign_keys=[assigned_by_id])

    def __repr__(self):
        return f"<OrderDriverAssignmentHistory order={self.order_id} driver={self.driver_id} {self.assignment_action}>"


@event.listens_for(OrderDriverAssignmentHistory, "before_update")
def _prevent_driver_assignment_history_update(mapper, connection, target):
    raise ImmutableModelError("OrderDriverAssignmentHistory records are immutable and cannot be updated.")


@event.listens_for(OrderDriverAssignmentHistory, "before_delete")
def _prevent_driver_assignment_history_delete(mapper, connection, target):
    raise ImmutableModelError("OrderDriverAssignmentHistory records are immutable and cannot be deleted.")


class OrderFeedbackCompliance(db.Model):
    """Structured customer feedback, complaints, escalations, and compliance checks per order."""
    __tablename__ = "order_feedback_compliance"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_id = db.Column(db.Integer, nullable=False, index=True)

    entry_type = db.Column(db.String(40), nullable=False, default="CUSTOMER_FEEDBACK", index=True)
    category = db.Column(db.String(50), nullable=False, default="GENERAL", index=True)
    rating = db.Column(db.Integer, nullable=True)
    severity = db.Column(db.String(20), nullable=False, default="MEDIUM", index=True)
    compliance_status = db.Column(db.String(30), nullable=False, default="OPEN", index=True)

    subject = db.Column(db.String(200), nullable=False)
    details = db.Column(db.Text, nullable=False)
    resolution_notes = db.Column(db.Text, nullable=True)
    reported_by_name = db.Column(db.String(120), nullable=True)

    created_by_id = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True, index=True)
    resolved_by_id = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True, index=True)
    resolved_at = db.Column(db.DateTime, nullable=True)

    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_feedback_comp_order_org",
            ondelete="RESTRICT",
        ),
        Index("ix_feedback_comp_org_order_status", "organization_id", "order_id", "compliance_status"),
    )

    order = db.relationship("OrderMaster", back_populates="feedback_entries")
    created_by = db.relationship("Employee", foreign_keys=[created_by_id])
    resolved_by = db.relationship("Employee", foreign_keys=[resolved_by_id])

    def __repr__(self):
        return f"<OrderFeedbackCompliance id={self.id} order={self.order_id} type={self.entry_type} status={self.compliance_status}>"


class OrderClosureChecklist(db.Model):
    """Persisted 8-point Order Closure Checklist & sign-off verification per order."""
    __tablename__ = "order_closure_checklist"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organization.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_id = db.Column(db.Integer, nullable=False, index=True)

    all_items_delivered = db.Column(db.Boolean, default=False, nullable=False)
    delivery_proof_recorded = db.Column(db.Boolean, default=False, nullable=False)
    unloading_complete = db.Column(db.Boolean, default=False, nullable=False)
    fitting_complete = db.Column(db.Boolean, default=False, nullable=False)
    payment_satisfied = db.Column(db.Boolean, default=False, nullable=False)
    complaints_resolved = db.Column(db.Boolean, default=False, nullable=False)
    feedback_recorded = db.Column(db.Boolean, default=False, nullable=False)
    tasks_docs_complete = db.Column(db.Boolean, default=False, nullable=False)

    closure_remarks = db.Column(db.Text, nullable=True)
    closed_by_id = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True, index=True)
    closed_at = db.Column(db.DateTime, nullable=True)
    updated_by_id = db.Column(db.Integer, db.ForeignKey("employee.id", ondelete="RESTRICT"), nullable=True, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "organization_id"],
            ["order_master.id", "order_master.organization_id"],
            name="fk_closure_chk_order_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("order_id", name="uq_closure_chk_order_id"),
        Index("ix_closure_chk_org_order", "organization_id", "order_id"),
    )

    order = db.relationship("OrderMaster", back_populates="closure_checklist")
    closed_by = db.relationship("Employee", foreign_keys=[closed_by_id])
    updated_by = db.relationship("Employee", foreign_keys=[updated_by_id])

    def __repr__(self):
        return f"<OrderClosureChecklist id={self.id} order={self.order_id}>"


# ===========================================================================
# GLASSENTIALS ACCOUNTS PORTAL MODELS (Option A — ADR-005-A1)
# All Accounts-owned tables use the `acc_` prefix inside shared `db.metadata`.
# Zero backrefs or mutations are added to CRM-owned models above.
# ===========================================================================

from sqlalchemy import CheckConstraint as _SaCheckConstraint, event as _sa_event


class AccOAuthProvider(Enum):
    GOOGLE = "google"
    MICROSOFT = "microsoft"


class AccOtpPurpose(Enum):
    PASSWORD_RESET = "password_reset"
    EMAIL_VERIFY = "email_verify"
    LOGIN_2FA = "login_2fa"


class AccOrganizationOrigin(Enum):
    CRM_LINKED = "crm_linked"
    ACCOUNTS_ONLY = "accounts_only"


class AccOrganizationStatus(Enum):
    PENDING_OWNER = "pending_owner"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class AccAccountingMethod(Enum):
    ACCRUAL = "accrual"
    CASH = "cash"


class AccOrgRole(Enum):
    OWNER = "owner"
    ADMIN = "admin"
    ACCOUNTANT = "accountant"
    FINANCE_EXECUTIVE = "finance_executive"
    VIEWER = "viewer"


class AccRequestedRole(Enum):
    ADMIN = "admin"
    ACCOUNTANT = "accountant"
    FINANCE_EXECUTIVE = "finance_executive"
    VIEWER = "viewer"


class AccMemberStatus(Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REMOVED = "removed"


class AccInvitationPurpose(Enum):
    MEMBER_JOIN = "member_join"
    DESIGNATED_OWNER = "designated_owner"


class AccActivationRequestStatus(Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class AccHandoffType(Enum):
    PATH_A_ACTIVATE = "path_a_activate"
    PATH_B_APPROVE = "path_b_approve"
    SSO_LAUNCH = "sso_launch"


class AccUser(db.Model, UserMixin):
    """Independent identity master for GlassEntials Accounts (ADR-002)."""

    __tablename__ = "acc_user"

    id = db.Column(db.Integer, primary_key=True)
    crm_user_id = db.Column(
        db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), nullable=False)
    phone_e164 = db.Column(db.String(20), nullable=True)
    password_hash = db.Column(db.String(255), nullable=True)
    email_verified_at = db.Column(db.DateTime, nullable=True)
    phone_verified_at = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(
        db.Boolean, nullable=False, default=True, server_default=db.text("1")
    )
    two_fa_enabled = db.Column(
        db.Boolean, nullable=False, default=False, server_default=db.text("0")
    )
    token_version = db.Column(
        db.Integer, nullable=False, default=1, server_default=db.text("1")
    )
    last_login_at = db.Column(db.DateTime, nullable=True)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("email", name="uq_acc_user_email"),
        UniqueConstraint("phone_e164", name="uq_acc_user_phone_e164"),
        UniqueConstraint("crm_user_id", name="uq_acc_user_crm_user_id"),
        Index("ix_acc_user_active", "is_active"),
    )

    crm_user = db.relationship("User", foreign_keys=[crm_user_id], viewonly=True)
    oauth_identities = db.relationship(
        "AccOAuthIdentity",
        foreign_keys="AccOAuthIdentity.acc_user_id",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    otp_records = db.relationship(
        "AccPasswordResetOtp",
        foreign_keys="AccPasswordResetOtp.acc_user_id",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    memberships = db.relationship(
        "AccOrgMember",
        foreign_keys="AccOrgMember.acc_user_id",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    @validates("email")
    def _normalize_email(self, key, value):
        return value.strip().lower() if isinstance(value, str) else value

    @validates("phone_e164")
    def _normalize_blank_phone(self, key, value):
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    def __repr__(self):
        return f"<AccUser id={self.id} email={self.email}>"


class AccOAuthIdentity(db.Model):
    """Links Google and Microsoft Entra ID subjects to an AccUser (ADR-008)."""

    __tablename__ = "acc_oauth_identity"

    id = db.Column(db.Integer, primary_key=True)
    acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="CASCADE"), nullable=False
    )
    provider = db.Column(
        db.Enum(AccOAuthProvider, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    provider_subject_id = db.Column(db.String(255), nullable=False)
    provider_email = db.Column(db.String(150), nullable=False)
    email_verified = db.Column(
        db.Boolean, nullable=False, default=False, server_default=db.text("0")
    )
    linked_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    last_used_at = db.Column(db.DateTime, nullable=True)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("provider", "provider_subject_id", name="uq_acc_oauth_provider_sub"),
        UniqueConstraint("acc_user_id", "provider", name="uq_acc_oauth_user_provider"),
        Index("ix_acc_oauth_user", "acc_user_id"),
    )

    user = db.relationship("AccUser", foreign_keys=[acc_user_id], back_populates="oauth_identities")


class AccPasswordResetOtp(db.Model):
    """Keyed HMAC-SHA256 Email OTP tokens for verify, password reset, and 2FA (ADR-009)."""

    __tablename__ = "acc_password_reset_otp"

    id = db.Column(db.Integer, primary_key=True)
    acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="CASCADE"), nullable=False
    )
    purpose = db.Column(
        db.Enum(AccOtpPurpose, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    email = db.Column(db.String(150), nullable=False)
    otp_nonce = db.Column(db.String(32), nullable=False)
    otp_hash = db.Column(db.String(64), nullable=False)
    attempt_count = db.Column(
        db.Integer, nullable=False, default=0, server_default=db.text("0")
    )
    max_attempts = db.Column(
        db.Integer, nullable=False, default=5, server_default=db.text("5")
    )
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)
    invalidated_at = db.Column(db.DateTime, nullable=True)
    created_ip = db.Column(db.String(45), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        Index(
            "ix_acc_otp_lookup",
            "acc_user_id",
            "purpose",
            "used_at",
            "invalidated_at",
        ),
        Index("ix_acc_otp_email_created", "email", "created_at"),
    )

    user = db.relationship("AccUser", foreign_keys=[acc_user_id], back_populates="otp_records")

    @validates("email")
    def _normalize_email(self, key, value):
        return value.strip().lower() if isinstance(value, str) else value


class AccOrganization(db.Model):
    """Accounts tenant master supporting crm_linked and accounts_only businesses (ADR-001)."""

    __tablename__ = "acc_organization"

    id = db.Column(db.Integer, primary_key=True)
    crm_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organization.id", ondelete="RESTRICT"),
        nullable=True,
    )
    name = db.Column(db.String(150), nullable=False)
    legal_name = db.Column(db.String(200), nullable=True)
    slug = db.Column(db.String(140), nullable=False)
    acc_code = db.Column(db.String(16), nullable=False)
    origin = db.Column(
        db.Enum(AccOrganizationOrigin, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    status = db.Column(
        db.Enum(AccOrganizationStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=AccOrganizationStatus.PENDING_OWNER,
        server_default=db.text("'pending_owner'"),
    )
    gstin = db.Column(db.String(15), nullable=True)
    pan = db.Column(db.String(10), nullable=True)
    address = db.Column(db.String(500), nullable=True)
    state_name = db.Column(db.String(100), nullable=True)
    state_code = db.Column(db.String(5), nullable=True)
    logo_filename = db.Column(db.String(255), nullable=True)
    created_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="RESTRICT"), nullable=False
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )
    archived_at = db.Column(db.DateTime, nullable=True)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("crm_organization_id", name="uq_acc_org_crm_org_id"),
        UniqueConstraint("slug", name="uq_acc_org_slug"),
        UniqueConstraint("acc_code", name="uq_acc_org_code"),
        Index("ix_acc_org_status", "status"),
        Index("ix_acc_org_origin", "origin"),
    )

    crm_organization = db.relationship(
        "Organization", foreign_keys=[crm_organization_id], viewonly=True
    )
    created_by = db.relationship("AccUser", foreign_keys=[created_by_acc_user_id])
    workspace = db.relationship(
        "AccOrgWorkspace",
        back_populates="organization",
        uselist=False,
        cascade="all, delete-orphan",
    )
    members = db.relationship(
        "AccOrgMember", back_populates="organization", cascade="all, delete-orphan"
    )
    invitations = db.relationship(
        "AccInvitation", back_populates="organization", cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<AccOrganization id={self.id} code={self.acc_code} status={self.status}>"


class AccOrgWorkspace(db.Model):
    """1:1 accounting configuration and CRM sync state per AccOrganization."""

    __tablename__ = "acc_org_workspace"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    fiscal_year_start_month = db.Column(
        db.SmallInteger, nullable=False, default=4, server_default=db.text("4")
    )
    base_currency = db.Column(
        db.String(3), nullable=False, default="INR", server_default=db.text("'INR'")
    )
    accounting_method = db.Column(
        db.Enum(AccAccountingMethod, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=AccAccountingMethod.ACCRUAL,
        server_default=db.text("'accrual'"),
    )
    crm_sync_enabled = db.Column(
        db.Boolean, nullable=False, default=False, server_default=db.text("0")
    )
    crm_sync_pre_suspend_enabled = db.Column(db.Boolean, nullable=True)
    crm_sync_paused_reason = db.Column(db.String(100), nullable=True)
    last_crm_sync_at = db.Column(db.DateTime, nullable=True)
    activated_at = db.Column(db.DateTime, nullable=True)
    activated_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    settings_json = db.Column(db.JSON, nullable=True)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("acc_organization_id", name="uq_acc_ws_org"),
        _SaCheckConstraint(
            "fiscal_year_start_month BETWEEN 1 AND 12",
            name="ck_acc_ws_fy_start_month",
        ),
    )

    organization = db.relationship("AccOrganization", back_populates="workspace")
    activated_by = db.relationship("AccUser", foreign_keys=[activated_by_acc_user_id])


class AccOrgMember(db.Model):
    """Many-to-many org membership preserving removal history across rejoins (ADR-003)."""

    __tablename__ = "acc_org_member"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="CASCADE"), nullable=False
    )
    role = db.Column(
        db.Enum(AccOrgRole, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    status = db.Column(
        db.Enum(AccMemberStatus, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=AccMemberStatus.ACTIVE,
        server_default=db.text("'active'"),
    )
    active_slot_sentinel = db.Column(db.SmallInteger, nullable=True)
    invited_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    removed_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    removal_reason = db.Column(db.String(255), nullable=True)
    joined_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )
    removed_at = db.Column(db.DateTime, nullable=True)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "acc_organization_id",
            "acc_user_id",
            "active_slot_sentinel",
            name="uq_acc_member_active_slot",
        ),
        _SaCheckConstraint(
            "(status IN ('active', 'suspended') AND active_slot_sentinel = 1) "
            "OR (status = 'removed' AND active_slot_sentinel IS NULL)",
            name="ck_acc_member_active_sentinel",
        ),
        Index("ix_acc_member_user_status", "acc_user_id", "status"),
        Index("ix_acc_member_org_user", "acc_organization_id", "acc_user_id"),
        Index(
            "ix_acc_member_org_role_status", "acc_organization_id", "role", "status"
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
            "mysql_row_format": "DYNAMIC",
        },
    )

    organization = db.relationship("AccOrganization", back_populates="members")
    user = db.relationship(
        "AccUser", foreign_keys=[acc_user_id], back_populates="memberships"
    )
    invited_by = db.relationship("AccUser", foreign_keys=[invited_by_acc_user_id])
    removed_by = db.relationship("AccUser", foreign_keys=[removed_by_acc_user_id])

    @staticmethod
    def compute_active_slot_sentinel(status_value):
        if isinstance(status_value, AccMemberStatus):
            norm = status_value.value
        elif status_value is None:
            norm = AccMemberStatus.ACTIVE.value
        else:
            norm = str(status_value).strip().lower()
        return 1 if norm in ("active", "suspended") else None

    def sync_active_slot_sentinel(self):
        self.active_slot_sentinel = self.compute_active_slot_sentinel(self.status)

    @validates("status")
    def _sync_sentinel_on_status(self, key, value):
        self.active_slot_sentinel = self.compute_active_slot_sentinel(value)
        return value


class AccInvitation(db.Model):
    """Single-use SHA-256 expiring invitations for members and designated owners."""

    __tablename__ = "acc_invitation"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    email = db.Column(db.String(150), nullable=False)
    role = db.Column(
        db.Enum(AccOrgRole, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    invitation_purpose = db.Column(
        db.Enum(AccInvitationPurpose, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=AccInvitationPurpose.MEMBER_JOIN,
        server_default=db.text("'member_join'"),
    )
    token_hash = db.Column(db.String(64), nullable=False)
    pending_slot_sentinel = db.Column(db.SmallInteger, nullable=True)
    invited_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    invited_by_crm_user_id = db.Column(
        db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    accepted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    expires_at = db.Column(db.DateTime, nullable=False)
    accepted_at = db.Column(db.DateTime, nullable=True)
    revoked_at = db.Column(db.DateTime, nullable=True)
    delivery_status = db.Column(
        db.String(20), nullable=False, default="pending", server_default=db.text("'pending'")
    )
    last_delivery_attempt_at = db.Column(db.DateTime, nullable=True)
    delivery_error = db.Column(db.String(255), nullable=True)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_acc_invite_token_hash"),
        UniqueConstraint(
            "acc_organization_id",
            "email",
            "pending_slot_sentinel",
            name="uq_acc_invite_pending_slot",
        ),
        _SaCheckConstraint(
            "(accepted_at IS NULL AND revoked_at IS NULL AND pending_slot_sentinel = 1) "
            "OR ((accepted_at IS NOT NULL OR revoked_at IS NOT NULL) AND pending_slot_sentinel IS NULL)",
            name="ck_acc_invite_pending_sentinel",
        ),
        Index("ix_acc_invite_org_email", "acc_organization_id", "email"),
        Index("ix_acc_invite_expires", "expires_at"),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
            "mysql_row_format": "DYNAMIC",
        },
    )

    organization = db.relationship("AccOrganization", back_populates="invitations")
    invited_by_acc_user = db.relationship(
        "AccUser", foreign_keys=[invited_by_acc_user_id]
    )
    invited_by_crm_user = db.relationship(
        "User", foreign_keys=[invited_by_crm_user_id], viewonly=True
    )
    accepted_by_acc_user = db.relationship(
        "AccUser", foreign_keys=[accepted_by_acc_user_id]
    )

    @staticmethod
    def compute_pending_slot_sentinel(accepted_at, revoked_at):
        return 1 if (accepted_at is None and revoked_at is None) else None

    def sync_pending_slot_sentinel(self):
        self.pending_slot_sentinel = self.compute_pending_slot_sentinel(
            self.accepted_at, self.revoked_at
        )

    @validates("accepted_at", "revoked_at")
    def _sync_sentinel_on_resolution(self, key, value):
        acc_at = value if key == "accepted_at" else self.accepted_at
        rev_at = value if key == "revoked_at" else self.revoked_at
        self.pending_slot_sentinel = self.compute_pending_slot_sentinel(acc_at, rev_at)
        return value

    @validates("email")
    def _normalize_email(self, key, value):
        return value.strip().lower() if isinstance(value, str) else value


class AccActivationRequest(db.Model):
    """Path B staff/accountant CRM organization activation requests (ADR-004)."""

    __tablename__ = "acc_activation_request"

    id = db.Column(db.Integer, primary_key=True)
    crm_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organization.id", ondelete="RESTRICT"),
        nullable=False,
    )
    requester_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="CASCADE"), nullable=False
    )
    requested_role = db.Column(
        db.Enum(
            AccRequestedRole,
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=AccRequestedRole.ACCOUNTANT,
        server_default=db.text("'accountant'"),
    )
    requester_note = db.Column(db.Text, nullable=True)
    status = db.Column(
        db.Enum(
            AccActivationRequestStatus, values_callable=lambda x: [e.value for e in x]
        ),
        nullable=False,
        default=AccActivationRequestStatus.PENDING,
        server_default=db.text("'pending'"),
    )
    pending_req_sentinel = db.Column(db.SmallInteger, nullable=True)
    reviewed_by_crm_user_id = db.Column(
        db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    designated_owner_email = db.Column(db.String(150), nullable=True)
    review_note = db.Column(db.Text, nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    fulfilled_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "crm_organization_id",
            "requester_acc_user_id",
            "pending_req_sentinel",
            name="uq_acc_act_req_pending",
        ),
        _SaCheckConstraint(
            "(status = 'pending' AND pending_req_sentinel = 1) "
            "OR (status <> 'pending' AND pending_req_sentinel IS NULL)",
            name="ck_acc_act_req_pending_sentinel",
        ),
        Index("ix_acc_act_req_crm_org_status", "crm_organization_id", "status"),
        Index("ix_acc_act_req_requester", "requester_acc_user_id", "status"),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
            "mysql_row_format": "DYNAMIC",
        },
    )

    crm_organization = db.relationship(
        "Organization", foreign_keys=[crm_organization_id], viewonly=True
    )
    requester = db.relationship("AccUser", foreign_keys=[requester_acc_user_id])
    reviewed_by_crm_user = db.relationship(
        "User", foreign_keys=[reviewed_by_crm_user_id], viewonly=True
    )

    @staticmethod
    def compute_pending_req_sentinel(status_value):
        if isinstance(status_value, AccActivationRequestStatus):
            norm = status_value.value
        elif status_value is None:
            norm = AccActivationRequestStatus.PENDING.value
        else:
            norm = str(status_value).strip().lower()
        return 1 if norm == "pending" else None

    def sync_pending_req_sentinel(self):
        self.pending_req_sentinel = self.compute_pending_req_sentinel(self.status)

    @validates("status")
    def _sync_sentinel_on_status(self, key, value):
        self.pending_req_sentinel = self.compute_pending_req_sentinel(value)
        return value

    @validates("designated_owner_email")
    def _normalize_email(self, key, value):
        return value.strip().lower() if isinstance(value, str) else value


@_sa_event.listens_for(AccOrgMember, "init")
def _acc_org_member_init_sentinel(target, args, kwargs):
    target.active_slot_sentinel = AccOrgMember.compute_active_slot_sentinel(
        kwargs.get("status", AccMemberStatus.ACTIVE)
    )


@_sa_event.listens_for(AccOrgMember, "before_insert")
@_sa_event.listens_for(AccOrgMember, "before_update")
def _acc_org_member_sync_sentinel(mapper, connection, target):
    target.sync_active_slot_sentinel()


@_sa_event.listens_for(AccInvitation, "init")
def _acc_invitation_init_sentinel(target, args, kwargs):
    target.pending_slot_sentinel = AccInvitation.compute_pending_slot_sentinel(
        kwargs.get("accepted_at"), kwargs.get("revoked_at")
    )


@_sa_event.listens_for(AccInvitation, "before_insert")
@_sa_event.listens_for(AccInvitation, "before_update")
def _acc_invitation_sync_sentinel(mapper, connection, target):
    target.sync_pending_slot_sentinel()


@_sa_event.listens_for(AccActivationRequest, "init")
def _acc_activation_request_init_sentinel(target, args, kwargs):
    target.pending_req_sentinel = AccActivationRequest.compute_pending_req_sentinel(
        kwargs.get("status", AccActivationRequestStatus.PENDING)
    )


@_sa_event.listens_for(AccActivationRequest, "before_insert")
@_sa_event.listens_for(AccActivationRequest, "before_update")
def _acc_activation_request_sync_sentinel(mapper, connection, target):
    target.sync_pending_req_sentinel()


class AccHandoffNonce(db.Model):
    """Single-use replay guard for HMAC-SHA256 signed CRM handoff tokens (ADR-004)."""

    __tablename__ = "acc_handoff_nonce"

    id = db.Column(db.Integer, primary_key=True)
    jti = db.Column(db.String(64), nullable=False)
    handoff_type = db.Column(
        db.Enum(AccHandoffType, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    crm_organization_id = db.Column(db.Integer, nullable=False)
    crm_user_id = db.Column(db.Integer, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    consumed_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("jti", name="uq_acc_handoff_jti"),
        Index("ix_acc_handoff_expires", "expires_at"),
    )


class AccAuditLog(db.Model):
    """Append-only immutable audit trail for Accounts security and governance."""

    __tablename__ = "acc_audit_log"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(db.Integer, nullable=True)
    actor_acc_user_id = db.Column(db.Integer, nullable=True)
    actor_crm_user_id = db.Column(db.Integer, nullable=True)
    event_type = db.Column(db.String(80), nullable=False)
    entity_type = db.Column(db.String(80), nullable=True)
    entity_id = db.Column(db.String(64), nullable=True)
    summary = db.Column(db.String(255), nullable=False)
    meta_json = db.Column(db.JSON, nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_acc_audit_org_created", "acc_organization_id", "created_at"),
        Index("ix_acc_audit_event", "event_type", "created_at"),
    )


class AccQuotationInvoiceLink(db.Model):
    """Links converted CRM/Accounts Quotations to Invoices without duplicating records."""

    __tablename__ = "acc_quotation_invoice_link"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    crm_organization_id = db.Column(db.Integer, nullable=False)
    quotation_id = db.Column(db.Integer, nullable=False)
    invoice_id = db.Column(db.Integer, nullable=False)
    converted_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes = db.Column(db.String(500), nullable=True)
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("invoice_id", name="uq_acc_qi_link_invoice"),
        Index("ix_acc_qi_link_org_quote", "acc_organization_id", "quotation_id"),
    )


class AccInvoicePaymentAllocation(db.Model):
    """Supports partial/multi-invoice allocations & advances from Payments to Invoices."""

    __tablename__ = "acc_invoice_payment_allocation"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    crm_organization_id = db.Column(db.Integer, nullable=False)
    payment_id = db.Column(db.Integer, nullable=False)
    invoice_id = db.Column(db.Integer, nullable=True)
    allocated_amount = db.Column(db.Numeric(12, 2), nullable=False)
    payment_method = db.Column(db.String(24), nullable=True)
    reference_number = db.Column(db.String(100), nullable=True)
    is_advance = db.Column(db.Boolean, default=False, nullable=False)
    notes = db.Column(db.String(500), nullable=True)
    created_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_acc_ipa_org_inv", "acc_organization_id", "invoice_id"),
        Index("ix_acc_ipa_org_pay", "acc_organization_id", "payment_id"),
    )


class AccPaymentDetail(db.Model):
    """Extended Accounts Portal metadata (NEFT/RTGS/IMPS method, customer link, advance flag) per Payment."""

    __tablename__ = "acc_payment_detail"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    crm_organization_id = db.Column(db.Integer, nullable=False)
    payment_id = db.Column(db.Integer, nullable=False)
    customer_id = db.Column(db.Integer, nullable=True)
    payment_method = db.Column(db.String(24), nullable=True)
    is_advance = db.Column(db.Boolean, default=False, nullable=False)
    created_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_deleted = db.Column(
        db.Boolean, default=False, server_default=db.text("0"), nullable=False
    )
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("payment_id", name="uq_acc_pay_detail_payment"),
        Index("ix_acc_pay_detail_org", "acc_organization_id", "crm_organization_id"),
    )


class AccClient(db.Model):
    """Accounts-owned client directory record created inside Accounts Portal."""

    __tablename__ = "acc_client"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    crm_organization_id = db.Column(db.Integer, nullable=True)
    company_name = db.Column(db.String(200), nullable=True)
    contact_name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(30), nullable=True)
    email = db.Column(db.String(120), nullable=True)
    gstin = db.Column(db.String(20), nullable=True)
    pan = db.Column(db.String(15), nullable=True)
    address = db.Column(db.String(500), nullable=True)
    city = db.Column(db.String(100), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    pincode = db.Column(db.String(20), nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_acc_client_org_active", "acc_organization_id", "is_active"),
    )


class AccBankAccount(db.Model):
    """Accounts-owned bank account details reusable across quotations and invoices."""

    __tablename__ = "acc_bank_account"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    crm_organization_id = db.Column(db.Integer, nullable=True)
    bank_name = db.Column(db.String(150), nullable=False)
    account_number = db.Column(db.String(60), nullable=False)
    ifsc_code = db.Column(db.String(30), nullable=True)
    branch = db.Column(db.String(150), nullable=True)
    beneficiary_name = db.Column(db.String(150), nullable=True)
    account_type = db.Column(db.String(40), default="Current", nullable=True)
    is_default = db.Column(db.Boolean, default=False, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_acc_bank_account_org_active", "acc_organization_id", "is_active"),
    )


class AccUpiAccount(db.Model):
    """Accounts-owned UPI payment handles reusable across quotations and invoices."""

    __tablename__ = "acc_upi_account"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    crm_organization_id = db.Column(db.Integer, nullable=True)
    upi_id = db.Column(db.String(120), nullable=False)
    label = db.Column(db.String(120), nullable=True)
    let_pay_any_amount = db.Column(db.Boolean, default=True, nullable=False)
    is_default = db.Column(db.Boolean, default=False, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_acc_upi_account_org_active", "acc_organization_id", "is_active"),
    )


class AccQuotationTerm(db.Model):
    """Accounts-owned numbered/grouped Terms & Conditions stored per quotation or as org defaults."""

    __tablename__ = "acc_quotation_term"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
    )
    crm_organization_id = db.Column(db.Integer, nullable=True)
    quotation_id = db.Column(db.Integer, nullable=True)
    group_name = db.Column(db.String(150), nullable=True)
    term_text = db.Column(db.Text, nullable=False)
    sort_order = db.Column(db.Integer, default=0, nullable=False)
    is_default = db.Column(db.Boolean, default=False, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    is_deleted = db.Column(db.Boolean, default=False, nullable=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by_acc_user_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_user.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_acc_quotation_term_org_active", "acc_organization_id", "is_active"),
        Index("ix_acc_quotation_term_quotation", "quotation_id", "sort_order"),
    )


class AccAdditionalCharge(db.Model):
    """Organization-scoped reusable Additional Charge Services for Quotations & Invoices."""

    __tablename__ = "acc_additional_charge"

    id = db.Column(db.Integer, primary_key=True)
    acc_organization_id = db.Column(
        db.Integer,
        db.ForeignKey("acc_organization.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    crm_organization_id = db.Column(db.Integer, nullable=True, index=True)
    name = db.Column(db.String(100), nullable=False)
    default_amount = db.Column(db.Float, nullable=False, default=0.0)
    unit_type = db.Column(db.String(20), nullable=False, default="flat")
    sac_hsn_code = db.Column(db.String(30), nullable=True)
    gst_rate = db.Column(db.Float, nullable=False, default=18.0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False, index=True)
    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    created_by_acc_user_id = db.Column(
        db.Integer, db.ForeignKey("acc_user.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    __table_args__ = (
        Index("ix_acc_add_chg_org_active", "acc_organization_id", "is_active"),
    )
