import ipaddress

UNICAST = ipaddress.ip_network("2000::/3")
TRANSLATED = ipaddress.ip_network("64:ff9b::/96")
IPV4_BITS = 0xFFFFFFFF
SITE_BITS = 48
REFUSED = tuple(
    ipaddress.ip_network(network)
    for network in (
        "168.63.129.16/32",
        "192.0.0.0/24",
        "192.88.99.0/24",
        "2001::/23",
        "2002::/16",
    )
)


def near(address: str, own: str) -> bool:
    """
    Args:
        address: The address a connection ended at.
        own: The address of this machine it started from.

    Returns:
        True for this machine and, since the devices of an IPv6 network have
        public addresses, for one in the network of the same site.
    """
    there, here = ipaddress.ip_address(address), ipaddress.ip_address(own)
    return there == here or (here.version == 6 and there in ipaddress.ip_network((int(here), SITE_BITS), strict=False))


def public(address: str) -> bool:
    """
    Args:
        address: An IPv4 or IPv6 address a name resolved to or a connection
            ended at.

    Returns:
        True only for a unicast address of the public internet: neither
        loopback, private, shared, link-local, multicast nor reserved, and
        no tunnel or platform address, such as the metadata services of the
        clouds. An IPv6 address must be global unicast; one that a NAT64
        gateway translates counts as the IPv4 address inside it.
    """
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return False
    if found.version == 6 and found in TRANSLATED:
        found = ipaddress.ip_address(int(found) & IPV4_BITS)
    if found.version == 6 and found not in UNICAST:
        return False
    return found.is_global and not found.is_multicast and not any(found in network for network in REFUSED if network.version == found.version)
