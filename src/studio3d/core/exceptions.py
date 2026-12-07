"""Custom exception hierarchy for Studio3D."""


class Studio3DError(Exception):
    """Base exception for all Studio3D errors."""


class ConfigurationError(Studio3DError):
    """Raised when configuration is missing or invalid."""


class VaultStorageError(Studio3DError):
    """Raised on filesystem vault initialization, path, or permission errors."""


class DatabaseError(Studio3DError):
    """Raised on SQLite schema or transaction errors."""


class ChecksumMismatchError(Studio3DError):
    """Raised when file integrity verification fails."""


class AssetNotFoundError(Studio3DError):
    """Raised when an asset ID or version cannot be found."""


class ImmutableVersionError(Studio3DError):
    """Raised when attempting to overwrite or mutate an immutable/approved version."""


class JobExecutionError(Studio3DError):
    """Raised when a background or pipeline job fails."""


class BackupError(Studio3DError):
    """Raised when backup or restore verification fails."""
