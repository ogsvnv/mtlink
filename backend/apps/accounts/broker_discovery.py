from hashlib import sha256
from ipaddress import ip_address
from urllib.parse import urlsplit

from django.db import transaction
from django.utils.text import slugify

from apps.accounts.models import Broker, BrokerServer
from apps.gateway.mt5 import MT5AdapterClient


class BrokerResolutionError(ValueError):
    """Raised when a web-terminal URL cannot be mapped to one MT5 server."""


def _host(value):
    candidate = value if "://" in value else f"https://{value}"
    try:
        return (urlsplit(candidate).hostname or "").strip(".").lower()
    except ValueError:
        return ""


def _validate_web_terminal_url(value):
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").strip(".").lower()
    except ValueError:
        host = ""
        parsed = None

    try:
        port = parsed.port if parsed is not None else None
    except ValueError:
        port = -1

    if (
        parsed is None
        or parsed.scheme.lower() != "https"
        or not host
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or parsed.query
        or parsed.fragment
    ):
        raise BrokerResolutionError(
            "Укажите HTTPS-адрес веб-терминала без логина, пароля и параметров."
        )
    try:
        ip_address(host)
    except ValueError:
        pass
    else:
        raise BrokerResolutionError(
            "Укажите доменное имя веб-терминала, а не IP-адрес."
        )
    if "." not in host or host.endswith((".local", ".localhost")):
        raise BrokerResolutionError("Не удалось определить домен брокера.")

    path = parsed.path.rstrip("/")
    return host, f"https://{parsed.netloc.lower()}{path}"


def _company_search_terms(host):
    service_labels = {
        "www", "web", "terminal", "mt5", "trade", "trading",
        "login", "my", "client", "secure", "platform",
    }
    domain_suffixes = {
        "com", "net", "org", "co", "ru", "uk", "fr", "de", "eu",
        "io", "info", "biz", "app", "online", "xyz", "me", "us",
        "au", "ca", "es", "it", "nl", "ch", "at", "pl", "in",
    }
    labels = [
        label for label in reversed(host.split("."))
        if label not in service_labels and label not in domain_suffixes
    ]
    return tuple(dict.fromkeys(labels))


def _site_matches(host, site):
    site_host = _host(site)
    if not site_host or "." not in site_host:
        return False
    return host == site_host or host.endswith(f".{site_host}")


def _broker_slug(company, host):
    base = slugify(company)[:54].strip("-") or "mt5-broker"
    existing = Broker.objects.filter(slug=base).first()
    if existing is None:
        return base

    existing_host = _host(existing.web_terminal_url) if existing.web_terminal_url else ""
    if not existing_host or (
        existing_host == host
        or existing_host.endswith(f".{host}")
        or host.endswith(f".{existing_host}")
    ):
        return base
    return f"{base}-{sha256(host.encode()).hexdigest()[:8]}"


def resolve_web_terminal(web_terminal_url):
    host, normalized_url = _validate_web_terminal_url(web_terminal_url)

    client = MT5AdapterClient()
    search_terms = _company_search_terms(host)
    search_succeeded = False
    matches = []
    for term in search_terms:
        try:
            result = client.get(
                "/v1/servers/search",
                params={"company": term},
            )
            search_succeeded = True
        except Exception:
            continue

        for company in result.get("results", []):
            company_name = str(company.get("company") or "").strip()
            for server in company.get("servers", []):
                if company_name and server.get("name") and _site_matches(
                    host, str(server.get("site") or "")
                ):
                    matches.append((company_name, server))

    if not search_succeeded:
        raise BrokerResolutionError(
            "Каталог MT5 сейчас недоступен. Повторите подключение позже."
        )

    unique = {}
    for company_name, server in matches:
        unique[(company_name, server["name"])] = server
    matches = [(company, server) for (company, _), server in unique.items()]

    if not matches:
        raise BrokerResolutionError(
            "Брокер для этого веб-терминала не найден в каталоге MetaTrader 5."
        )

    company_names = {company for company, _ in matches}
    if len(company_names) != 1:
        raise BrokerResolutionError(
            "Домен соответствует нескольким брокерам в каталоге MT5."
        )
    company_name = next(iter(company_names))
    slug = _broker_slug(company_name, host)
    broker = Broker.objects.filter(slug=slug).first()

    if len(matches) > 1:
        with transaction.atomic():
            if broker is None:
                broker = Broker.objects.create(
                    slug=slug,
                    name=company_name[:120],
                    web_terminal_url=normalized_url,
                    description="MT5 broker discovered from the MetaTrader directory.",
                    adapter_key="mt5",
                    capabilities={
                        "account_info": True,
                        "instruments": True,
                        "quotes": True,
                        "historical_data": True,
                        "synthetic_data": False,
                        "positions": True,
                        "orders": True,
                        "deal_history": True,
                        "trading": True,
                        "pending_order_modification": False,
                    },
                    is_active=True,
                )
            for _, candidate in matches:
                BrokerServer.objects.get_or_create(
                    broker=broker,
                    name=candidate["name"],
                    defaults={
                        "tls_server_name": "",
                        "is_demo": bool(candidate.get("is_demo")),
                        "is_active": True,
                    },
                )
        candidates = {server["name"] for _, server in matches}
        default_server = broker.servers.filter(
            is_active=True,
            is_default=True,
            name__in=candidates,
        ).first()
        if default_server is None:
            raise BrokerResolutionError(
                "Для брокера обнаружено несколько MT5-серверов. Администратору нужно выбрать сервер по умолчанию в Django Admin → Brokers → Servers."
            )
        selected = next(
            server for _, server in matches
            if server["name"] == default_server.name
        )
    else:
        selected = matches[0][1]

    with transaction.atomic():
        existing_default = (
            broker.servers.filter(is_default=True).first()
            if broker is not None else None
        )
        if existing_default and existing_default.name != selected["name"]:
            existing_default.is_default = False
            existing_default.save(update_fields=("is_default", "updated_at"))

        capabilities = {
            "account_info": True,
            "instruments": True,
            "quotes": True,
            "historical_data": True,
            "synthetic_data": False,
            "positions": True,
            "orders": True,
            "deal_history": True,
            "trading": True,
            "pending_order_modification": False,
        }
        if broker is None:
            broker = Broker.objects.create(
                slug=slug,
                name=company_name[:120],
                web_terminal_url=normalized_url,
                description="MT5 broker discovered from the MetaTrader directory.",
                adapter_key="mt5",
                capabilities=capabilities,
                is_active=True,
            )
        else:
            if broker.web_terminal_url:
                existing_host = _host(broker.web_terminal_url)
                if existing_host and existing_host != host and not (
                    existing_host.endswith(f".{host}")
                    or host.endswith(f".{existing_host}")
                ):
                    raise BrokerResolutionError(
                        "Домен уже связан с другим профилем брокера."
                    )
            broker.web_terminal_url = normalized_url
            broker.capabilities = capabilities
            broker.is_active = True
            broker.save(
                update_fields=(
                    "web_terminal_url", "capabilities", "is_active", "updated_at"
                )
            )

        server, created = BrokerServer.objects.get_or_create(
            broker=broker,
            name=selected["name"],
            defaults={
                "tls_server_name": "",
                "is_demo": bool(selected.get("is_demo")),
                "is_default": len(matches) == 1,
                "is_active": True,
            },
        )
        if not created:
            server.is_demo = bool(selected.get("is_demo"))
            if not broker.servers.filter(is_default=True).exists():
                server.is_default = True
            server.is_active = True
            server.save(
                update_fields=(
                    "is_demo", "is_default", "is_active", "updated_at",
                )
            )
        elif not server.is_default and not broker.servers.filter(
            is_default=True
        ).exists():
            server.is_default = True
            server.save(update_fields=("is_default", "updated_at"))

    return broker, server
