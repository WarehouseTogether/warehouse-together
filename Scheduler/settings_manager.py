from copy import deepcopy
import os
from pathlib import Path
import logging

# Load environment variables
try:
    from dotenv import load_dotenv
    # Look for .env file in parent directory (project root)
    project_root = Path(__file__).resolve().parent.parent
    env_file = project_root / '.env'
    if env_file.exists():
        load_dotenv(env_file)
except ImportError:
    # python-dotenv not available, rely on system environment variables
    pass

# Get configurable web app port
WEB_APP_PORT = int(os.getenv('WEB_APP_PORT', '5002'))

logger = logging.getLogger(__name__)


def replace_setting_definition(settings, setting_key, definition):
    """Return a detached settings mapping with one definition replaced."""
    updated = deepcopy(settings) if isinstance(settings, dict) else {}
    updated[setting_key] = deepcopy(definition)
    return updated


def replace_setting_value(settings, setting_key, value):
    """Return a detached settings mapping with one nested value replaced."""
    updated = deepcopy(settings) if isinstance(settings, dict) else {}
    if setting_key not in updated or not isinstance(updated[setting_key], dict):
        raise KeyError(setting_key)
    definition = deepcopy(updated[setting_key])
    definition["value"] = value
    updated[setting_key] = definition
    return updated

class SchedulerSettingsManager:
    """Settings manager for scheduler tasks, similar to handset SettingsManager."""
    
    def __init__(self, job_id: str):
        self.job_id = job_id
        self.settings = {}
        self.interval_seconds = None  # the job's own schedule interval, when known
        self._load_settings()
    
    def _load_settings(self):
        """Load settings from the database for this job."""
        try:
            # Import here to avoid circular imports
            from Scheduler.models import ScheduledJob
            job = ScheduledJob.query.filter_by(id=self.job_id).first()
            if job is not None and getattr(job, "seconds", None):
                self.interval_seconds = int(job.seconds)
            if job and job.settings:
                self.settings = deepcopy(job.settings)
                logger.debug(f"Loaded settings for job {self.job_id}: {self.settings}")
            else:
                self.settings = {}
                logger.debug(f"No settings found for job {self.job_id}")
        except Exception as e:
            logger.error(f"Error loading settings for job {self.job_id}: {e}")
            self.settings = {}
    
    def get(self, setting_key, default=None, description=None, type=None, options=None):
        """
        Get a setting value, creating it if it doesn't exist.
        
        Args:
            setting_key: The key for the setting
            default: Default value if setting doesn't exist
            description: Description for the setting (used when creating)
            type: Type of the setting (String, Boolean, Integer)
        
        Returns:
            The setting value or default if not found
        """
        setting = self.settings.get(setting_key)
        if setting is not None:
            value = setting.get("value", default)
            logger.debug(f"Setting retrieved for {self.job_id}.{setting_key}: {value}")
            return value
        else:
            # Setting doesn't exist, create it
            logger.info(f"Setting {setting_key} not found for job {self.job_id}, creating with default: {default}")
            self._create_setting(setting_key, default, description, type, options)
            return default
    
    def _create_setting(self, setting_key, default, description, setting_type, options=None):
        """Create a new setting for this job."""
        try:
            from Scheduler.models import ScheduledJob
            from Web.database import db
            
            job = ScheduledJob.query.filter_by(id=self.job_id).first()
            if not job:
                logger.error(f"Job {self.job_id} not found, cannot create setting")
                return
            
            # Create the setting structure
            new_setting = {
                "default": default,
                "description": description or "",
                "type": setting_type if setting_type else "String",
                "value": default
            }
            if options:
                new_setting["options"] = list(options)
            
            # Assign a new object so SQLAlchemy's JSON change tracking always
            # sees the update, including nested setting values.
            updated_settings = replace_setting_definition(job.settings, setting_key, new_setting)
            job.settings = updated_settings
            self.settings = deepcopy(updated_settings)
            
            # Save to database
            db.session.commit()
            
            logger.info(f"Created new setting {setting_key} for job {self.job_id}")
            
        except Exception as e:
            logger.error(f"Error creating setting {setting_key} for job {self.job_id}: {e}")
    
    def set(self, setting_key, value):
        """Set a setting value."""
        try:
            from Scheduler.models import ScheduledJob
            from Web.database import db
            
            job = ScheduledJob.query.filter_by(id=self.job_id).first()
            if not job:
                logger.error(f"Job {self.job_id} not found, cannot set setting")
                return
            
            if isinstance(job.settings, dict) and setting_key in job.settings:
                updated_settings = replace_setting_value(job.settings, setting_key, value)
                job.settings = updated_settings
                self.settings = deepcopy(updated_settings)
                db.session.commit()
                logger.debug(f"Updated setting {setting_key} for job {self.job_id} to: {value}")
            else:
                logger.warning(f"Setting {setting_key} does not exist for job {self.job_id}")
                
        except Exception as e:
            logger.error(f"Error setting {setting_key} for job {self.job_id}: {e}") 
