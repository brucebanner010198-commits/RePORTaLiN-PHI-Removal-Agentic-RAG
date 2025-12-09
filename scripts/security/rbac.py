"""
Role-Based Access Control (RBAC)

Implements fine-grained access control for RePORTaLiN users.
Supports multiple roles with different permission levels.
"""

import sys
from pathlib import Path
from typing import Optional, Dict, Any, List, Set, Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from datetime import datetime
import hashlib
import json
import functools

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class Permission(Enum):
    """Available permissions in the system."""

    # Data permissions
    READ_DATA = auto()
    WRITE_DATA = auto()
    DELETE_DATA = auto()
    EXPORT_DATA = auto()
    UPLOAD_DATA = auto()

    # Schema permissions
    VIEW_SCHEMA = auto()
    VIEW_RAW_SCHEMA = auto()  # Variable guardrail - blocked for clinicians
    MODIFY_SCHEMA = auto()

    # Query permissions
    QUERY_BASIC = auto()
    QUERY_ADVANCED = auto()
    QUERY_RAW_SQL = auto()

    # Analysis permissions
    RUN_ANALYSIS = auto()
    RUN_CODE = auto()
    VIEW_VISUALIZATIONS = auto()
    EXPORT_VISUALIZATIONS = auto()

    # Session permissions
    CREATE_SESSION = auto()
    VIEW_OWN_SESSIONS = auto()
    VIEW_ALL_SESSIONS = auto()
    DELETE_OWN_SESSIONS = auto()
    DELETE_ALL_SESSIONS = auto()

    # Admin permissions
    MANAGE_USERS = auto()
    VIEW_AUDIT_LOGS = auto()
    CONFIGURE_SYSTEM = auto()
    VIEW_ENCRYPTED_LOGS = auto()


class Role(Enum):
    """User roles with predefined permission sets."""

    CLINICIAN = "clinician"
    ANALYST = "analyst"
    ADMIN = "admin"
    MAINTAINER = "maintainer"


# Default permissions for each role
DEFAULT_ROLE_PERMISSIONS: Dict[Role, Set[Permission]] = {
    Role.CLINICIAN: {
        Permission.READ_DATA,
        Permission.QUERY_BASIC,
        Permission.VIEW_VISUALIZATIONS,
        Permission.VIEW_SCHEMA,  # Note: NOT VIEW_RAW_SCHEMA
        Permission.CREATE_SESSION,
        Permission.VIEW_OWN_SESSIONS,
        Permission.DELETE_OWN_SESSIONS,
    },

    Role.ANALYST: {
        Permission.READ_DATA,
        Permission.WRITE_DATA,
        Permission.EXPORT_DATA,
        Permission.UPLOAD_DATA,
        Permission.VIEW_SCHEMA,
        Permission.VIEW_RAW_SCHEMA,
        Permission.QUERY_BASIC,
        Permission.QUERY_ADVANCED,
        Permission.RUN_ANALYSIS,
        Permission.RUN_CODE,
        Permission.VIEW_VISUALIZATIONS,
        Permission.EXPORT_VISUALIZATIONS,
        Permission.CREATE_SESSION,
        Permission.VIEW_OWN_SESSIONS,
        Permission.DELETE_OWN_SESSIONS,
    },

    Role.ADMIN: {
        Permission.READ_DATA,
        Permission.WRITE_DATA,
        Permission.DELETE_DATA,
        Permission.EXPORT_DATA,
        Permission.UPLOAD_DATA,
        Permission.VIEW_SCHEMA,
        Permission.VIEW_RAW_SCHEMA,
        Permission.MODIFY_SCHEMA,
        Permission.QUERY_BASIC,
        Permission.QUERY_ADVANCED,
        Permission.QUERY_RAW_SQL,
        Permission.RUN_ANALYSIS,
        Permission.RUN_CODE,
        Permission.VIEW_VISUALIZATIONS,
        Permission.EXPORT_VISUALIZATIONS,
        Permission.CREATE_SESSION,
        Permission.VIEW_OWN_SESSIONS,
        Permission.VIEW_ALL_SESSIONS,
        Permission.DELETE_OWN_SESSIONS,
        Permission.DELETE_ALL_SESSIONS,
        Permission.MANAGE_USERS,
        Permission.VIEW_AUDIT_LOGS,
        Permission.CONFIGURE_SYSTEM,
    },

    Role.MAINTAINER: {
        # Maintainers have all permissions
        perm for perm in Permission
    },
}


@dataclass
class User:
    """User entity with role and permissions."""

    user_id: str
    username: str
    role: Role

    # Additional permissions beyond role defaults
    extra_permissions: Set[Permission] = field(default_factory=set)

    # Restricted permissions (removed from role defaults)
    restricted_permissions: Set[Permission] = field(default_factory=set)

    # Session info
    created_at: datetime = field(default_factory=datetime.utcnow)
    last_login: Optional[datetime] = None

    # Metadata
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def permissions(self) -> Set[Permission]:
        """Get effective permissions for user."""
        base_permissions = DEFAULT_ROLE_PERMISSIONS.get(self.role, set()).copy()
        permissions = (base_permissions | self.extra_permissions) - self.restricted_permissions
        return permissions

    def has_permission(self, permission: Permission) -> bool:
        """Check if user has a specific permission."""
        return permission in self.permissions

    def has_any_permission(self, permissions: Set[Permission]) -> bool:
        """Check if user has any of the specified permissions."""
        return bool(self.permissions & permissions)

    def has_all_permissions(self, permissions: Set[Permission]) -> bool:
        """Check if user has all of the specified permissions."""
        return permissions <= self.permissions

    def to_dict(self) -> Dict[str, Any]:
        """Serialize user to dictionary."""
        return {
            "user_id": self.user_id,
            "username": self.username,
            "role": self.role.value,
            "extra_permissions": [p.name for p in self.extra_permissions],
            "restricted_permissions": [p.name for p in self.restricted_permissions],
            "created_at": self.created_at.isoformat(),
            "last_login": self.last_login.isoformat() if self.last_login else None,
            "metadata": self.metadata
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "User":
        """Deserialize user from dictionary."""
        return cls(
            user_id=data["user_id"],
            username=data["username"],
            role=Role(data["role"]),
            extra_permissions={Permission[p] for p in data.get("extra_permissions", [])},
            restricted_permissions={Permission[p] for p in data.get("restricted_permissions", [])},
            created_at=datetime.fromisoformat(data["created_at"]),
            last_login=datetime.fromisoformat(data["last_login"]) if data.get("last_login") else None,
            metadata=data.get("metadata", {})
        )


class VariableGuardrail:
    """
    Variable Guardrail - blocks raw schema/variable access for non-analyst roles.

    Clinicians should see human-readable variable descriptions, not raw
    database column names. This prevents accidental PHI exposure through
    technical metadata.
    """

    # Variables that should be guarded
    SENSITIVE_PATTERNS = {
        "patient_id", "subject_id", "ssn", "mrn", "dob",
        "name", "first_name", "last_name", "email", "phone",
        "address", "city", "state", "zip", "zipcode",
        "_id", "_key", "_raw", "_internal"
    }

    def __init__(self, schema_mapping: Optional[Dict[str, str]] = None):
        """
        Initialize variable guardrail.

        Args:
            schema_mapping: Map of raw variable names to friendly descriptions
        """
        self.schema_mapping = schema_mapping or {}

    def should_guard(self, variable_name: str) -> bool:
        """Check if a variable should be guarded."""
        var_lower = variable_name.lower()
        return any(pattern in var_lower for pattern in self.SENSITIVE_PATTERNS)

    def get_display_name(
        self,
        variable_name: str,
        user: User
    ) -> str:
        """
        Get display name for a variable based on user permissions.

        Args:
            variable_name: Raw variable name
            user: Current user

        Returns:
            Display name (raw or friendly based on permissions)
        """
        # Users with VIEW_RAW_SCHEMA see raw names
        if user.has_permission(Permission.VIEW_RAW_SCHEMA):
            return variable_name

        # Check for friendly mapping
        if variable_name in self.schema_mapping:
            return self.schema_mapping[variable_name]

        # Guard sensitive variables
        if self.should_guard(variable_name):
            return f"[Protected Field: {hashlib.sha256(variable_name.encode()).hexdigest()[:8]}]"

        # Return cleaned name for non-sensitive variables
        return self._clean_variable_name(variable_name)

    def _clean_variable_name(self, name: str) -> str:
        """Convert technical variable name to human-readable format."""
        # Replace underscores with spaces
        cleaned = name.replace("_", " ")
        # Title case
        cleaned = cleaned.title()
        return cleaned

    def filter_schema(
        self,
        schema: Dict[str, Any],
        user: User
    ) -> Dict[str, Any]:
        """
        Filter schema based on user permissions.

        Args:
            schema: Raw schema dictionary
            user: Current user

        Returns:
            Filtered schema with appropriate variable names
        """
        if user.has_permission(Permission.VIEW_RAW_SCHEMA):
            return schema

        filtered = {}
        for key, value in schema.items():
            display_name = self.get_display_name(key, user)

            # Skip completely hidden fields
            if display_name.startswith("[Protected Field"):
                continue

            # Recursively filter nested schemas
            if isinstance(value, dict):
                filtered[display_name] = self.filter_schema(value, user)
            else:
                filtered[display_name] = value

        return filtered


class RBAC:
    """
    Role-Based Access Control system.

    Features:
    - Role-based permissions
    - Variable guardrails for clinicians
    - Permission checking decorators
    - Audit logging integration
    """

    def __init__(
        self,
        users_file: Optional[Path] = None,
        audit_callback: Optional[Callable] = None
    ):
        """
        Initialize RBAC system.

        Args:
            users_file: Path to users JSON file
            audit_callback: Function to call for audit events
        """
        self.users_file = users_file
        self.audit_callback = audit_callback

        self._users: Dict[str, User] = {}
        self._current_user: Optional[User] = None

        self.variable_guardrail = VariableGuardrail()

        # Load users from file
        if users_file and users_file.exists():
            self._load_users()

    def _load_users(self):
        """Load users from file."""
        if not self.users_file:
            return

        try:
            data = json.loads(self.users_file.read_text())
            for user_data in data.get("users", []):
                user = User.from_dict(user_data)
                self._users[user.user_id] = user
        except Exception as e:
            print(f"Failed to load users: {e}")

    def _save_users(self):
        """Save users to file."""
        if not self.users_file:
            return

        data = {
            "users": [user.to_dict() for user in self._users.values()]
        }
        self.users_file.write_text(json.dumps(data, indent=2))

    def _audit(self, action: str, resource: str, success: bool, details: str = ""):
        """Log an audit event."""
        if self.audit_callback:
            self.audit_callback(
                action=action,
                user=self._current_user.username if self._current_user else "anonymous",
                resource=resource,
                success=success,
                details=details
            )

    @property
    def current_user(self) -> Optional[User]:
        """Get current authenticated user."""
        return self._current_user

    def set_current_user(self, user: User):
        """Set the current user context."""
        self._current_user = user
        user.last_login = datetime.utcnow()

    def create_user(
        self,
        user_id: str,
        username: str,
        role: Role,
        **kwargs
    ) -> User:
        """
        Create a new user.

        Args:
            user_id: Unique user identifier
            username: Display name
            role: User role
            **kwargs: Additional user attributes

        Returns:
            Created User object
        """
        if user_id in self._users:
            raise ValueError(f"User {user_id} already exists")

        user = User(
            user_id=user_id,
            username=username,
            role=role,
            **kwargs
        )

        self._users[user_id] = user
        self._save_users()

        self._audit("create_user", f"user:{user_id}", True, f"role={role.value}")

        return user

    def get_user(self, user_id: str) -> Optional[User]:
        """Get user by ID."""
        return self._users.get(user_id)

    def delete_user(self, user_id: str) -> bool:
        """Delete a user."""
        if user_id not in self._users:
            return False

        del self._users[user_id]
        self._save_users()

        self._audit("delete_user", f"user:{user_id}", True)

        return True

    def check_permission(
        self,
        permission: Permission,
        user: Optional[User] = None
    ) -> bool:
        """
        Check if user has a permission.

        Args:
            permission: Permission to check
            user: User to check (defaults to current user)

        Returns:
            True if user has permission
        """
        user = user or self._current_user

        if not user:
            return False

        has_perm = user.has_permission(permission)

        if not has_perm:
            self._audit(
                "permission_denied",
                permission.name,
                False,
                f"user={user.username}"
            )

        return has_perm

    def require_permission(self, permission: Permission):
        """
        Decorator to require a permission for a function.

        Usage:
            @rbac.require_permission(Permission.RUN_CODE)
            def execute_code(code):
                ...
        """
        def decorator(func: Callable) -> Callable:
            @functools.wraps(func)
            def wrapper(*args, **kwargs):
                if not self.check_permission(permission):
                    raise PermissionError(
                        f"Permission denied: {permission.name} required"
                    )
                return func(*args, **kwargs)
            return wrapper
        return decorator

    def require_any_permission(self, permissions: Set[Permission]):
        """Decorator to require any of the specified permissions."""
        def decorator(func: Callable) -> Callable:
            @functools.wraps(func)
            def wrapper(*args, **kwargs):
                user = self._current_user
                if not user or not user.has_any_permission(permissions):
                    raise PermissionError(
                        f"Permission denied: one of {[p.name for p in permissions]} required"
                    )
                return func(*args, **kwargs)
            return wrapper
        return decorator

    def require_role(self, *roles: Role):
        """Decorator to require one of the specified roles."""
        def decorator(func: Callable) -> Callable:
            @functools.wraps(func)
            def wrapper(*args, **kwargs):
                user = self._current_user
                if not user or user.role not in roles:
                    raise PermissionError(
                        f"Permission denied: role {[r.value for r in roles]} required"
                    )
                return func(*args, **kwargs)
            return wrapper
        return decorator

    def filter_data_for_user(
        self,
        data: Dict[str, Any],
        user: Optional[User] = None
    ) -> Dict[str, Any]:
        """
        Filter data based on user permissions.

        Applies variable guardrails for non-analyst users.

        Args:
            data: Data to filter
            user: User to filter for

        Returns:
            Filtered data
        """
        user = user or self._current_user

        if not user:
            return {}

        # Apply variable guardrail
        return self.variable_guardrail.filter_schema(data, user)

    def get_allowed_operations(
        self,
        user: Optional[User] = None
    ) -> List[str]:
        """
        Get list of allowed operations for a user.

        Returns human-readable list of what the user can do.
        """
        user = user or self._current_user

        if not user:
            return []

        operations = []

        if user.has_permission(Permission.READ_DATA):
            operations.append("View data")
        if user.has_permission(Permission.WRITE_DATA):
            operations.append("Modify data")
        if user.has_permission(Permission.EXPORT_DATA):
            operations.append("Export data")
        if user.has_permission(Permission.UPLOAD_DATA):
            operations.append("Upload data")
        if user.has_permission(Permission.RUN_ANALYSIS):
            operations.append("Run analyses")
        if user.has_permission(Permission.RUN_CODE):
            operations.append("Execute code")
        if user.has_permission(Permission.VIEW_RAW_SCHEMA):
            operations.append("View raw schema")
        if user.has_permission(Permission.MANAGE_USERS):
            operations.append("Manage users")
        if user.has_permission(Permission.VIEW_AUDIT_LOGS):
            operations.append("View audit logs")

        return operations


# Convenience function for permission checking
def check_permission(permission: Permission, user: User) -> bool:
    """Check if a user has a specific permission."""
    return user.has_permission(permission)


if __name__ == "__main__":
    # Demo
    rbac = RBAC()

    # Create users
    clinician = rbac.create_user(
        "user_001",
        "Dr. Smith",
        Role.CLINICIAN
    )

    analyst = rbac.create_user(
        "user_002",
        "Jane Analyst",
        Role.ANALYST
    )

    admin = rbac.create_user(
        "user_003",
        "Admin User",
        Role.ADMIN
    )

    # Test permissions
    print("=== Permission Check ===")
    print(f"Clinician can read data: {clinician.has_permission(Permission.READ_DATA)}")
    print(f"Clinician can run code: {clinician.has_permission(Permission.RUN_CODE)}")
    print(f"Clinician can view raw schema: {clinician.has_permission(Permission.VIEW_RAW_SCHEMA)}")
    print()
    print(f"Analyst can read data: {analyst.has_permission(Permission.READ_DATA)}")
    print(f"Analyst can run code: {analyst.has_permission(Permission.RUN_CODE)}")
    print(f"Analyst can view raw schema: {analyst.has_permission(Permission.VIEW_RAW_SCHEMA)}")
    print()

    # Test variable guardrail
    print("=== Variable Guardrail ===")
    schema = {
        "patient_id": "int",
        "age": "int",
        "diagnosis_code": "str",
        "ssn": "str"
    }

    print(f"Clinician sees: {rbac.variable_guardrail.filter_schema(schema, clinician)}")
    print(f"Analyst sees: {rbac.variable_guardrail.filter_schema(schema, analyst)}")
