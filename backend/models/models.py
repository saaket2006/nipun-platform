import datetime
import hashlib
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Float, Boolean, Enum as SQLEnum, JSON, UniqueConstraint, event
from sqlalchemy.orm import relationship, synonym
from backend.database.database import Base
from backend.models.enums import UserRole, CompanyType, ResumeStatus


def compute_jd_content_hash(description: str) -> str:
    """Computes a deterministic SHA-256 hex digest of a stripped job description."""
    normalized = (description or "").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    firebase_uid = Column(String(128), unique=True, index=True, nullable=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=True)
    role = Column(SQLEnum(UserRole, native_enum=False), nullable=True, default=UserRole.UNASSIGNED)
    profile_completed = Column(Boolean, default=False, nullable=False)
    display_name = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    # Relationships
    resumes = relationship("Resume", back_populates="candidate", cascade="all, delete-orphan")
    job_descriptions = relationship("JobDescription", back_populates="owner", cascade="all, delete-orphan")
    recruiter_profile = relationship("RecruiterProfile", uselist=False, back_populates="user", cascade="all, delete-orphan")
    candidate_profile = relationship("CandidateProfile", uselist=False, back_populates="user", cascade="all, delete-orphan")
    password_reset_tokens = relationship("PasswordResetToken", back_populates="user", cascade="all, delete-orphan")
    screening_tasks = relationship("ScreeningTask", back_populates="recruiter", cascade="all, delete-orphan")

class RecruiterProfile(Base):
    __tablename__ = "recruiter_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    company_name = Column(String(255), nullable=False)
    company_type = Column(SQLEnum(CompanyType, native_enum=False), nullable=False)
    hiring_domain = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    # Relationships
    user = relationship("User", back_populates="recruiter_profile")

class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    current_status = Column(String(100), nullable=False)
    field_of_study = Column(String(255), nullable=False)
    current_domain = Column(String(255), nullable=False)
    resume_version_counter = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    # Relationships
    user = relationship("User", back_populates="candidate_profile")

class Resume(Base):
    __tablename__ = "resumes"
    __table_args__ = (
        UniqueConstraint("candidate_id", "version", name="uq_resumes_candidate_version"),
    )

    id = Column(Integer, primary_key=True, index=True)
    candidate_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    version = Column(Integer, nullable=False, default=1)
    label = Column(String(255), nullable=True)
    label_source = Column(String(50), nullable=True)
    status = Column(SQLEnum(ResumeStatus, native_enum=False), default=ResumeStatus.ACTIVE, nullable=False)
    extracted_text = Column(Text, nullable=False)
    original_filename = Column(String(255), nullable=True)
    file_type = Column(String(50), nullable=True)
    uploaded_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    # Relationships
    candidate = relationship("User", back_populates="resumes")
    scan_results = relationship("ScanResult", back_populates="resume", cascade="all, delete-orphan")

class ScoringProfile(Base):
    __tablename__ = "scoring_profiles"
    __table_args__ = (
        UniqueConstraint("name", name="uq_scoring_profiles_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    target_role = Column(String(255), nullable=True)
    experience_level = Column(String(100), nullable=True)
    domain = Column(String(100), nullable=True)
    weights = Column(JSON, nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    is_default = Column(Boolean, default=False, nullable=False)

class JobDescription(Base):
    __tablename__ = "job_descriptions"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(255), nullable=False)
    name = synonym("title")
    subtitle = Column(String(255), nullable=True)
    description = Column(Text, nullable=False)
    company = Column(String(255), nullable=True)
    optional_notes = Column(Text, nullable=True)
    content_hash = Column(String(64), nullable=True, index=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=True)
    is_archived = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    # Relationships
    owner = relationship("User", back_populates="job_descriptions")
    scan_results = relationship("ScanResult", back_populates="job_description")
    snapshots = relationship("JobDescriptionSnapshot", back_populates="job_description")


@event.listens_for(JobDescription, "before_insert")
@event.listens_for(JobDescription, "before_update")
def _populate_jd_content_hash(mapper, connection, target):
    target.content_hash = compute_jd_content_hash(target.description)


class JobDescriptionSnapshot(Base):
    __tablename__ = "job_description_snapshots"

    id = Column(Integer, primary_key=True, index=True)
    job_description_id = Column(Integer, ForeignKey("job_descriptions.id", ondelete="SET NULL"), nullable=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(255), nullable=False)
    subtitle = Column(String(255), nullable=True)
    description = Column(Text, nullable=False)
    company = Column(String(255), nullable=True)
    optional_notes = Column(Text, nullable=True)
    content_hash = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    # Relationships
    job_description = relationship("JobDescription", back_populates="snapshots")
    owner = relationship("User")
    scan_results = relationship("ScanResult", back_populates="job_description_snapshot")


class ScanResult(Base):
    __tablename__ = "scan_results"

    id = Column(Integer, primary_key=True, index=True)
    resume_id = Column(Integer, ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False, index=True)
    job_description_id = Column(Integer, ForeignKey("job_descriptions.id", ondelete="SET NULL"), nullable=True, index=True)
    job_description_snapshot_id = Column(Integer, ForeignKey("job_description_snapshots.id", ondelete="SET NULL"), nullable=True, index=True)
    ats_score = Column(Float, nullable=False)
    analysis_metadata = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    # Relationships
    resume = relationship("Resume", back_populates="scan_results")
    job_description = relationship("JobDescription", back_populates="scan_results")
    job_description_snapshot = relationship("JobDescriptionSnapshot", back_populates="scan_results")

class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    is_used = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    # Relationships
    user = relationship("User", back_populates="password_reset_tokens")

class ScreeningTask(Base):
    __tablename__ = "screening_tasks"

    id = Column(Integer, primary_key=True, index=True)
    recruiter_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(255), nullable=False)
    job_description = Column(Text, nullable=False)
    resume_count = Column(Integer, nullable=False, default=0)
    ranked_results = Column(JSON, nullable=False)
    status = Column(String(32), nullable=False, default="completed", server_default="completed", index=True)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    max_attempts = Column(Integer, nullable=False, default=3, server_default="3")
    error_message = Column(Text, nullable=True)
    correlation_id = Column(String(64), nullable=True, index=True)
    jd_id = Column(Integer, ForeignKey("job_descriptions.id", ondelete="SET NULL"), nullable=True)
    profile_id = Column(Integer, nullable=True)
    custom_scoring_config = Column(JSON, nullable=True)
    task_payload = Column(JSON, nullable=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    locked_until = Column(DateTime, nullable=True, index=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    # Relationships
    recruiter = relationship("User", back_populates="screening_tasks")
