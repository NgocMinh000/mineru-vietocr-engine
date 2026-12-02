from __future__ import annotations


class ServiceError(RuntimeError):
    code = "INTERNAL_ERROR"
    retryable = False

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class RetryableServiceError(ServiceError):
    retryable = True


class UnsupportedFormatError(ServiceError):
    code = "UNSUPPORTED_FORMAT"


class SourceChangedError(ServiceError):
    code = "SOURCE_CHANGED"


class SourceNotFoundError(ServiceError):
    code = "SOURCE_NOT_FOUND"


class SourceForbiddenError(ServiceError):
    code = "SOURCE_FORBIDDEN"


class SourceTooLargeError(ServiceError):
    code = "SOURCE_TOO_LARGE"


class DocumentTooLongError(ServiceError):
    code = "DOCUMENT_TOO_LONG"


class ImageTooLargeError(ServiceError):
    code = "IMAGE_TOO_LARGE"


class CorruptSourceError(ServiceError):
    code = "CORRUPT_SOURCE"


class UnsafeArchiveError(ServiceError):
    code = "UNSAFE_ARCHIVE"


class MultiFrameImageError(ServiceError):
    code = "MULTI_FRAME_IMAGE_UNSUPPORTED"


class GpuOutOfMemoryError(RetryableServiceError):
    code = "GPU_OOM"
