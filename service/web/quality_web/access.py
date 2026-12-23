import hashlib
import hmac
import ipaddress
import threading
import time
from collections import Counter

PRINCIPAL_KEY_LABEL = b"quality-check storage principal"
SITE_PREFIX = 48


def client_address(header):
    """
    Args:
        header: Value of X-Real-IP as openresty sets it, or None.

    Returns:
        The address as text, an IPv6 address as its /64, or None when the header is missing or invalid.
    """
    try:
        address = ipaddress.ip_address((header or "").strip())
    except ValueError:
        return None
    if address.version == 4:
        return str(address)
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network(f"{address}/64", strict=False))


def site(address):
    """
    Args:
        address: Client address as client_address returns it.

    Returns:
        The address, an IPv6 address as its /48: one line often holds hundreds of /64 networks, and each would else be a visitor of its own.
    """
    network = ipaddress.ip_network(address)
    return str(network.supernet(new_prefix=SITE_PREFIX)) if network.version == 6 else address


def principal(secret, kind, identity):
    """
    Args:
        secret: The web app's secret.
        kind: "address" or "account", so an account never shares with an address of the same text.
        identity: The client address as site() returns it, or the user ID of the account.

    Returns:
        32 hexadecimal digits that stand for the submitter in a job's file name; they stay the same over a restart and for longer than a report lives, and name nobody without the secret.
    """
    key = hmac.new(secret, PRINCIPAL_KEY_LABEL, hashlib.sha256).digest()
    return hmac.new(key, f"{kind}:{identity}".encode(), hashlib.sha256).hexdigest()[:32]


class Limiter:
    def __init__(self, secret):
        self.secret = secret
        self.lock = threading.Lock()
        self.counts = Counter()
        self.hour = None

    def key(self, kind, identity, hour):
        day = time.strftime("%Y-%m-%d", time.gmtime(hour * 3600)).encode()
        daily = hmac.new(self.secret, day, hashlib.sha256).digest()
        return kind, hmac.new(daily, identity.encode(), hashlib.sha256).hexdigest(), hour

    def prune(self):
        """
        Returns:
            The current hour; the counts of every earlier hour are dropped once, when the hour changes.
        """
        hour = int(time.time() // 3600)
        if hour != self.hour:
            self.counts, self.hour = Counter(), hour
        return hour

    def sweep(self):
        with self.lock:
            self.prune()

    def allow(self, checks):
        """
        Args:
            checks: (kind, identity, limit) triples that must all stay under their hourly limit.

        Returns:
            True and counts the request once in every bucket, or False and counts nothing.
        """
        return self.allow_cost(checks, 1)

    def allow_cost(self, checks, cost):
        """
        Args:
            checks: (kind, identity, limit) triples that must all stay under their hourly limit.
            cost: Units the request takes from every bucket.

        Returns:
            True and counts cost in every bucket, or False and counts nothing.
        """
        with self.lock:
            hour = self.prune()
            keys = [(self.key(kind, identity, hour), limit) for kind, identity, limit in checks]
            if any(self.counts[key] + cost > limit for key, limit in keys):
                return False
            for key, _limit in keys:
                self.counts[key] += cost
            return True
