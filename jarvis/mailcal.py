"""Email (IMAP/SMTP) + calendar (CalDAV) for JARVIS.

Credentials come ONLY from environment variables (or .env via the CLI's
config loading) — never hardcoded, never printed in full:

  JARVIS_IMAP_HOST, JARVIS_IMAP_PORT (993), JARVIS_IMAP_USER,
  JARVIS_IMAP_PASSWORD, JARVIS_IMAP_SSL (1)
  JARVIS_SMTP_HOST, JARVIS_SMTP_PORT (587), JARVIS_SMTP_USER,
  JARVIS_SMTP_PASSWORD, JARVIS_SMTP_FROM, JARVIS_SMTP_TLS
      (ssl | starttls | none; default: ssl on port 465, else starttls)
  JARVIS_CALDAV_URL, JARVIS_CALDAV_USER, JARVIS_CALDAV_PASSWORD

The same names without the JARVIS_ prefix (SMTP_HOST, CALDAV_URL, ...)
are also accepted. Sending mail and adding calendar events require
``confirmed=True``. Calendar needs the optional ``caldav`` package
(pip install caldav); email uses only the standard library.
"""
from __future__ import annotations

import email
import email.policy
import imaplib
import importlib.util
import os
import smtplib
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from typing import Any, Mapping


class MailCalError(Exception):
    pass


def _env(env: Mapping[str, str] | None, *names: str) -> str:
    source = os.environ if env is None else env
    for name in names:
        value = (source.get(name) or "").strip()
        if value:
            return value
    return ""


def _env_int(env: Mapping[str, str] | None, names: tuple[str, ...],
             default: int) -> int:
    raw = _env(env, *names)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _masked(value: str) -> str:
    if not value:
        return "(not set)"
    if "@" in value:
        local, _, domain = value.partition("@")
        return f"{local[:1]}***@{domain}" if local else f"***@{domain}"
    return value[:2] + "***" if len(value) > 2 else "***"


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

@dataclass
class MailConfig:
    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""
    imap_ssl: bool = True
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_tls: str = ""  # ssl | starttls | none ("" = auto by port)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "MailConfig":
        return cls(
            imap_host=_env(env, "JARVIS_IMAP_HOST", "IMAP_HOST"),
            imap_port=_env_int(env, ("JARVIS_IMAP_PORT", "IMAP_PORT"), 993),
            imap_user=_env(env, "JARVIS_IMAP_USER", "IMAP_USER",
                           "JARVIS_EMAIL_ADDRESS"),
            imap_password=_env(env, "JARVIS_IMAP_PASSWORD", "IMAP_PASSWORD", "JARVIS_EMAIL_PASSWORD"),
            imap_ssl=_env(env, "JARVIS_IMAP_SSL", "IMAP_SSL").lower()
            not in ("0", "false", "no"),
            smtp_host=_env(env, "JARVIS_SMTP_HOST", "SMTP_HOST"),
            smtp_port=_env_int(env, ("JARVIS_SMTP_PORT", "SMTP_PORT"), 587),
            smtp_user=_env(env, "JARVIS_SMTP_USER", "SMTP_USER",
                           "JARVIS_EMAIL_ADDRESS"),
            smtp_password=_env(env, "JARVIS_SMTP_PASSWORD", "SMTP_PASSWORD", "JARVIS_EMAIL_PASSWORD"),
            smtp_from=_env(env, "JARVIS_SMTP_FROM", "SMTP_FROM",
                           "JARVIS_EMAIL_ADDRESS"),
            smtp_tls=_env(env, "JARVIS_SMTP_TLS", "SMTP_TLS").lower(),
        )

    @property
    def imap_configured(self) -> bool:
        return bool(self.imap_host and self.imap_user and self.imap_password)

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and (self.smtp_from or self.smtp_user))

    @property
    def sender(self) -> str:
        return self.smtp_from or self.smtp_user

    @property
    def tls_mode(self) -> str:
        if self.smtp_tls in ("ssl", "starttls", "none"):
            return self.smtp_tls
        return "ssl" if self.smtp_port == 465 else "starttls"


@dataclass
class CalendarConfig:
    url: str = ""
    user: str = ""
    password: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "CalendarConfig":
        return cls(
            url=_env(env, "JARVIS_CALDAV_URL", "CALDAV_URL"),
            user=_env(env, "JARVIS_CALDAV_USER", "CALDAV_USER",
                      "JARVIS_CALDAV_USERNAME"),
            password=_env(env, "JARVIS_CALDAV_PASSWORD", "CALDAV_PASSWORD"),
        )

    @property
    def configured(self) -> bool:
        return bool(self.url and self.user and self.password)


def mail_status(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Configuration status with secrets masked (safe to print)."""
    cfg = MailConfig.from_env(env)
    missing = [name for name, value in (
        ("JARVIS_IMAP_HOST", cfg.imap_host),
        ("JARVIS_IMAP_USER", cfg.imap_user),
        ("JARVIS_IMAP_PASSWORD", cfg.imap_password),
        ("JARVIS_SMTP_HOST", cfg.smtp_host),
    ) if not value]
    return {
        "imap_configured": cfg.imap_configured,
        "smtp_configured": cfg.smtp_configured,
        "imap_host": cfg.imap_host or "(not set)",
        "imap_port": cfg.imap_port,
        "imap_user": _masked(cfg.imap_user),
        "imap_password": "(set)" if cfg.imap_password else "(not set)",
        "smtp_host": cfg.smtp_host or "(not set)",
        "smtp_port": cfg.smtp_port,
        "smtp_user": _masked(cfg.smtp_user),
        "smtp_password": "(set)" if cfg.smtp_password else "(not set)",
        "smtp_from": _masked(cfg.sender),
        "smtp_tls": cfg.tls_mode,
        "missing": missing,
    }


def caldav_available() -> bool:
    """True when the optional caldav package can be found.

    Never raises: a missing *or broken* optional install (common in
    a frozen EXE without the package) must not crash startup,
    doctor, or mail — calendar features just report unavailable.
    The package itself is imported lazily in _require_caldav.
    """
    try:
        return importlib.util.find_spec("caldav") is not None
    except Exception:
        return False


def calendar_status(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    cfg = CalendarConfig.from_env(env)
    return {
        "configured": cfg.configured,
        "url": cfg.url or "(not set)",
        "user": _masked(cfg.user),
        "password": "(set)" if cfg.password else "(not set)",
        "caldav_installed": caldav_available(),
        "missing": [name for name, value in (
            ("JARVIS_CALDAV_URL", cfg.url),
            ("JARVIS_CALDAV_USER", cfg.user),
            ("JARVIS_CALDAV_PASSWORD", cfg.password),
        ) if not value],
    }


def _require_imap(cfg: MailConfig) -> None:
    if not cfg.imap_configured:
        raise MailCalError(
            "ইমেইল (IMAP) সেটআপ করা নেই। .env / environment-এ "
            "JARVIS_IMAP_HOST, JARVIS_IMAP_USER ও JARVIS_IMAP_PASSWORD "
            "সেট করুন। (IMAP not configured: set JARVIS_IMAP_HOST, "
            "JARVIS_IMAP_USER and JARVIS_IMAP_PASSWORD.)")


def _require_smtp(cfg: MailConfig) -> None:
    if not cfg.smtp_configured:
        raise MailCalError(
            "ইমেইল পাঠানো (SMTP) সেটআপ করা নেই। JARVIS_SMTP_HOST ও "
            "JARVIS_SMTP_USER (বা JARVIS_SMTP_FROM) সেট করুন। "
            "(SMTP not configured: set JARVIS_SMTP_HOST and "
            "JARVIS_SMTP_USER or JARVIS_SMTP_FROM.)")


def _require_caldav(cfg: CalendarConfig):
    if not cfg.configured:
        raise MailCalError(
            "ক্যালেন্ডার (CalDAV) সেটআপ করা নেই। JARVIS_CALDAV_URL, "
            "JARVIS_CALDAV_USER ও JARVIS_CALDAV_PASSWORD সেট করুন। "
            "(CalDAV not configured: set JARVIS_CALDAV_URL, "
            "JARVIS_CALDAV_USER and JARVIS_CALDAV_PASSWORD.)")
    if not caldav_available():
        raise MailCalError(
            "ক্যালেন্ডারের জন্য caldav প্যাকেজ দরকার: pip install caldav "
            "(Calendar needs the optional package: pip install caldav)")
    try:
        import caldav
    except Exception as exc:  # broken optional install / frozen EXE
        raise MailCalError(
            "caldav প্যাকেজ লোড করা যায়নি — আবার ইনস্টল করুন: "
            "pip install --force-reinstall caldav "
            f"(caldav package failed to load: {exc}; reinstall with "
            "pip install --force-reinstall caldav)") from exc

    return caldav


# --------------------------------------------------------------------------
# Pure parsing / building helpers (offline-testable)
# --------------------------------------------------------------------------

def _decode_header_value(value: str | None) -> str:
    if not value:
        return ""
    parts = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", "replace"))
        else:
            parts.append(chunk)
    return "".join(parts).strip()


def parse_email_headers(raw: bytes | str) -> dict[str, str]:
    """Subject/From/To/Date/Message-ID from a raw RFC822 message."""
    message = email.message_from_bytes(
        raw if isinstance(raw, bytes) else raw.encode("utf-8"),
        policy=email.policy.default)
    return {
        "subject": _decode_header_value(str(message.get("Subject", ""))),
        "from": _decode_header_value(str(message.get("From", ""))),
        "to": _decode_header_value(str(message.get("To", ""))),
        "date": str(message.get("Date", "")).strip(),
        "message_id": str(message.get("Message-ID", "")).strip(),
    }


def _message_body(message: email.message.Message) -> str:
    if message.is_multipart():
        for part in message.walk():
            if (part.get_content_type() == "text/plain"
                    and "attachment" not in str(
                        part.get("Content-Disposition", ""))):
                payload = part.get_payload(decode=True) or b""
                return payload.decode(
                    part.get_content_charset() or "utf-8", "replace").strip()
        return ""
    payload = message.get_payload(decode=True)
    if payload is None:
        return str(message.get_payload() or "").strip()
    return payload.decode(
        message.get_content_charset() or "utf-8", "replace").strip()


def parse_email_message(raw: bytes | str) -> dict[str, str]:
    """Headers + plain-text body from a raw RFC822 message."""
    raw_bytes = raw if isinstance(raw, bytes) else raw.encode("utf-8")
    result = parse_email_headers(raw_bytes)
    message = email.message_from_bytes(raw_bytes, policy=email.policy.default)
    result["body"] = _message_body(message)
    return result


def build_email_message(to: str, subject: str, body: str,
                        from_addr: str) -> EmailMessage:
    message = EmailMessage()
    message["To"] = to
    message["From"] = formataddr(parseaddr(from_addr)) if from_addr else ""
    message["Subject"] = subject
    message.set_content(body)
    return message


def build_imap_search(query: str) -> str:
    """IMAP search criteria matching subject or sender (quotes escaped)."""
    cleaned = query.replace("\\", "\\\\").replace('"', '\\"').strip()
    if not cleaned:
        return "ALL"
    return f'(OR SUBJECT "{cleaned}" FROM "{cleaned}")'


def _ical_escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r\n", "\\n")
            .replace("\n", "\\n"))


def _ical_unescape(text: str) -> str:
    return (text.replace("\\n", "\n").replace("\\,", ",")
            .replace("\\;", ";").replace("\\\\", "\\"))


def _ical_datetime(moment: datetime) -> str:
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
        return moment.strftime("%Y%m%dT%H%M%SZ")
    return moment.strftime("%Y%m%dT%H%M%S")


def _parse_ical_datetime(value: str) -> datetime | None:
    value = value.strip()
    for fmt, aware in (("%Y%m%dT%H%M%SZ", True), ("%Y%m%dT%H%M%S", False),
                       ("%Y%m%d", False)):
        try:
            parsed = datetime.strptime(value, fmt)
            return parsed.replace(tzinfo=timezone.utc) if aware else parsed
        except ValueError:
            continue
    return None


def build_icalendar(title: str, start: datetime, end: datetime,
                    description: str = "", location: str = "",
                    uid: str | None = None,
                    now: datetime | None = None) -> str:
    """One VEVENT wrapped in a VCALENDAR (RFC 5545 text, CRLF lines)."""
    event_uid = uid or f"{uuid.uuid4()}@jarvis"
    stamp = _ical_datetime(now or datetime.now(timezone.utc))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//JARVIS//mailcal//EN",
        "BEGIN:VEVENT",
        f"UID:{event_uid}",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{_ical_datetime(start)}",
        f"DTEND:{_ical_datetime(end)}",
        f"SUMMARY:{_ical_escape(title)}",
    ]
    if description:
        lines.append(f"DESCRIPTION:{_ical_escape(description)}")
    if location:
        lines.append(f"LOCATION:{_ical_escape(location)}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


def parse_icalendar_events(text: str) -> list[dict[str, Any]]:
    """Extract events (title/start/end/description/location/uid) from
    iCalendar text. Unfolded continuation lines are handled."""
    unfolded = text.replace("\r\n ", "").replace("\n ", "")
    events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in unfolded.replace("\r\n", "\n").split("\n"):
        if line == "BEGIN:VEVENT":
            current = {"title": "", "start": None, "end": None,
                       "description": "", "location": "", "uid": ""}
        elif line == "END:VEVENT" and current is not None:
            events.append(current)
            current = None
        elif current is not None and ":" in line:
            key, _, value = line.partition(":")
            key = key.split(";")[0].upper()
            if key == "SUMMARY":
                current["title"] = _ical_unescape(value)
            elif key == "DTSTART":
                current["start"] = _parse_ical_datetime(value)
            elif key == "DTEND":
                current["end"] = _parse_ical_datetime(value)
            elif key == "DESCRIPTION":
                current["description"] = _ical_unescape(value)
            elif key == "LOCATION":
                current["location"] = _ical_unescape(value)
            elif key == "UID":
                current["uid"] = value.strip()
    return events


# --------------------------------------------------------------------------
# Email operations
# --------------------------------------------------------------------------

def _imap_connect(cfg: MailConfig):
    factory = imaplib.IMAP4_SSL if cfg.imap_ssl else imaplib.IMAP4
    try:
        conn = factory(cfg.imap_host, cfg.imap_port)
        conn.login(cfg.imap_user, cfg.imap_password)
    except (imaplib.IMAP4.error, OSError) as exc:
        raise MailCalError(
            f"IMAP সার্ভারে সংযোগ/লগইন ব্যর্থ: {exc} "
            f"(IMAP connect/login failed: {exc})") from exc
    return conn


def _fetch_messages(cfg: MailConfig, criteria: str, limit: int,
                    folder: str) -> list[dict[str, Any]]:
    _require_imap(cfg)
    conn = _imap_connect(cfg)
    try:
        status, _ = conn.select(folder, readonly=True)
        if status != "OK":
            raise MailCalError(
                f"মেইল ফোল্ডার খোলা যায়নি: {folder} "
                f"(could not open mail folder: {folder})")
        status, data = conn.search(None, criteria)
        if status != "OK" or not data or not data[0]:
            return []
        ids = data[0].split()[-max(1, limit):]
        messages = []
        for msg_id in reversed(ids):  # newest first
            status, fetched = conn.fetch(msg_id, "(RFC822)")
            if status != "OK" or not fetched:
                continue
            raw = next((item[1] for item in fetched
                        if isinstance(item, tuple) and len(item) > 1), None)
            if raw is None:
                continue
            parsed = parse_email_message(raw)
            parsed["id"] = msg_id.decode("ascii", "replace") \
                if isinstance(msg_id, bytes) else str(msg_id)
            messages.append(parsed)
        return messages
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def list_recent_mail(limit: int = 10, folder: str = "INBOX",
                     config: MailConfig | None = None) -> list[dict[str, Any]]:
    """Newest messages first: dicts with subject/from/to/date/body/id."""
    return _fetch_messages(config or MailConfig.from_env(), "ALL",
                           limit, folder)


def search_mail(query: str, limit: int = 20, folder: str = "INBOX",
                config: MailConfig | None = None) -> list[dict[str, Any]]:
    """Search subject/sender for *query* (newest first)."""
    if not query.strip():
        raise MailCalError("খালি সার্চ করা যাবে না। (Empty mail search.)")
    return _fetch_messages(config or MailConfig.from_env(),
                           build_imap_search(query), limit, folder)


def send_mail(to: str, subject: str, body: str,
              confirmed: bool = False,
              config: MailConfig | None = None) -> str:
    """Send an email. Refuses without confirmed=True."""
    if not confirmed:
        raise MailCalError(
            "নিশ্চিতকরণ ছাড়া ইমেইল পাঠানো যাবে না — কিছুই পাঠানো হয়নি। "
            "(Confirmation required: pass confirmed=True / --yes to "
            "send mail.)")
    if "@" not in to or not to.strip():
        raise MailCalError(
            f"সঠিক প্রাপকের ইমেইল নয়: {to!r} "
            f"(not a valid recipient address: {to!r})")
    cfg = config or MailConfig.from_env()
    _require_smtp(cfg)
    message = build_email_message(to.strip(), subject, body, cfg.sender)
    try:
        if cfg.tls_mode == "ssl":
            server = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port,
                                      timeout=30)
        else:
            server = smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=30)
        with server:
            if cfg.tls_mode == "starttls":
                server.starttls()
            if cfg.smtp_user and cfg.smtp_password:
                server.login(cfg.smtp_user, cfg.smtp_password)
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise MailCalError(
            f"ইমেইল পাঠানো ব্যর্থ: {exc} (sending mail failed: {exc})") from exc
    return f"Mail sent to {to.strip()}: {subject}"


# --------------------------------------------------------------------------
# Calendar operations (CalDAV)
# --------------------------------------------------------------------------

def _calendar(cfg: CalendarConfig):
    caldav = _require_caldav(cfg)
    try:
        client = caldav.DAVClient(url=cfg.url, username=cfg.user,
                                  password=cfg.password)
        calendars = client.principal().calendars()
    except Exception as exc:
        raise MailCalError(
            f"CalDAV সার্ভারে সংযোগ ব্যর্থ: {exc} "
            f"(CalDAV connect failed: {exc})") from exc
    if not calendars:
        raise MailCalError(
            "কোনো ক্যালেন্ডার পাওয়া যায়নি। (No calendar found on server.)")
    return calendars[0]


def list_events(days: int = 7, config: CalendarConfig | None = None,
                now: datetime | None = None) -> list[dict[str, Any]]:
    """Events starting within the next *days* days, soonest first."""
    cfg = config or CalendarConfig.from_env()
    calendar = _calendar(cfg)
    start = now or datetime.now(timezone.utc)
    end = start + timedelta(days=max(1, days))
    try:
        try:
            found = calendar.date_search(start=start, end=end)
        except (AttributeError, TypeError):
            found = calendar.search(event=True, start=start, end=end)
    except Exception as exc:
        raise MailCalError(
            f"ইভেন্ট পড়া ব্যর্থ: {exc} (reading events failed: {exc})") from exc
    events: list[dict[str, Any]] = []
    for item in found:
        data = getattr(item, "data", "") or ""
        if isinstance(data, bytes):
            data = data.decode("utf-8", "replace")
        events.extend(parse_icalendar_events(str(data)))
    events.sort(key=lambda e: e["start"] or datetime.max.replace(
        tzinfo=timezone.utc))
    return events


def _coerce_datetime(value: datetime | str, field: str) -> datetime:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise MailCalError(
            f"{field} সময় বোঝা যায়নি: {value!r} — ISO ফরম্যাট ব্যবহার "
            f"করুন, যেমন 2026-12-24T09:00। "
            f"(cannot parse {field} time {value!r}; use ISO format)") from exc


def add_event(title: str, start: datetime | str, end: datetime | str,
              confirmed: bool = False, description: str = "",
              location: str = "",
              config: CalendarConfig | None = None) -> dict[str, Any]:
    """Add a calendar event. Refuses without confirmed=True."""
    if not confirmed:
        raise MailCalError(
            "নিশ্চিতকরণ ছাড়া ক্যালেন্ডার ইভেন্ট যোগ করা যাবে না — কিছুই "
            "যোগ হয়নি। (Confirmation required: pass confirmed=True / "
            "--yes to add an event.)")
    if not title.strip():
        raise MailCalError("ইভেন্টের শিরোনাম খালি। (Empty event title.)")
    start_dt = _coerce_datetime(start, "start")
    end_dt = _coerce_datetime(end, "end")
    if end_dt <= start_dt:
        raise MailCalError(
            "শেষের সময় শুরুর পরে হতে হবে। "
            "(Event end must be after its start.)")
    cfg = config or CalendarConfig.from_env()
    calendar = _calendar(cfg)
    uid = f"{uuid.uuid4()}@jarvis"
    ical = build_icalendar(title.strip(), start_dt, end_dt,
                           description=description, location=location,
                           uid=uid)
    try:
        if hasattr(calendar, "save_event"):
            calendar.save_event(ical)
        else:
            calendar.add_event(ical)
    except Exception as exc:
        raise MailCalError(
            f"ইভেন্ট যোগ করা ব্যর্থ: {exc} (adding event failed: {exc})") from exc
    return {"title": title.strip(), "start": start_dt, "end": end_dt,
            "uid": uid}
