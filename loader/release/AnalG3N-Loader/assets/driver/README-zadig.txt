Zadig (bundled, unmodified) — USB driver installer
===================================================

File:     zadig.exe
Upstream: Zadig 2.9, from the libwdi project by Pete Batard / Akeo Consulting
Source:   https://github.com/pbatard/libwdi
Release:  https://github.com/pbatard/libwdi/releases/tag/v1.5.1
          (asset: zadig-2.9.exe)
Size:     5334088 bytes
SHA-256:  4ECAA95DF3DA3621486A043AEF8B3050B8BAFE7C901402871E816229EF82039B
Signature: Authenticode, valid, signed by "CN=Akeo Consulting"

License:  GNU GPL v3 (see the project page above for full source).

Why it is here
--------------
On a clean Windows PC the DJI Goggles N3 DUML interface (MI_04, USB 2CA3:0020)
has no libusb-compatible driver bound, so the loader cannot open it to activate
ADB. The loader's "INSTALL USB DRIVER" step launches this official, unmodified
Zadig binary (elevated) so the user can bind the "libusb-win32" driver to the
goggles' MI_04 interface. The binary is shipped as-is; it is not modified.
