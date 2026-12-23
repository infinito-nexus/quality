import pytest

from quality.online.address import near, public

INTERNAL = (
    "0.0.0.0",
    "10.1.2.3",
    "100.64.0.1",
    "100.100.100.200",
    "127.0.0.1",
    "127.255.255.254",
    "168.63.129.16",
    "169.254.169.254",
    "172.16.0.1",
    "192.0.0.192",
    "192.168.1.1",
    "198.18.0.1",
    "224.0.0.1",
    "255.255.255.255",
    "::",
    "::1",
    "::7f00:1",
    "::ffff:127.0.0.1",
    "::ffff:169.254.169.254",
    "64:ff9b::7f00:1",
    "64:ff9b::a9fe:a9fe",
    "64:ff9b:1::a00:1",
    "2001:0:4136:e378:8000:63bf:80ff:fffe",
    "2002:7f00:1::",
    "fc00::1",
    "fd00:ec2::254",
    "fe80::1",
    "fe80::1%eth0",
    "fec0::1",
    "ff02::1",
    "localhost",
    "",
)


@pytest.mark.parametrize("address", INTERNAL)
def test_address_that_is_not_on_the_public_internet_is_refused(address: str):
    assert not public(address)


@pytest.mark.parametrize("address", ["1.1.1.1", "140.82.112.3", "2606:4700:4700::1111", "64:ff9b::101:101"])
def test_public_address_is_accepted(address: str):
    assert public(address)


@pytest.mark.parametrize("address", ["2a02:8108:1:2::1", "2a02:8108:1:9::1"])
def test_device_in_the_ipv6_network_of_the_machine_is_near(address: str):
    assert public(address)
    assert near(address, "2a02:8108:1:2:aaaa::7")


@pytest.mark.parametrize(("address", "own"), [("2a02:8108:2:2::1", "2a02:8108:1:2::7"), ("1.1.1.1", "192.168.1.7"), ("1.1.1.1", "2a02:8108:1:2::7")])
def test_host_of_another_network_is_not_near(address: str, own: str):
    assert not near(address, own)
