import hashlib
import logging
import os
import tempfile
from collections.abc import Callable

from . import auth, auth_command, config

logger = logging.getLogger(__name__)


def _write_marker(digest: str) -> None:
    path = config.seed_marker_path()
    descriptor, temp_path = tempfile.mkstemp(dir=path.parent, prefix=".seeded-")
    try:
        with os.fdopen(descriptor, "w") as handle:
            handle.write(digest)
        os.replace(temp_path, path)
    except BaseException:
        os.unlink(temp_path)
        raise


def seed_from_env(
    connect: Callable[
        [dict[str, str]], tuple[int, bool]
    ] = auth_command.connect_with_profile,
) -> bool:
    """Seeds only when the secret changes, so a restart never replaces the
    session MFP has since rotated with the older seed."""
    value = (config.seed_cookie_env() or "").strip()
    if not value:
        return False
    if config.cookie_env():
        logger.warning("MFP_SEED_COOKIE ignored: MFP_COOKIE takes precedence")
        return False
    digest = hashlib.sha256(value.encode()).hexdigest()
    marker = config.seed_marker_path()
    if marker.exists() and marker.read_text() == digest:
        return False
    code, profile_failed = connect(auth.parse_cookie_input(value))
    if code != 0:
        logger.error(
            "MFP_SEED_COOKIE did not authenticate with MyFitnessPal; "
            "update the secret with a fresh session cookie"
        )
        return False
    if profile_failed:
        logger.warning(
            "MFP_SEED_COOKIE connected, but the auto-refresh browser profile "
            "could not be seeded; retrying on the next start"
        )
        return False
    _write_marker(digest)
    return True
