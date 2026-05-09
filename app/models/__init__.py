# Models package — import all models here so that
# Flask-Migrate can auto-detect them.

from app.models.user import EmergencyContact, User  # noqa: F401
from app.models.alert import Alert, AlertEscalation, AlertLog  # noqa: F401
from app.models.location import LocationPing  # noqa: F401
from app.models.risk import RiskScore  # noqa: F401
