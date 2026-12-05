"""
net_ipv4.py - import this FIRST in every script of the pipeline:

    import net_ipv4  # noqa: F401

It forces IPv4 so a broken IPv6 route on this network cannot stall
requests, the Google client library, or uploads.
"""
import socket

import urllib3.util.connection as _conn

_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_only(host, port, family=0, *args, **kwargs):
    return _orig_getaddrinfo(host, port, socket.AF_INET, *args, **kwargs)


socket.getaddrinfo = _ipv4_only
_conn.HAS_IPV6 = False
