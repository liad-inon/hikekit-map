class ConfigError(ValueError):
    """Raised when user supplied configuration is invalid."""


class PipelineError(RuntimeError):
    """Raised when a contour generation stage fails."""

