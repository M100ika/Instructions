"""Integration failures. Messages are static and safe: never upstream bodies, tokens or URLs."""


class IntegrationError(Exception):
    """The external system refused or the contract does not match: needs a person."""


class TransientError(IntegrationError):
    """Nothing reached the external system (or it asked to slow down): safe to try again."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class DeliveryUnknown(IntegrationError):
    """The request may have been processed: repeating it could duplicate the effect."""
