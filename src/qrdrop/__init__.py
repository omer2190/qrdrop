"""QRDrop — share local files over LAN via QR code."""

__all__ = ["__version__", "main"]
__version__ = "0.2.0"


def main(argv=None):
    from .__main__ import main as _main

    return _main(argv)
