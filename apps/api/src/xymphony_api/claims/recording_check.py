"""Read-only local recording preflight. No provider requests or directory writes."""

import json

from dotenv import load_dotenv

from xymphony_api.claims.call_recording import MediaSettings, PrivateRecordings
from xymphony_api.config import get_settings


def inspect_storage(settings: MediaSettings) -> dict[str, bool]:
    valid_root = False
    if settings.root:
        try:
            # Checks absolute path, existence, every ancestor and output containment.
            # Does not open/create this deliberately nonexistent diagnostic filename.
            PrivateRecordings(settings).path("0" * 32 + ".ogg")
            valid_root = True
        except (OSError, ValueError):
            pass
    return {
        "recording_enabled": settings.enabled,
        "private_root_configured": settings.root is not None,
        "private_root_valid": valid_root,
        "egress_path_configured": bool(settings.egress_root),
        # Presence cannot establish both processes see the SAME bytes or private ACLs.
        "shared_mount_verified": False,
        "private_acl_verified": False,
    }


def main() -> None:
    load_dotenv()
    checks = inspect_storage(MediaSettings())
    checks["livekit_credentials_present"] = get_settings().livekit_configured
    print(
        json.dumps(
            {
                "local_configuration_only": checks,
                "live_egress": "NOT_TESTED",
                "note": "Requires independently provisioned egress "
                "and matching private filesystem mount",
            }
        )
    )
    raise SystemExit(0 if checks["private_root_valid"] and checks["egress_path_configured"] else 2)


if __name__ == "__main__":
    main()
