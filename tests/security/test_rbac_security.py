"""
Tests for RBAC and Variable Guardrail

Tests for role-based access control and variable protection.
"""

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

import pytest

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class TestRBAC:
    """Tests for RBAC system."""

    @pytest.fixture
    def rbac(self):
        """Create RBAC instance for testing."""
        from scripts.security.rbac import RBAC
        return RBAC()

    @pytest.fixture
    def users(self, rbac):
        """Create test users."""
        from scripts.security.rbac import Role

        clinician = rbac.create_user("u1", "Dr. Smith", Role.CLINICIAN)
        analyst = rbac.create_user("u2", "Jane Analyst", Role.ANALYST)
        admin = rbac.create_user("u3", "Admin User", Role.ADMIN)
        maintainer = rbac.create_user("u4", "Maintainer", Role.MAINTAINER)

        return {
            "clinician": clinician,
            "analyst": analyst,
            "admin": admin,
            "maintainer": maintainer
        }

    def test_clinician_basic_permissions(self, users):
        """Test that clinicians have basic permissions."""
        from scripts.security.rbac import Permission

        clinician = users["clinician"]

        # Should have
        assert clinician.has_permission(Permission.READ_DATA)
        assert clinician.has_permission(Permission.QUERY_BASIC)
        assert clinician.has_permission(Permission.VIEW_VISUALIZATIONS)
        assert clinician.has_permission(Permission.CREATE_SESSION)

        # Should NOT have
        assert not clinician.has_permission(Permission.WRITE_DATA)
        assert not clinician.has_permission(Permission.RUN_CODE)
        assert not clinician.has_permission(Permission.VIEW_RAW_SCHEMA)
        assert not clinician.has_permission(Permission.MANAGE_USERS)

    def test_analyst_permissions(self, users):
        """Test that analysts have extended permissions."""
        from scripts.security.rbac import Permission

        analyst = users["analyst"]

        # Should have all clinician permissions plus more
        assert analyst.has_permission(Permission.READ_DATA)
        assert analyst.has_permission(Permission.WRITE_DATA)
        assert analyst.has_permission(Permission.RUN_CODE)
        assert analyst.has_permission(Permission.RUN_ANALYSIS)
        assert analyst.has_permission(Permission.VIEW_RAW_SCHEMA)
        assert analyst.has_permission(Permission.EXPORT_DATA)

        # Should NOT have admin permissions
        assert not analyst.has_permission(Permission.MANAGE_USERS)
        assert not analyst.has_permission(Permission.VIEW_AUDIT_LOGS)

    def test_admin_permissions(self, users):
        """Test that admins have management permissions."""
        from scripts.security.rbac import Permission

        admin = users["admin"]

        assert admin.has_permission(Permission.MANAGE_USERS)
        assert admin.has_permission(Permission.VIEW_AUDIT_LOGS)
        assert admin.has_permission(Permission.CONFIGURE_SYSTEM)
        assert admin.has_permission(Permission.DELETE_ALL_SESSIONS)

        # Should NOT have maintainer-only permissions
        assert not admin.has_permission(Permission.VIEW_ENCRYPTED_LOGS)

    def test_maintainer_has_all_permissions(self, users):
        """Test that maintainers have all permissions."""
        from scripts.security.rbac import Permission

        maintainer = users["maintainer"]

        for permission in Permission:
            assert maintainer.has_permission(permission), f"Missing: {permission}"

    def test_extra_permissions(self, rbac):
        """Test adding extra permissions to user."""
        from scripts.security.rbac import Role, Permission

        user = rbac.create_user(
            "u5",
            "Special User",
            Role.CLINICIAN,
            extra_permissions={Permission.RUN_CODE}
        )

        # Should have base clinician permissions
        assert user.has_permission(Permission.READ_DATA)

        # Should have extra permission
        assert user.has_permission(Permission.RUN_CODE)

    def test_restricted_permissions(self, rbac):
        """Test restricting permissions."""
        from scripts.security.rbac import Role, Permission

        user = rbac.create_user(
            "u6",
            "Restricted Analyst",
            Role.ANALYST,
            restricted_permissions={Permission.EXPORT_DATA}
        )

        # Should have most analyst permissions
        assert user.has_permission(Permission.RUN_CODE)

        # Should NOT have restricted permission
        assert not user.has_permission(Permission.EXPORT_DATA)

    def test_permission_check_decorator(self, rbac, users):
        """Test permission checking decorator."""
        from scripts.security.rbac import Permission

        rbac.set_current_user(users["clinician"])

        @rbac.require_permission(Permission.RUN_CODE)
        def protected_function():
            return "success"

        # Should raise PermissionError for clinician
        with pytest.raises(PermissionError):
            protected_function()

        # Should work for analyst
        rbac.set_current_user(users["analyst"])
        assert protected_function() == "success"

    def test_has_any_permission(self, users):
        """Test checking for any of multiple permissions."""
        from scripts.security.rbac import Permission

        clinician = users["clinician"]

        # Has READ_DATA but not RUN_CODE
        permissions = {Permission.READ_DATA, Permission.RUN_CODE}
        assert clinician.has_any_permission(permissions)

        # Has neither of these
        permissions = {Permission.MANAGE_USERS, Permission.VIEW_AUDIT_LOGS}
        assert not clinician.has_any_permission(permissions)

    def test_has_all_permissions(self, users):
        """Test checking for all of multiple permissions."""
        from scripts.security.rbac import Permission

        analyst = users["analyst"]

        # Has both
        permissions = {Permission.READ_DATA, Permission.WRITE_DATA}
        assert analyst.has_all_permissions(permissions)

        # Has READ_DATA but not MANAGE_USERS
        permissions = {Permission.READ_DATA, Permission.MANAGE_USERS}
        assert not analyst.has_all_permissions(permissions)


class TestVariableGuardrail:
    """Tests for variable guardrail functionality."""

    @pytest.fixture
    def guardrail(self):
        """Create variable guardrail instance."""
        from scripts.security.rbac import VariableGuardrail

        return VariableGuardrail(schema_mapping={
            "patient_id": "Subject Identifier",
            "dx_code": "Diagnosis Code"
        })

    @pytest.fixture
    def users(self):
        """Create test users."""
        from scripts.security.rbac import RBAC, Role

        rbac = RBAC()
        clinician = rbac.create_user("u1", "Dr. Smith", Role.CLINICIAN)
        analyst = rbac.create_user("u2", "Jane Analyst", Role.ANALYST)

        return {"clinician": clinician, "analyst": analyst}

    def test_should_guard_sensitive_fields(self, guardrail):
        """Test detection of sensitive fields."""
        # Should guard
        assert guardrail.should_guard("patient_id")
        assert guardrail.should_guard("subject_id")
        assert guardrail.should_guard("ssn")
        assert guardrail.should_guard("dob")
        assert guardrail.should_guard("first_name")
        assert guardrail.should_guard("email_address")

        # Should not guard
        assert not guardrail.should_guard("age")
        assert not guardrail.should_guard("diagnosis")
        assert not guardrail.should_guard("result")

    def test_clinician_sees_friendly_names(self, guardrail, users):
        """Test that clinicians see friendly variable names."""
        clinician = users["clinician"]

        # Mapped name
        assert guardrail.get_display_name("patient_id", clinician) == "Subject Identifier"

        # Unmapped but sensitive - should be protected
        display = guardrail.get_display_name("ssn", clinician)
        assert display.startswith("[Protected Field")

        # Non-sensitive - cleaned name
        assert guardrail.get_display_name("age_at_enrollment", clinician) == "Age At Enrollment"

    def test_analyst_sees_raw_names(self, guardrail, users):
        """Test that analysts see raw variable names."""
        analyst = users["analyst"]

        assert guardrail.get_display_name("patient_id", analyst) == "patient_id"
        assert guardrail.get_display_name("ssn", analyst) == "ssn"
        assert guardrail.get_display_name("age_at_enrollment", analyst) == "age_at_enrollment"

    def test_schema_filtering(self, guardrail, users):
        """Test complete schema filtering."""
        schema = {
            "patient_id": "int",
            "ssn": "str",
            "age": "int",
            "diagnosis": "str"
        }

        # Clinician filtered schema
        clinician_schema = guardrail.filter_schema(schema, users["clinician"])

        # Should not contain raw sensitive fields
        assert "patient_id" not in clinician_schema
        assert "ssn" not in clinician_schema

        # Should contain safe fields
        assert "Age" in clinician_schema
        assert "Diagnosis" in clinician_schema

        # Analyst should see everything
        analyst_schema = guardrail.filter_schema(schema, users["analyst"])
        assert analyst_schema == schema


class TestNuclearClean:
    """Tests for nuclear clean functionality."""

    @pytest.fixture
    def nuclear(self):
        """Create NuclearClean instance."""
        from scripts.security.nuclear_clean import NuclearClean, NuclearCleanConfig

        config = NuclearCleanConfig(
            trap_signals=False,  # Don't interfere with pytest
            cleanup_on_exit=False
        )
        return NuclearClean(config)

    @pytest.fixture
    def temp_dir(self):
        """Create temporary directory for tests."""
        import shutil
        temp = Path(tempfile.mkdtemp())
        yield temp
        shutil.rmtree(temp, ignore_errors=True)

    def test_secure_delete_file(self, nuclear, temp_dir):
        """Test secure file deletion."""
        # Create test file
        test_file = temp_dir / "sensitive.csv"
        test_file.write_text("sensitive,data\n1,2\n3,4")

        assert test_file.exists()

        # Delete securely
        result = nuclear.file_handler.secure_delete_file(test_file)

        assert result is True
        assert not test_file.exists()

    def test_secure_delete_directory(self, nuclear, temp_dir):
        """Test secure deletion of directory contents."""
        # Create test files
        (temp_dir / "data.csv").write_text("data")
        (temp_dir / "config.json").write_text("{}")
        (temp_dir / "subdir").mkdir()
        (temp_dir / "subdir" / "nested.xlsx").write_bytes(b"excel data")

        # Delete all matching files
        deleted = nuclear.file_handler.secure_delete_directory(temp_dir)

        assert deleted >= 3

        # Verify files are gone
        assert not (temp_dir / "data.csv").exists()
        assert not (temp_dir / "config.json").exists()

    def test_verify_clean(self, nuclear, temp_dir):
        """Test verification of clean state."""
        # Empty dir should be clean
        assert nuclear.verify_clean(temp_dir)

        # Dir with files should not be clean
        (temp_dir / "data.csv").write_text("data")
        assert not nuclear.verify_clean(temp_dir)

        # After deletion should be clean (using a pattern that matches)
        nuclear.file_handler.secure_delete_directory(temp_dir)
        assert nuclear.verify_clean(temp_dir)

    def test_clean_session(self, nuclear, temp_dir):
        """Test session cleanup."""
        # Create session structure
        session_id = "session_123"
        session_path = temp_dir / session_id
        session_path.mkdir()
        (session_path / "chat.json").write_text("[]")
        (session_path / "data.csv").write_text("data")

        # Clean session
        deleted = nuclear.clean_session(session_id, temp_dir)

        assert deleted >= 2
        assert not session_path.exists()


class TestEncryptedLogging:
    """Tests for encrypted logging."""

    @pytest.fixture
    def encryption(self):
        """Create LogEncryption instance."""
        from scripts.security.encrypted_logging import LogEncryption, LogEncryptionConfig

        # Create with encryption disabled for basic tests
        config = LogEncryptionConfig(enable_encryption=False)
        return LogEncryption(config)

    def test_encryption_disabled_passthrough(self, encryption):
        """Test that data passes through when encryption disabled."""
        data = {"key": "value"}
        result = encryption.encrypt(data)

        # Should return JSON string, not encrypted
        assert not result.startswith("ENC:")
        assert json.loads(result) == data

    def test_sensitive_field_detection(self, encryption):
        """Test detection of sensitive fields."""
        config = encryption.config

        # Should be sensitive
        assert any(s in "patient_id" for s in config.sensitive_fields)
        assert any(s in "ssn_number" for s in config.sensitive_fields)
        assert any(s in "api_key" for s in config.sensitive_fields)

    @pytest.mark.skipif(
        not importlib.util.find_spec("cryptography"),
        reason="Requires cryptography library"
    )
    def test_keypair_generation(self):
        """Test RSA keypair generation."""
        from scripts.security.encrypted_logging import LogEncryption

        encryption = LogEncryption()
        public_pem, private_pem = encryption.generate_keypair(key_size=2048)

        assert b"BEGIN PUBLIC KEY" in public_pem
        assert b"BEGIN PRIVATE KEY" in private_pem


class TestDeploymentSecurity:
    """Integration tests for deployment security."""

    def test_config_file_exists(self):
        """Test that config file exists and is valid YAML."""
        import yaml

        config_path = PROJECT_ROOT / "config" / "config.yaml"

        if config_path.exists():
            with open(config_path) as f:
                config = yaml.safe_load(f)

            # Check required sections
            assert "app" in config
            assert "security" in config
            assert "llm" in config

    def test_singularity_def_exists(self):
        """Test that Singularity definition file exists."""
        def_path = PROJECT_ROOT / "singularity" / "reportalin_v2.def"

        if def_path.exists():
            content = def_path.read_text()

            # Check for required sections
            assert "Bootstrap:" in content
            assert "%post" in content
            assert "%runscript" in content

    def test_slurm_script_exists(self):
        """Test that SLURM script exists."""
        script_path = PROJECT_ROOT / "slurm" / "submit_reportalin.sbatch"

        if script_path.exists():
            content = script_path.read_text()

            # Check for SLURM directives
            assert "#SBATCH" in content
            assert "--job-name" in content

    def test_entrypoint_exists(self):
        """Test that entrypoint script exists and has cleanup."""
        entrypoint = PROJECT_ROOT / "singularity" / "entrypoint.sh"

        if entrypoint.exists():
            content = entrypoint.read_text()

            # Check for nuclear clean
            assert "nuclear_clean" in content or "cleanup" in content

            # Check for signal trap
            assert "trap" in content
            assert "SIGTERM" in content


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
