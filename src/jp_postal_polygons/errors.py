"""Exception hierarchy for jp-postal-polygons."""


class PostalPolygonsError(Exception):
    """Base exception for all jp-postal-polygons errors."""


class OfflineDataMissingError(PostalPolygonsError):
    """Raised when required data is missing in offline or local-only mode."""


class DatasetUnavailableError(PostalPolygonsError):
    """Raised when dataset metadata or files cannot be retrieved."""


class IntegrityError(PostalPolygonsError):
    """Raised when SHA-256 or byte-size verification fails."""


class UnsupportedSchemaError(PostalPolygonsError):
    """Raised when dataset schema_version or required columns are incompatible."""
