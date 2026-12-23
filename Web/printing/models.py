"""Database models for printer configuration and print jobs."""

import base64

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from Web.database import db
from Web.models import SCHEMA_ENGINE


class Printer(db.Model):
    """Physical or virtual printer configuration."""

    __tablename__ = "printer"
    __table_args__ = {"schema": SCHEMA_ENGINE}

    id = Column(Integer, primary_key=True)
    code = Column(String(50), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    description = Column(Text)
    kind = Column(String(20), nullable=False)
    connection_type = Column(String(20), nullable=False)
    host = Column(String(255))
    port = Column(Integer)
    queue_name = Column(String(100))
    driver = Column(String(50), nullable=False)
    dpi = Column(Integer)
    media_width_mm = Column(Numeric(8, 2))
    media_height_mm = Column(Numeric(8, 2))
    is_active = Column(Boolean, nullable=False, default=True)
    settings = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)

    jobs = relationship("PrintJob", back_populates="printer")

    def __repr__(self):
        return f"<Printer {self.code}>"

    def to_dict(self):
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "description": self.description,
            "kind": self.kind,
            "connection_type": self.connection_type,
            "host": self.host,
            "port": self.port,
            "queue_name": self.queue_name,
            "driver": self.driver,
            "dpi": self.dpi,
            "media_width_mm": float(self.media_width_mm) if self.media_width_mm else None,
            "media_height_mm": float(self.media_height_mm) if self.media_height_mm else None,
            "is_active": self.is_active,
            "settings": self.settings,
        }


class PrintJob(db.Model):
    """Queued or completed raw print job."""

    __tablename__ = "print_job"
    __table_args__ = {"schema": SCHEMA_ENGINE}

    id = Column(BigInteger, primary_key=True)
    job_type = Column(String(20), nullable=False, default="raw")
    content_type = Column(String(50))
    printer_id = Column(Integer, ForeignKey(f"{SCHEMA_ENGINE}.printer.id"))
    raw_content = Column(LargeBinary)
    raw_content_size = Column(Integer)
    copies = Column(Integer, nullable=False, default=1)
    priority = Column(Integer, nullable=False, default=0)
    status = Column(String(20), nullable=False, default="queued")
    scheduled_at = Column(DateTime)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    error_message = Column(Text)
    requested_by = Column(String(100))
    job_metadata = Column(JSON)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)

    printer = relationship("Printer", back_populates="jobs")

    def __repr__(self):
        return f"<PrintJob {self.id} [{self.status}]>"

    def to_dict(self, include_raw_content=False):
        result = {
            "id": self.id,
            "job_type": self.job_type,
            "content_type": self.content_type,
            "printer_id": self.printer_id,
            "printer_name": self.printer.name if self.printer else None,
            "copies": self.copies,
            "priority": self.priority,
            "status": self.status,
            "scheduled_at": self.scheduled_at.isoformat() if self.scheduled_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "error_message": self.error_message,
            "requested_by": self.requested_by,
            "metadata": self.job_metadata or None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "raw_content_size": self.raw_content_size,
        }

        if include_raw_content and self.raw_content is not None:
            try:
                result["raw_content"] = self.raw_content.decode("utf-8")
                result["raw_content_encoding"] = "utf-8"
            except UnicodeDecodeError:
                result["raw_content_base64"] = base64.b64encode(self.raw_content).decode("ascii")
                result["raw_content_encoding"] = "base64"

        return result
