import os
import json
import base64
import logging
from typing import Optional, Dict, Any
from fastapi import HTTPException, status

import firebase_admin
from firebase_admin import credentials, auth

from backend.config import settings

logger = logging.getLogger("resume_screener")

_firebase_app: Optional[firebase_admin.App] = None
_init_error: Optional[str] = None

# Ordered from highest to lowest precedence when multiple credential env vars are set.
FIREBASE_CREDENTIAL_PRECEDENCE = (
    "FIREBASE_CREDENTIALS_JSON",
    "FIREBASE_SERVICE_ACCOUNT_KEY",
    "FIREBASE_SERVICE_ACCOUNT_KEY_PATH",
)


def _resolve_credential_source() -> tuple[Optional[str], str]:
    """
    Selects the highest-precedence non-empty Firebase credential configuration.

    Precedence order:
    1. FIREBASE_CREDENTIALS_JSON (inline JSON or base64-encoded JSON)
    2. FIREBASE_SERVICE_ACCOUNT_KEY (legacy alias: inline JSON, base64-encoded JSON, or file path)
    3. FIREBASE_SERVICE_ACCOUNT_KEY_PATH (local file path to service account JSON)
    """
    configured: list[tuple[str, str]] = []
    for env_name in FIREBASE_CREDENTIAL_PRECEDENCE:
        raw_val = getattr(settings, env_name, "")
        if isinstance(raw_val, str) and raw_val.strip():
            configured.append((env_name, raw_val.strip()))

    if not configured:
        return None, ""

    selected_name, selected_value = configured[0]
    if len(configured) > 1:
        configured_names = ", ".join(name for name, _ in configured)
        logger.warning(
            "Multiple Firebase credential environment variables are configured (%s); "
            "using %s based on precedence.",
            configured_names,
            selected_name,
        )
    return selected_name, selected_value


def _load_credential(source_name: str, raw_key: str) -> Optional[credentials.Certificate]:
    """Loads a Firebase Certificate from raw JSON, base64-encoded JSON, or a file path."""
    # 1. Check if the string is base64-encoded JSON
    if not raw_key.startswith("{") and not os.path.exists(raw_key):
        try:
            decoded_bytes = base64.b64decode(raw_key)
            decoded_str = decoded_bytes.decode("utf-8").strip()
            if decoded_str.startswith("{") and decoded_str.endswith("}"):
                raw_key = decoded_str
                logger.info("Decoded base64-encoded Firebase service account credential from %s.", source_name)
        except Exception:
            pass

    # 2. Try parsing raw JSON credential string
    if raw_key.startswith("{") and raw_key.endswith("}"):
        try:
            key_dict = json.loads(raw_key)
            cred = credentials.Certificate(key_dict)
            logger.info("Initializing Firebase Admin SDK using JSON service account credential from %s.", source_name)
            return cred
        except Exception as json_err:
            logger.error(
                "Failed to parse Firebase service account credentials from %s as JSON: %s",
                source_name,
                json_err,
            )
            raise json_err

    # 3. Try loading from file path
    if os.path.exists(raw_key):
        cred = credentials.Certificate(raw_key)
        logger.info(
            "Initializing Firebase Admin SDK using service account file from %s at: %s",
            source_name,
            raw_key,
        )
        return cred

    logger.warning(
        "Firebase service account credential in %s was provided but is neither valid JSON nor an existing file path.",
        source_name,
    )
    return None


def get_firebase_admin_app() -> Optional[firebase_admin.App]:
    """
    Lazily initializes and returns the singleton Firebase Admin App.

    Credential-loading precedence (highest to lowest):
    1. FIREBASE_CREDENTIALS_JSON: JSON string or base64-encoded JSON string (cloud deployment)
    2. FIREBASE_SERVICE_ACCOUNT_KEY: Legacy alias supporting JSON, base64-encoded JSON, or file path
    3. FIREBASE_SERVICE_ACCOUNT_KEY_PATH: Local file path to service account JSON
    4. Application Default Credentials (ADC) with optional FIREBASE_PROJECT_ID
    """
    global _firebase_app, _init_error

    if _firebase_app is not None:
        return _firebase_app

    # Check if already initialized by default
    if firebase_admin._apps:
        _firebase_app = firebase_admin.get_app()
        return _firebase_app

    source_name, raw_key = _resolve_credential_source()
    raw_project_id = getattr(settings, "FIREBASE_PROJECT_ID", "")
    project_id = raw_project_id.strip() if isinstance(raw_project_id, str) else ""

    try:
        cred = _load_credential(source_name, raw_key) if source_name and raw_key else None

        if cred is not None:
            _firebase_app = firebase_admin.initialize_app(cred, options={"projectId": project_id} if project_id else None)
        else:
            # Fallback to Application Default Credentials or project options
            logger.info("Initializing Firebase Admin SDK using project credentials for project: %s", project_id)
            if project_id:
                _firebase_app = firebase_admin.initialize_app(options={"projectId": project_id})
            else:
                _firebase_app = firebase_admin.initialize_app()

        _init_error = None
        logger.info("Firebase Admin SDK initialized successfully.")
        return _firebase_app

    except Exception as e:
        _init_error = str(e)
        logger.critical("Firebase Admin SDK initialization failed: %s", e)
        return None


DEFAULT_CLOCK_SKEW_SECONDS: int = 5


def verify_firebase_id_token(
    id_token: str,
    check_revoked: bool = False,
    clock_skew_seconds: int = DEFAULT_CLOCK_SKEW_SECONDS,
) -> Dict[str, Any]:
    """
    Verifies a Firebase ID token using the Firebase Admin SDK.
    Extracts trusted server-side claims including 'uid' and 'email'.
    Raises clean HTTP 401 for token issues and HTTP 503 for configuration errors without leaking secrets.
    Accepts clock_skew_seconds (default 5) to tolerate minor timestamp drift / network latency boundary gaps.
    """
    app = get_firebase_admin_app()
    if app is None:
        logger.error("Authentication failure: Firebase Admin is not initialized. Error: %s", _init_error)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is currently unavailable. Please contact system administrator."
        )

    if not id_token or not isinstance(id_token, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or malformed authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        decoded_token = auth.verify_id_token(
            id_token,
            check_revoked=check_revoked,
            clock_skew_seconds=clock_skew_seconds,
        )
        return decoded_token

    except auth.RevokedIdTokenError as e:
        logger.warning("Firebase token verification failed (revoked): %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has been revoked. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except auth.ExpiredIdTokenError as e:
        logger.info("Firebase token verification failed (expired): %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except auth.InvalidIdTokenError as e:
        logger.warning("Firebase token verification failed (invalid): %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as e:
        logger.error("Unexpected error during Firebase token verification: %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )
