from dataclasses import dataclass

from app.core.config import get_settings
from app.models.user import UserRole


@dataclass(frozen=True)
class ADIdentity:
    username: str
    full_name: str
    email: str | None
    role: UserRole


class ADUnavailableError(RuntimeError):
    pass


def escape_ldap_filter(value: str) -> str:
    # Prevent LDAP filter injection per RFC 4515.
    escaped = value.replace("\\", r"\5c")
    escaped = escaped.replace("*", r"\2a")
    escaped = escaped.replace("(", r"\28")
    escaped = escaped.replace(")", r"\29")
    escaped = escaped.replace("\x00", r"\00")
    return escaped


def authenticate_ad(username: str, password: str) -> ADIdentity | None:
    settings = get_settings()
    if not settings.ad_enabled or not settings.ad_server_uri:
        raise ADUnavailableError("Active Directory integration is disabled")
    # F-37: Refuse cleartext LDAP SIMPLE bind in production unless ldaps:// or StartTLS is enabled.
    is_ldaps = settings.ad_server_uri.strip().lower().startswith("ldaps://")
    if settings.environment == "production" and not (is_ldaps or settings.ad_use_tls):
        raise ADUnavailableError("Cleartext LDAP bind is forbidden in production; enable AD_USE_TLS=true or use ldaps://")
    if not username or not password:
        return None

    try:
        import bonsai
    except ImportError as exc:
        raise ADUnavailableError("bonsai LDAP client is not installed") from exc

    clean_user = username.strip()
    if "\\" in clean_user or "@" in clean_user:
        bind_user = clean_user
        sam_account = clean_user.split("\\")[-1].split("@")[0]
    elif settings.ad_domain:
        bind_user = f"{settings.ad_domain}\\{clean_user}"
        sam_account = clean_user
    else:
        bind_user = clean_user
        sam_account = clean_user

    client = bonsai.LDAPClient(settings.ad_server_uri, tls=settings.ad_use_tls)
    if settings.ad_ca_cert_path:
        client.set_ca_cert(settings.ad_ca_cert_path)
    client.set_credentials("SIMPLE", user=bind_user, password=password)

    try:
        conn = client.connect(timeout=settings.ad_timeout_seconds)
    except bonsai.AuthenticationError:
        return None
    except Exception as exc:
        raise ADUnavailableError(f"AD unreachable: {exc}") from exc

    try:
        full_name = sam_account
        email: str | None = None
        role = UserRole.USER

        if settings.ad_base_dn:
            search_filter = settings.ad_user_search_filter.format(
                username=escape_ldap_filter(sam_account)
            )
            results = conn.search(
                settings.ad_base_dn,
                bonsai.LDAPSearchScope.SUB,
                search_filter,
                ["displayName", "cn", "mail", "memberOf"],
                timeout=settings.ad_timeout_seconds,
            )
            if results:
                entry = results[0]
                if entry.get("displayName"):
                    full_name = str(entry["displayName"][0])
                elif entry.get("cn"):
                    full_name = str(entry["cn"][0])
                if entry.get("mail"):
                    email = str(entry["mail"][0])
                if settings.ad_admin_group_dn and entry.get("memberOf"):
                    admin_dn = settings.ad_admin_group_dn.strip().lower()
                    groups = [str(g).strip().lower() for g in entry["memberOf"]]
                    if admin_dn in groups:
                        role = UserRole.ADMIN

        return ADIdentity(
            username=sam_account.lower(),
            full_name=full_name,
            email=email,
            role=role,
        )
    finally:
        conn.close()
