"""Import every model so SQLAlchemy metadata (and Alembic) sees all tables."""

from app.advisor.models import AdvisorConversation, AdvisorMessage, AdvisorToolCall  # noqa: F401
from app.analytics.models import AiSuggestion  # noqa: F401
from app.companies.models import BoardMember, Company, CompanyFinancials, OwnershipEvent  # noqa: F401
from app.core.models import (  # noqa: F401
    AuditEvent,
    DashboardPref,
    FiscalYear,
    GovernmentProfile,
    ModuleState,
    Notification,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    User,
    UserSession,
)
from app.finance.models import BudgetLine, MonthlySpend, Revenue  # noqa: F401
from app.hr.models import (  # noqa: F401
    Applicant,
    AttendanceRecord,
    Employee,
    EmploymentHistory,
    Evaluation,
    LeaveRequest,
    PayrollLine,
    PayrollRun,
    Position,
    Vacancy,
)
from app.judiciary.models import CourtCase, Hearing, Judgment, JudgmentCorrection, Regulation  # noqa: F401
from app.memory.models import Decision, DecisionLink, DecisionOutcome, Directive, HandoverBrief, Lesson  # noqa: F401
from app.ops.models import (  # noqa: F401
    District,
    Facility,
    Incident,
    IncidentLink,
    IncidentUpdate,
    ServiceRequest,
    ServiceType,
    Violation,
)
from app.org.models import OrgUnit, OrgUnitHistory, OrgUnitType  # noqa: F401
from app.oversight.models import AuditFinding, FindingResponse, IntegrityReport, InterestDeclaration  # noqa: F401
from app.police.models import PatrolShift, SafetyReport  # noqa: F401
from app.portal.models import Appointment, AppointmentSlot, Citizen, CitizenSession, Payment  # noqa: F401
from app.procurement.models import (  # noqa: F401
    Asset,
    Bid,
    Commitment,
    Contract,
    ContractPayment,
    PurchaseRequest,
    Tender,
    Vendor,
)
from app.projects.models import Project  # noqa: F401
from app.reports.models import GeneratedReport, ReportSchedule  # noqa: F401
from app.restructuring.models import RestructuringOperation, RestructuringPlan  # noqa: F401
from app.simulator.models import Scenario  # noqa: F401
from app.workflow.models import Case, CaseAttachment, CaseEvent, WorkflowDefinition  # noqa: F401
