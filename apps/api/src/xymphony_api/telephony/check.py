"""Safe local configuration inventory. No network requests or credential output."""

import json

from xymphony_api.config import get_settings
from xymphony_api.telephony.config import TelephonySettings


def main() -> None:
    base, config = get_settings(), TelephonySettings()
    checks = {
        "TELEPHONY_ENABLED": config.telephony_enabled,
        "LIVEKIT_URL": bool(base.livekit_url),
        "LIVEKIT_API_KEY": bool(base.livekit_api_key),
        "LIVEKIT_API_SECRET": bool(base.livekit_api_secret),
        "TELEPHONY_TRUNK_ID": bool(config.telephony_trunk_id),
        "TELEPHONY_CALLER_ID": bool(config.telephony_caller_id),
        "TELEPHONY_DESTINATIONS": bool(config.telephony_destinations),
        "TELEPHONY_ALLOWED_COUNTRIES": bool(config.telephony_allowed_countries),
        "TELEPHONY_CALL_RESERVE_MICROUNITS": config.telephony_call_reserve_microunits > 0,
        "TELEPHONY_DAILY_BUDGET_MICROUNITS": config.telephony_daily_budget_microunits > 0,
        "ASSEMBLYAI_API_KEY": bool(base.assemblyai_api_key),
        "ELEVENLABS_API_KEY": bool(base.elevenlabs_api_key),
        "GROQ_API_KEY": bool(base.groq_api_key),
    }
    print(json.dumps({"configuration_presence_only": checks, "carrier_connectivity": "UNVERIFIED"}))


if __name__ == "__main__":
    main()
