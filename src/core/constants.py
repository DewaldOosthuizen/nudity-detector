"""
Centralized constants for the Nudity Detector application.
Provides single source of truth for configuration values, avoiding magic numbers.
"""
import json
import logging
import os

logger = logging.getLogger(__name__)

# ============================================================================
# Media Type Configuration
# ============================================================================
IMAGE_EXTENSIONS = frozenset({'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.tiff'})
VIDEO_EXTENSIONS = frozenset({'.mp4', '.avi', '.mkv', '.mov', '.vob', '.wmv', '.flv', '.3gp', '.webm'})
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS

MIME_IMAGE_TYPES = frozenset({
    'image/jpeg', 'image/png', 'image/gif', 'image/webp', 'image/tiff', 'image/bmp',
})
# NOTE: 'application/octet-stream' is deliberately NOT included here. libmagic reports
# that generic MIME type as a fallback for a huge range of unrecognized/malformed
# binary content, so admitting it would let any file renamed to a trusted video
# extension (e.g. payload.mp4) sail through the extension+MIME cross-check unchanged,
# defeating the purpose of the magic-byte verification.
MIME_VIDEO_TYPES = frozenset({
    'video/mp4', 'video/x-msvideo', 'video/x-matroska', 'video/quicktime',
    'video/x-ms-wmv', 'video/x-flv', 'video/3gpp', 'video/webm',
})

MEDIA_TYPE_IMAGE = 'image'
MEDIA_TYPE_VIDEO = 'video'
MEDIA_TYPE_UNKNOWN = 'unknown'

# ============================================================================
# Nudity Detection - Model Classes
# ============================================================================
# NudeNet 2.x used EXPOSED_* labels; NudeNet 3.x uses noun-first labels.
# Retain both spellings so older persisted results and compatible detector versions work.
NUDITY_CLASSES = frozenset({
    'EXPOSED_ANUS',
    'EXPOSED_BREAST_F',
    'EXPOSED_GENITALIA_F',
    'EXPOSED_GENITALIA_M',
    'EXPOSED_BUTTOCKS',
    'ANUS_EXPOSED',
    'FEMALE_BREAST_EXPOSED',
    'FEMALE_GENITALIA_EXPOSED',
    'MALE_GENITALIA_EXPOSED',
    'BUTTOCKS_EXPOSED',
})
# Optional exposed classes that can increase recall, but may also raise false positives.
NUDITY_CLASSES_EXTENDED = frozenset({
    'EXPOSED_ARMPITS',
    'EXPOSED_BELLY',
    'EXPOSED_BREAST_M',
    'EXPOSED_FEET',
    'ARMPITS_EXPOSED',
    'BELLY_EXPOSED',
    'MALE_BREAST_EXPOSED',
    'FEET_EXPOSED',
})

NUDITY_CLASSES_BROAD = frozenset(NUDITY_CLASSES | NUDITY_CLASSES_EXTENDED)

MODEL_NUDENET = 'nudenet'
MODEL_HELLOZ_NSFW = 'helloz_nsfw'
SUPPORTED_MODELS = (MODEL_NUDENET, MODEL_HELLOZ_NSFW)

# ============================================================================
# Nudity Detection - Thresholds
# ============================================================================
DEFAULT_THRESHOLD_PERCENT = 60.0
MIN_THRESHOLD_PERCENT = 0.0
MAX_THRESHOLD_PERCENT = 100.0
THRESHOLD_TOLERANCE = 0.001  # For normalize_threshold equality checks

# ============================================================================
# App Configuration
# ============================================================================
CONFIG_DIR = 'config'
CONFIG_FILE_NAME = 'app_config.json'

# ============================================================================
# Report Configuration
# ============================================================================
DEFAULT_REPORT_DIR = 'reports'
REPORT_FILE_NAME = 'nudity_report.xlsx'
XLSX_EXTENSION = '.xlsx'
SESSION_FILE_SUFFIX = '_session.json'
# Current on-disk session format version.
#
# v1: first persistent version.
# v2: keeps the v1 schema bit-for-bit (no payload change); a v1 session is
#     migrated to v2 by SessionState.from_dict on load.
SESSION_VERSION = 2
SCAN_RUN_DATE_FORMAT = '%Y-%m-%d_%H-%M-%S'

REPORT_HEADERS = (
    'File',
    'Media Type',
    'Model',
    'Threshold Percent',
    'Confidence Percent',
    'Nudity Detected',
    'Detected Classes',
    'Thumbnail',
    'Date Classified',
)

# ============================================================================
# Thumbnail Configuration
# ============================================================================
THUMBNAIL_SIZE_REPORT = (100, 100)  # Size for Excel embedding
THUMBNAIL_SIZE_PREVIEW = (320, 320)  # Size for GUI preview container
THUMBNAIL_SIZE_PREVIEW_IMAGE = (
    int(THUMBNAIL_SIZE_PREVIEW[0] * 0.70),
    int(THUMBNAIL_SIZE_PREVIEW[1] * 0.70),
)  # Actual rendered image size within the preview container (70% of container)
THUMBNAIL_FORMAT = 'PNG'
THUMBNAIL_IMAGE_INDEX = 0.25  # Video frame at 25% progress
NO_THUMBNAIL_TEXT = 'No thumbnail available'

# ============================================================================
# Video Frame Extraction
# ============================================================================
VIDEO_FRAME_RATE = 5  # Extract every Nth frame
FRAME_TEMP_DIR_PREFIX_GUI_NUDENET = 'gui_nudenet_frames_'
FRAME_TEMP_DIR_PREFIX_GUI_HELLOZ_NSFW = 'gui_helloz_nsfw_frames_'
FRAME_TEMP_DIR_PREFIX_CLI_NUDENET = 'nudenet_frames_'
FRAME_TEMP_DIR_PREFIX_CLI_HELLOZ_NSFW = 'helloz_nsfw_frames_'
FRAME_FILE_NAME_PATTERN = 'frame_{}.jpg'

# ============================================================================
# Helloz NSFW API
# ============================================================================
HELLOZ_NSFW_HOST = 'localhost'
HELLOZ_NSFW_PORT = 6086
HELLOZ_NSFW_API_ENDPOINT = '/api/upload_check'
HELLOZ_NSFW_REQUEST_TIMEOUT = 30  # seconds
HELLOZ_NSFW_HEALTH_CHECK_TIMEOUT = 5  # seconds
HELLOZ_NSFW_MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MiB
HELLOZ_NSFW_MAX_RETRIES = 3
HELLOZ_NSFW_RETRY_BACKOFF = 1.0  # seconds; doubles on each attempt


_LOOPBACK_HOSTS = frozenset({'localhost', '127.0.0.1', '::1'})


def _config_path():
    """Return the path to app_config.json relative to the current working directory."""
    return os.path.join(CONFIG_DIR, CONFIG_FILE_NAME)


def _read_helloz_config():
    """Read the shared Helloz config, logging and returning None on failure."""
    path = _config_path()
    try:
        with open(path, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        logger.warning(
            "app_config.json not found or invalid at %s; using built-in defaults",
            path,
        )
        return None
    if not isinstance(cfg, dict):
        # Valid JSON of the wrong shape parses without error, so the try/except
        # above does not catch it. Calling .get() on a list/str/None would raise
        # AttributeError/TypeError out of the detection backend on every call —
        # the opposite of "return defaults on error".
        logger.warning(
            "app_config.json at %s contains a JSON %s, not an object; using built-in defaults",
            path, type(cfg).__name__,
        )
        return None
    return cfg


class HellozUploadTooLarge(ValueError):
    """A local image or extracted frame exceeds the Helloz upload cap."""


def get_helloz_nsfw_max_file_bytes():
    """Return the configured maximum size for a Helloz upload, in bytes.

    Missing or unreadable configuration uses the built-in default. Invalid values
    are normalized through the same positive-integer policy as other numeric
    settings.

    Returns:
        A positive maximum file size in bytes.
    """
    cfg = _read_helloz_config()
    if cfg is None:
        return HELLOZ_NSFW_MAX_FILE_BYTES
    return normalize_positive_int(
        cfg.get('helloz_nsfw_max_file_bytes'),
        HELLOZ_NSFW_MAX_FILE_BYTES,
        name='helloz_nsfw_max_file_bytes',
        min_value=1,
    )


def ensure_helloz_nsfw_file_size(file_path, max_file_bytes=None):
    """Reject a file that exceeds the configured Helloz upload limit.

    Args:
        file_path: Path to an image or extracted video frame before upload.
        max_file_bytes: Optional limit already resolved for this scan.

    Raises:
        OSError: If the file size cannot be read.
        HellozUploadTooLarge: If the file is larger than the configured maximum.
    """
    file_size = os.path.getsize(file_path)
    if max_file_bytes is None:
        max_file_bytes = get_helloz_nsfw_max_file_bytes()
    if file_size > max_file_bytes:
        raise HellozUploadTooLarge(
            f'File size {file_size} bytes exceeds the {max_file_bytes}-byte limit'
        )


def _normalize_config_text(value, default, name):
    """Return ``value`` as a non-empty stripped string, or ``default``.

    The single guard for the string-valued config keys on the detection read path.
    Without it a hand-edited ``"helloz_nsfw_host": 42`` or ``""`` is interpolated
    straight into the request URL, producing a malformed address that surfaces as a
    confusing connection error instead of a named config problem.

    ``default=None`` is a supported sentinel meaning "no value": the caller treats a
    None return as "absent or unusable" and supplies its own fallback. In that case the
    WARNING omits the default entirely rather than telling the user the app is "using
    default of None", which is not a remedy anyone can act on.

    Args:
        value: Raw configured value; may be None, a non-string, or blank.
        default: Value used when the configured value is unusable, or None to mean
            "no value" (the caller supplies the fallback).
        name: Setting name, used only to make the WARNING message actionable.

    Returns:
        The stripped string value, ``default`` when it cannot be used (None when
        ``default`` is None).
    """
    if value is None:
        # An absent key is normal on a fresh install, not a defect.
        logger.debug("%s is not configured; using default of %r", name, default)
        return default
    if not isinstance(value, str):
        if default is None:
            logger.warning("%s value %r is not a string; it is being ignored", name, value)
        else:
            logger.warning(
                "%s value %r is not a string; using default of %r", name, value, default,
            )
        return default
    stripped = value.strip()
    if not stripped:
        if default is None:
            logger.warning("%s is blank; it is being ignored", name)
        else:
            logger.warning("%s is blank; using default of %r", name, default)
        return default
    return stripped


def _load_helloz_config():
    """Load helloz NSFW config from app_config.json; return defaults on error.

    This is the detection backend's own read of the config file, so it uses the
    *same* coercion helpers as the GUI read path (ADD-007 §5): the port goes
    through :func:`normalize_positive_int` with ``min_value=1`` and
    ``max_value=MAX_PORT``, and the string keys through :func:`_normalize_config_text`.
    One read policy, one place — a bare ``cfg.get()`` here would interpolate a
    non-numeric or boolean port straight into the URL.

    Returns:
        Tuple of ``(host, port, endpoint, scheme)``, using the built-in defaults for
        any key that is absent or unusable.
    """
    cfg = _read_helloz_config()
    if cfg is None:
        return HELLOZ_NSFW_HOST, HELLOZ_NSFW_PORT, HELLOZ_NSFW_API_ENDPOINT, 'http'
    host = _normalize_config_text(cfg.get('helloz_nsfw_host'), HELLOZ_NSFW_HOST, 'helloz_nsfw_host')
    port = normalize_positive_int(
        cfg.get('helloz_nsfw_port'), HELLOZ_NSFW_PORT,
        name='helloz_nsfw_port', min_value=1, max_value=MAX_PORT,
    )
    endpoint = _normalize_config_text(
        cfg.get('helloz_nsfw_api_endpoint'), HELLOZ_NSFW_API_ENDPOINT, 'helloz_nsfw_api_endpoint',
    )
    # resolve_scheme is the single scheme rule (http for loopback, https for remote,
    # explicit override honoured, explicit http for a remote host rejected). The
    # detection read path routes through it so the rule cannot diverge from the GUI.
    scheme = resolve_scheme(host, cfg.get('helloz_nsfw_scheme'))
    return host, port, endpoint, scheme


def _validate_scheme(scheme, host):
    """Raise ValueError when HTTP is used with a non-loopback host."""
    if scheme == 'http' and host not in _LOOPBACK_HOSTS:
        raise ValueError(
            f"Insecure scheme 'http' is not allowed for non-loopback host '{host}'. "
            "Set 'helloz_nsfw_scheme' to 'https' in config/app_config.json."
        )


def resolve_scheme(host, scheme=None):
    """Return the effective scheme for ``host``, honouring an explicit override.

    The single scheme rule, shared by the detection read path
    (:func:`_load_helloz_config`) and the GUI URL builders, so the GUI cannot
    bypass the loopback security guard by hardcoding ``http://``.

    Args:
        host: Configured host name or address.
        scheme: Explicitly configured scheme, or None when the config does not
            set one. An unusable (non-string, blank) value is treated as absent.

    Returns:
        ``'http'`` for a loopback host with no explicit scheme, ``'https'``
        otherwise; the explicit scheme when one is configured.

    Raises:
        ValueError: If the resolved scheme is ``http`` for a non-loopback host.
    """
    resolved = _normalize_config_text(scheme, None, 'helloz_nsfw_scheme')
    if resolved is None:
        resolved = 'http' if host in _LOOPBACK_HOSTS else 'https'
    _validate_scheme(resolved, host)
    return resolved


def get_helloz_nsfw_url():
    """Return the full Helloz NSFW API upload URL, read from config each call."""
    host, port, endpoint, scheme = _load_helloz_config()
    _validate_scheme(scheme, host)
    return f'{scheme}://{host}:{port}{endpoint}'


def get_helloz_nsfw_connection_check_url():
    """Return the base Helloz NSFW connection-check URL, read from config each call."""
    host, port, _endpoint, scheme = _load_helloz_config()
    _validate_scheme(scheme, host)
    return f'{scheme}://{host}:{port}'




# ============================================================================
# GUI Configuration - UI Constants
# ============================================================================
APP_ID = 'io.github.dewaldoosthuizen.nuditydetector'
APP_ICON_NAME = 'nudity-detector'
GUI_WINDOW_TITLE = 'Nudity Detector'
GUI_WINDOW_GEOMETRY = '1080x950'
GUI_WINDOW_MIN_WIDTH = 900
GUI_WINDOW_MIN_HEIGHT = 700
GUI_FRAME_PADDING = 16
GUI_CONTROLS_PADDING = 12
GUI_PREVIEW_PANEL_WIDTH = 30  # Character width

# GUI Theme Options
THEME_SYSTEM = 'system'
THEME_LIGHT = 'light'
THEME_DARK = 'dark'
SUPPORTED_THEMES = (THEME_SYSTEM, THEME_LIGHT, THEME_DARK)

# ============================================================================
# GUI Configuration - Tree View
# ============================================================================
TREE_COLUMNS = ('name', 'media_type', 'confidence', 'model', 'path')
TREE_HEIGHT = 12
TREE_COLUMN_WIDTHS = {
    'name': 220,
    'media_type': 90,
    'confidence': 110,
    'model': 100,
    'path': 430,
}
TREE_COLUMN_ANCHORS = {
    'name': 'w',
    'media_type': 'center',
    'confidence': 'center',
    'model': 'center',
    'path': 'w',
}

# ============================================================================
# GUI Configuration - Button Padding
# ============================================================================
BUTTON_PADX_DEFAULT = (0, 8)
BUTTON_PADX_LAST = (0, 0)

# ============================================================================
# Threading
# ============================================================================
WORKER_THREAD_COUNT = 10
WORKER_THREAD_TIMEOUT = 5  # seconds
DETECT_TIMEOUT = 60  # seconds for individual detections

# ============================================================================
# Threading — Timeout Units
# ============================================================================
# Conversion factor used ONLY by the one-time config migration in
# src/core/config_migration.py. It is a plain conversion factor: since ADD-007 the
# unit is never guessed from the magnitude of a value, it is stated by the config
# schema version. Nothing may use it as a unit-detection bound — that threshold is
# SUBSECOND_MILLISECOND_CEILING below — or changing it for conversion reasons would
# silently move the migration's sub-second fallback with it.
MILLISECONDS_PER_SECOND = 1000

# Threshold below which a *legacy millisecond* value cannot be honoured as a
# whole-second timeout and is replaced by the key's constant default instead.
# This is a fidelity threshold, not a unit-detection bound: the decision to read a
# value as milliseconds is made by the declared ``config_version``, never by this
# number. Kept separate from MILLISECONDS_PER_SECOND so a change to the conversion
# factor cannot move the fallback boundary, and vice versa.
SUBSECOND_MILLISECOND_CEILING = 1000

# Bumped whenever the meaning (not merely the value) of a config key changes.
# Version 1: timeout keys were milliseconds (the defect in issue #91).
# Version 2: all timeout keys are seconds. ``migrate_config`` converts 1 -> 2 once.
CONFIG_VERSION = 2
CONFIG_VERSION_KEY = 'config_version'

# Keys whose unit changed in CONFIG_VERSION 2, mapping
# legacy_key -> (seconds_key, fallback_seconds). The rename and the fallback live
# in one mapping so they cannot drift apart. ``fallback_seconds`` is used when the
# legacy millisecond value cannot be honoured as whole seconds.
LEGACY_MILLISECOND_TIMEOUT_KEYS = {
    'worker_thread_timeout': ('worker_thread_timeout_seconds', WORKER_THREAD_TIMEOUT),
    'detect_timeout': ('detect_timeout_seconds', DETECT_TIMEOUT),
}

# Timeout keys renamed in CONFIG_VERSION 2 purely so their key name states the
# unit. These already held seconds before ADD-007 and still do, so the migration
# renames them without converting the value — leaving them unsuffixed would keep
# the suffix an unreliable unit marker, which is the ambiguity ADD-007 removes.
#
# Only keys with a reader belong here: the rename exists so the *value the app
# uses* states its unit, and a key nothing reads has no established unit to
# preserve. ``nudenet_worker_thread_timeout`` and
# ``helloz_nsfw_worker_thread_timeout`` are deliberately NOT listed even though
# they would fit mechanically — this PR's own tests classify them as dead (see
# :data:`DEAD_CONFIG_KEYS`), so migrating them would spend a schema-version bump
# and a user-facing change note to rewrite a value nothing consumes, on the
# unverifiable premise that their pre-rename unit "was always seconds". They are
# removed by issue #104 rather than renamed forward here.
RENAMED_TIMEOUT_KEYS = {
    'helloz_nsfw_request_timeout': 'helloz_nsfw_request_timeout_seconds',
    'helloz_nsfw_health_check_timeout': 'helloz_nsfw_health_check_timeout_seconds',
}

# Constant-backed config keys whose *shipped* default must equal the constant, so
# config and code agree on day one. A configured value is honoured as written
# (only its type is coerced); a divergence between the shipped default and the
# constant is what silently handed users a 300 s request timeout where the code
# default is 30 s, so it is logged at WARNING on startup.
CONFIG_DEFAULT_ALIGNMENT = {
    'video_frame_rate': VIDEO_FRAME_RATE,
    'worker_thread_count': WORKER_THREAD_COUNT,
    'worker_thread_timeout_seconds': WORKER_THREAD_TIMEOUT,
    'detect_timeout_seconds': DETECT_TIMEOUT,
    'helloz_nsfw_request_timeout_seconds': HELLOZ_NSFW_REQUEST_TIMEOUT,
    'helloz_nsfw_health_check_timeout_seconds': HELLOZ_NSFW_HEALTH_CHECK_TIMEOUT,
    'helloz_nsfw_max_file_bytes': HELLOZ_NSFW_MAX_FILE_BYTES,
}


# Smallest whole-second timeout the migration will ever emit. A legacy millisecond
# value below :data:`SUBSECOND_MILLISECOND_CEILING` is not migrated by arithmetic
# at all — it is replaced by the key's constant default, because 0.25 s expressed
# in whole seconds is not a usable timeout. The floor is **enforced**, not merely
# documented: ``config_migration._validated_fallback_seconds`` clamps any
# ``LEGACY_MILLISECOND_TIMEOUT_KEYS`` fallback below it (and logs), and
# ``normalize_timeout_seconds`` uses it as the ``min_value`` of every normalization.
MIN_MIGRATABLE_SECONDS = 1

# Upper bounds accepted for timeout settings, in seconds. They are the documented
# supported range: the GUI spin buttons are built with these as their ``upper`` so
# a value the config path accepts is never silently truncated by Gtk, and a
# configured value beyond the bound is clamped with a WARNING that names the key,
# the configured value and the applied maximum (ADD-007).
WORKER_THREAD_TIMEOUT_MAX_SECONDS = 86400  # 24 hours
DETECT_TIMEOUT_MAX_SECONDS = 86400  # 24 hours
HELLOZ_NSFW_REQUEST_TIMEOUT_MAX_SECONDS = 3600  # 1 hour
HELLOZ_NSFW_HEALTH_CHECK_TIMEOUT_MAX_SECONDS = 3600  # 1 hour

TIMEOUT_MAX_SECONDS = {
    'worker_thread_timeout_seconds': WORKER_THREAD_TIMEOUT_MAX_SECONDS,
    'detect_timeout_seconds': DETECT_TIMEOUT_MAX_SECONDS,
    'helloz_nsfw_request_timeout_seconds': HELLOZ_NSFW_REQUEST_TIMEOUT_MAX_SECONDS,
    'helloz_nsfw_health_check_timeout_seconds': HELLOZ_NSFW_HEALTH_CHECK_TIMEOUT_MAX_SECONDS,
}

# Highest legal TCP port, used as the upper bound of the port accessor.
MAX_PORT = 65535

# Config keys that no code under ``src/`` reads. They are retained in the shipped
# defaults as a reference table only; their removal is tracked in issue #104.
#
# WHY THIS LIVES IN src/ RATHER THAN IN tests/fixtures/: no code branches on this
# set — it is classification data consumed by the reader-grep test and by the
# shipped documentation tables. It is declared here (rather than in a test fixture)
# so that it is discoverable next to the constants it classifies and so the
# documentation can name a single authoritative source. The cost of that choice is
# drift against ``tests/fixtures/app_config.default.json``, which is pinned by
# ``test_dead_config_keys_agree_with_the_shipped_fixture`` in
# ``tests/core/test_timeout_units_issue91.py``: the dead set plus the three
# genuinely non-constant live keys must be exactly the fixture's constant-less
# entries, so neither side can change alone.
#
# SELF-REFERENCE: this declaration lives in ``src/``, so a naive "does the string
# appear anywhere under src/" search would find every entry here and classify all
# four as live. The classification test does not work that way: it looks for a
# *mapping read* (``cfg.get('key')`` or ``cfg['key']``), which is what a reader
# looks like, and a bare mention — here, in the migration rename tables, or in a
# docstring — is not one. ``tests/core/test_timeout_units_issue91.py`` pins both
# directions: each entry here has no mapping read anywhere under ``src/``, and every
# shipped fixture key *not* listed here has at least one. So promoting a key out of
# this set without adding a reader fails the test rather than passing vacuously.
DEAD_CONFIG_KEYS = frozenset({
    'nudenet_worker_thread_count',
    'helloz_nsfw_worker_thread_count',
    'nudenet_worker_thread_timeout_seconds',
    'helloz_nsfw_worker_thread_timeout_seconds',
})


def normalize_positive_int(value, default, name=None, min_value=1, max_value=None, quiet=False):
    """Coerce a possibly-invalid configured scalar to an integer at or above a bound.

    The single implementation of "config scalar -> safe positive int" used by every
    numeric config read (ADD-007). Previously each call site hand-rolled its own
    ``try: max(1, int(...)) except (ValueError, TypeError)`` block, so the same
    coercion had several implementations with inconsistent logging policies.

    Args:
        value: Raw configured value; may be None, a numeric string, a bool, or garbage.
        default: Fallback used when the value is absent or unparseable. It is
            itself clamped to ``min_value`` so the documented lower bound holds.
        name: Optional setting name, used only to make log messages actionable.
        min_value: Lower bound applied to the parsed value (inclusive).
        max_value: Optional upper bound applied to the parsed value (inclusive).
            A value above it is clamped down and the clamp is logged, naming the key,
            the configured value and the applied maximum, so a truncation is never
            silent.
        quiet: Suppress the value-coercion log records. Used by callers that only
            want the coerced value (such as the divergence pass) and delegate the
            reporting to a single read path.

    Returns:
        An int within ``[min_value, max_value]`` (``max_value`` when given).

    Raises:
        Nothing. ``bool`` is rejected explicitly (a JSON ``true`` in a numeric key
        is a user error, not the value 1) and ``None`` is treated as "not configured"
        at DEBUG level, because a missing key is normal on a fresh install. Every
        other rewrite is logged at WARNING level so no config error is silent.
    """
    label = name or 'value'

    def _warn(message, *args):
        if not quiet:
            logger.warning(message, *args)

    def _debug(message, *args):
        if not quiet:
            logger.debug(message, *args)

    def _fallback():
        return max(min_value, int(default))

    if value is None:
        # Absent key is normal on a fresh install, not a defect — do not warn.
        _debug("%s is not configured; using default of %s", label, default)
        return _fallback()
    if isinstance(value, bool):
        _warn(
            "%s value %r is a boolean, not a number; using default of %s",
            label, value, default,
        )
        return _fallback()
    try:
        numeric = int(value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: int(float('inf')) / int(float('nan')) raise it.
        _warn(
            "%s value %r is not a valid number; using default of %s",
            label, value, default,
        )
        return _fallback()
    if numeric < min_value:
        _warn(
            "%s value %s is below the minimum of %s; using %s",
            label, numeric, min_value, min_value,
        )
        return min_value
    if max_value is not None and numeric > max_value:
        _warn(
            "%s value %s is above the supported maximum of %s; using %s",
            label, numeric, max_value, max_value,
        )
        return max_value
    return numeric


def normalize_timeout_seconds(value, default_seconds, name=None, max_seconds=None):
    """Normalize a configured timeout value to whole seconds for the threading API.

    This is the single unit boundary for timeout values (ADD-007). The value is
    *already in seconds*: legacy millisecond configs are converted once,
    deterministically, by :func:`src.core.config_migration.migrate_config` at load
    time. No unit is guessed from the magnitude of the value, so a legitimate large
    timeout such as ``detect_timeout_seconds: 3600`` is honoured as 3600 seconds.

    Args:
        value: Raw timeout value in seconds (post-migration).
        default_seconds: Fallback value in seconds when value is missing or invalid.
        name: Optional name of the setting, used only to make log messages
            actionable. Purely diagnostic.
        max_seconds: Supported upper bound, in seconds. A configured value
            above it is clamped down and logged, naming the key, the configured
            value and the applied maximum, so the truncation is visible rather than
            silent. **It is never inferred from ``name``**: every call site passes
            the bound for the setting it actually reads, because the ``name`` a
            widget accessor passes is a display name (``detect_timeout_spin``), not
            a config key, and a stringly-typed lookup silently dropped the clamp on
            exactly the save path where it matters.

    Returns:
        Timeout in whole seconds, always >= 1 — including when ``default_seconds``
        is returned, so the documented guarantee is enforced by the code and not
        merely by today's constant values.

    Raises:
        Nothing — invalid values (non-finite floats, booleans, non-numeric strings)
        fall back to ``default_seconds``, and every fallback and clamp is logged at
        WARNING level so an unparseable or out-of-range value is visible in the log
        rather than silently presenting as a default.
    """
    if max_seconds is None:
        logger.warning(
            "%s was normalized without an explicit supported maximum; only the "
            ">= 1 floor applies. Pass the setting's documented bound explicitly.",
            name or 'timeout',
        )
    return normalize_positive_int(
        value, default_seconds, name=name, min_value=MIN_MIGRATABLE_SECONDS, max_value=max_seconds,
    )


def normalize_threshold_percent(value, default=None, name=None):
    """Coerce a possibly-invalid ``threshold_percent`` to a float percentage.

    The sibling of :func:`normalize_positive_int` for the one numeric config key
    that is a float rather than a count. It closes the same hole for the same
    reason (ADD-007): a raw ``float(cfg.get('threshold_percent', ...))`` lets a
    hand-edited ``"abc"``, ``true`` or ``{}`` raise out of the window constructor,
    so the application never starts — a config error that is not merely applied
    silently but fatal.

    Args:
        value: Raw configured value; may be None, a numeric string, a bool, or garbage.
        default: Fallback in percent when the value is absent or unparseable.
            Defaults to :data:`DEFAULT_THRESHOLD_PERCENT`.
        name: Optional setting name, used only to make log messages actionable.

    Returns:
        A float within ``[MIN_THRESHOLD_PERCENT, MAX_THRESHOLD_PERCENT]``.

    Raises:
        Nothing. ``bool`` is rejected explicitly (a JSON ``true`` in a numeric key
        is a user error, not the value 1.0), ``None`` is treated as "not configured"
        at DEBUG level, and every other rewrite is logged at WARNING so no config
        error is silent.
    """
    label = name or 'threshold_percent'
    fallback = DEFAULT_THRESHOLD_PERCENT if default is None else default
    if value is None:
        logger.debug("%s is not configured; using default of %s", label, fallback)
        return _clamp_threshold(fallback, fallback, label)
    if isinstance(value, bool):
        logger.warning(
            "%s value %r is a boolean, not a number; using default of %s",
            label, value, fallback,
        )
        return _clamp_threshold(fallback, fallback, label)
    try:
        numeric = float(value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: float of a huge Decimal/int can raise it.
        logger.warning(
            "%s value %r is not a valid number; using default of %s",
            label, value, fallback,
        )
        return _clamp_threshold(fallback, fallback, label)
    if numeric != numeric or numeric in (float('inf'), float('-inf')):
        # NaN fails every comparison below, so it must be rejected explicitly.
        logger.warning("%s value %r is not finite; using default of %s", label, value, fallback)
        return _clamp_threshold(fallback, fallback, label)
    if numeric < MIN_THRESHOLD_PERCENT or numeric > MAX_THRESHOLD_PERCENT:
        clamped = min(MAX_THRESHOLD_PERCENT, max(MIN_THRESHOLD_PERCENT, numeric))
        logger.warning(
            "%s value %s is outside the supported range %s-%s; using %s",
            label, numeric, MIN_THRESHOLD_PERCENT, MAX_THRESHOLD_PERCENT, clamped,
        )
        return clamped
    return numeric


def _clamp_threshold(value, fallback, label):
    """Clamp ``value`` into the threshold range, falling back when out of range.

    Args:
        value: Candidate percentage.
        fallback: Value to use when ``value`` is itself out of range.
        label: Setting name, used only for the WARNING message.

    Returns:
        A float within ``[MIN_THRESHOLD_PERCENT, MAX_THRESHOLD_PERCENT]``.
    """
    if MIN_THRESHOLD_PERCENT <= value <= MAX_THRESHOLD_PERCENT:
        return float(value)
    clamped_fallback = min(MAX_THRESHOLD_PERCENT, max(MIN_THRESHOLD_PERCENT, fallback))
    logger.warning(
        "%s default of %s is itself outside the supported range %s-%s; using %s",
        label, value, MIN_THRESHOLD_PERCENT, MAX_THRESHOLD_PERCENT, clamped_fallback,
    )
    return clamped_fallback


def log_config_default_divergences(cfg, expectations=None):
    """Warn about config keys whose configured value differs from its constant default.

    ADD-007 removed the *unit* mismatch, but it cannot detect a value that is the
    right unit and the wrong magnitude relative to the constant — the constant is
    not consulted once the key is present. A divergent value is legitimate for a
    hand-tuned setting, so it is never rewritten; the user is only told, per
    ADD-007's own argument that a change the user never sees is a change they
    cannot correct.

    Args:
        cfg: Loaded config mapping.
        expectations: Mapping of key -> constant default. Defaults to
            :data:`CONFIG_DEFAULT_ALIGNMENT`.

    Returns:
        List of human-readable descriptions of every divergence found.
    """
    expected_defaults = CONFIG_DEFAULT_ALIGNMENT if expectations is None else expectations
    divergences = []
    for key, default in expected_defaults.items():
        if key not in cfg:
            continue
        # quiet=True: this pass reports *divergences* only. Value-coercion
        # warnings are the single read path's job, so an unparseable value yields
        # one WARNING naming the key, not two that look like separate problems.
        configured = normalize_positive_int(cfg.get(key), default, name=key, quiet=True)
        if configured != default:
            description = (
                f"{key}: configured value {configured} differs from the code default of "
                f"{default}; the configured value is used"
            )
            logger.warning("Config value divergence: %s", description)
            divergences.append(description)
    return divergences


def log_timeout_truncations(cfg, maxima=None):
    """Report configured timeout values that exceed the supported maximum.

    The GUI spin buttons are bounded by :data:`TIMEOUT_MAX_SECONDS`, so a larger
    configured value cannot be represented in the UI and would otherwise be
    silently rewritten to the bound on the next save — the same class of
    unrecoverable, invisible value loss ADD-007 rejects. The value is clamped (see
    :func:`normalize_positive_int`) and this note names the key, the configured
    value and the applied maximum so the user can correct it.

    Args:
        cfg: Loaded config mapping.
        maxima: Mapping of timeout key -> supported upper bound in seconds.
            Defaults to :data:`TIMEOUT_MAX_SECONDS`.

    Returns:
        List of human-readable descriptions of every clamped timeout.
    """
    expected_maxima = TIMEOUT_MAX_SECONDS if maxima is None else maxima
    notes = []
    for key, maximum in expected_maxima.items():
        if key not in cfg:
            continue
        raw = cfg.get(key)
        try:
            # bool is a user error, not a magnitude: leave it to the read path.
            if isinstance(raw, bool):
                continue
            exceeds = int(raw) > maximum
        except (TypeError, ValueError, OverflowError):
            # Unparseable or non-finite: the read path already warns about the
            # coercion; this pass reports magnitude truncation only.
            continue
        if not exceeds:
            continue
        description = (
            f"{key}: configured value {raw} s exceeds the supported maximum of "
            f"{maximum} s; the value is clamped and saved back as {maximum} s"
        )
        logger.warning("Config timeout truncation: %s", description)
        notes.append(description)
    return notes


# ============================================================================
# System Directories (Safety)
# ============================================================================
SYSTEM_PROTECTED_DIRS = ('/', '/etc', '/sys', '/dev', '/proc', '/root')

# ============================================================================
# Detection Result Fields
# ============================================================================
RESULT_FIELD_FILE = 'file'
RESULT_FIELD_MEDIA_TYPE = 'media_type'
RESULT_FIELD_MODEL = 'model_name'
RESULT_FIELD_THRESHOLD = 'threshold_percent'
RESULT_FIELD_CONFIDENCE = 'confidence_percent'
RESULT_FIELD_NUDITY = 'nudity_detected'
RESULT_FIELD_CLASSES = 'detected_classes'
RESULT_FIELD_THUMBNAIL = 'thumbnail'
RESULT_FIELD_DATE = 'date_classified'

# ============================================================================
# GUI Styles
# ============================================================================
TREEVIEW_Heading_BACKGROUND = 'accent'
TREEVIEW_Heading_FOREGROUND = 'panel'
TREEVIEW_SELECTED_BACKGROUND = 'accent'
TREEVIEW_SELECTED_FOREGROUND = 'panel'

# ============================================================================
# Scan Progress
# ============================================================================
SCAN_PROGRESS_UPDATE_INTERVAL = 100  # Flush UI results every N files processed
