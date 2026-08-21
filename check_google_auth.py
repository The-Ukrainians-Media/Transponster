#!/usr/bin/env python3
"""Diagnose Google Drive access the way the bot actually does it.

Not a test — it talks to the live Drive API and depends on the machine's
credentials, so it lives outside pytest (a `test_` name would make pytest
collect it, and a network-dependent check has no business in the suite).

Run it when Drive uploads fail:

    python check_google_auth.py

Exits 0 when the bot could upload a transcript right now, 1 otherwise.
"""

import logging
import sys

from googleapiclient.errors import HttpError

from config import GOOGLE_APPLICATION_CREDENTIALS, GOOGLE_CREDENTIALS_JSON
from helpers import get_google_drive_service, get_or_create_shared_drive

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger(__name__)


def describe_credential_source() -> str | None:
    """Which env var the bot will authenticate with, if any."""
    if GOOGLE_CREDENTIALS_JSON:
        return "GOOGLE_CREDENTIALS_JSON (inline service-account JSON)"
    if GOOGLE_APPLICATION_CREDENTIALS:
        return f"GOOGLE_APPLICATION_CREDENTIALS ({GOOGLE_APPLICATION_CREDENTIALS})"
    return None


def main() -> int:
    source = describe_credential_source()
    if source is None:
        log.error("No credentials configured. Set GOOGLE_CREDENTIALS_JSON "
                  "or GOOGLE_APPLICATION_CREDENTIALS.")
        return 1
    log.info(f"Credentials: {source}")

    # Same call the upload path makes — if this returns None the bot is blind too.
    service = get_google_drive_service()
    if service is None:
        log.error("Could not build the Drive service. The credentials are set "
                  "but unusable — check the JSON is valid and the service "
                  "account still exists.")
        return 1
    log.info("Drive service built")

    try:
        service.files().list(pageSize=1).execute()
        log.info("Drive API reachable and the token is accepted")
    except HttpError as e:
        # Empty-but-authorised is fine; anything else is a real failure.
        if "insufficientFilePermissions" in str(e):
            log.warning("Token works, but this account can see no files yet")
        else:
            log.error(f"Drive API rejected the call: {e}")
            return 1
    except (TimeoutError, OSError) as e:
        # Reaching Google at all is the first thing that breaks on a locked-down
        # host. Say so plainly instead of unwinding a stack the reader can't use.
        log.error(f"Could not reach Google ({e.__class__.__name__}: {e}). "
                  "Check egress to oauth2.googleapis.com and "
                  "www.googleapis.com before suspecting the credentials.")
        return 1

    # The bot writes into a shared drive, so plain file access is not enough.
    try:
        drive_id = get_or_create_shared_drive(service)
    except Exception as e:
        log.error(f"Shared-drive lookup failed: {e}")
        return 1

    if not drive_id:
        # get_or_create_shared_drive only looks up — it never creates.
        log.error("No shared drive named 'Transponster' is visible to this "
                  "service account. Create it in Drive and share it with the "
                  "account; the bot will not make one for you.")
        return 1

    log.info(f"Shared drive ready (ID: {drive_id})")
    log.info("OK — the bot can upload transcripts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
